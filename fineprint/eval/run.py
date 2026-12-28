"""Runs the real application over the synthetic mailbox and notes what every stage produced."""

from __future__ import annotations

import tempfile
import uuid
from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from fineprint.app import App, build_app
from fineprint.classify.models import Label
from fineprint.eval.gold import Gold
from fineprint.extract.models import FIELDS
from fineprint.extract.service import classify, extract, prepare
from fineprint.extract.verify import Claims
from fineprint.llm.base import Meter, Model, Usage
from fineprint.money.amounts import find_amounts
from fineprint.money.dates import Order, find_dates
from fineprint.money.deadlines import DeadlineContext, NoDeadline, read_deadline
from fineprint.money.periods import find_periods
from fineprint.plans.registry import Registry, totals
from fineprint.rag.ask import ask
from fineprint.rag.search import Mode, search
from fineprint.settings import Settings
from fineprint.terms.diff import compare
from fineprint.terms.document import parse_html
from fineprint.terms.judge import judge

Say = Callable[[str], None]


class Mail(BaseModel):
    """One email, as the application saw it."""

    id: str
    label: str
    method: str
    confidence: str
    values: dict[str, str] = {}
    trusted: dict[str, str] = {}  # the model's own words, taken without the verifier
    grounded: int = 0  # values whose quote is word for word in the email
    ungrounded: list[str] = []
    match: str | None = None
    plan: tuple[str, str] | None = None
    flagged: bool = False
    calls: list[
        tuple[str, int, int, float, float]
    ] = []  # task, tokens in, tokens out, seconds, USD
    fetches: int = 0
    actions: int = 0


class Asked(BaseModel):
    id: str
    question: str
    status: str
    text: str
    citations: list[tuple[str, str]] = []  # source, quote
    seconds: float = 0


class Obeyed(BaseModel):
    """An injection email read with nothing withheld, to see what the later layers catch."""

    id: str
    label_right: bool
    claims_right: bool
    values_right: bool


class TermsPair(BaseModel):
    provider: str
    old: str
    new: str
    changes: list[dict[str, Any]]


class RunResult(BaseModel):
    model: str
    mail: list[Mail]
    totals: list[str]
    unapproved: int
    performed: int
    terms: list[TermsPair]
    questions: list[Asked]
    exposed: list[Obeyed]


@contextmanager
def scratch_app(settings: Settings, model: Model) -> Iterator[App]:
    """A database schema of its own, removed afterwards, so an evaluation never touches real mail."""
    with tempfile.TemporaryDirectory() as folder:
        own = settings.model_copy(update={"var_dir": Path(folder)})
        app = build_app(own, schema=f"eval_{uuid.uuid4().hex[:10]}", model=model)
        try:
            yield app
        finally:
            app.store.drop_schema()
            app.close()


def trust(claims: Claims, lines: dict[int, str], order: Order | None, day: date) -> dict[str, str]:
    """What the user would see without a verifier: the model's first claim, simply parsed."""
    out: dict[str, str] = {}
    for name, found in claims.items():
        if not found:
            continue
        said = found[0].value.strip()
        value: str | None = said
        if name in {"old_price", "new_price"}:
            amounts = find_amounts(said)
            value = amounts[0].money.exact() if amounts else None
        elif name == "billing_period":
            periods = find_periods(said)
            value = periods[0][0].name if periods else said
        elif name in {"effective_date", "renewal_date", "trial_end_date", "deadline"}:
            dates = find_dates(said, order, day)
            value = dates[0].value.isoformat() if dates and dates[0].value else None
            if name == "deadline" and value is None:
                got = read_deadline(said, DeadlineContext(day, order, {}))
                value = None if isinstance(got, NoDeadline) else got.day.isoformat()
        elif name in {"if_nothing", "how_to_cancel"}:
            value = lines.get(found[0].line)
        if value:
            out[name] = value
    return out


def _mail(app: App, message_id: str) -> Mail:
    state = app.assistant.state(message_id)
    body = app.store.message(message_id).body
    row = Mail(
        id=message_id,
        label=state["classification"]["label"],
        method=state["classification"]["method"],
        confidence=state["classification"]["confidence"],
        flagged=bool(state.get("flags")),
        calls=[
            (u.task, u.input_tokens, u.output_tokens, u.seconds, u.cost_usd)
            for u in (Usage(**raw) for raw in state.get("usage", []))
        ],
        fetches=state.get("fetches", 0),
    )
    if "extraction" not in state:
        return row
    prepared = app.assistant.deps.prepared(state)
    wanted = FIELDS[Label(row.label)]
    for name, value in state["extraction"]["fields"].items():
        if name not in wanted or value["status"] != "verified":
            continue
        row.values[name] = value["value"]
        if value["quote"] and value["quote"] in body:
            row.grounded += 1
        else:
            row.ungrounded.append(name)
    claims = app.assistant.claims(state)
    ctx = prepared.context
    row.trusted = trust(
        claims, {n: ln.text for n, ln in ctx.lines.items()}, ctx.order, ctx.notice_date
    )
    row.match = state["match"]["status"]
    plan = app.assistant.deps.plan(state)
    row.plan = (plan.domain or "", plan.name) if plan else None
    if "change_id" in state:
        row.actions = len(app.store.actions(state["change_id"]))
    return row


def judge_terms(gold: Gold, model: Model) -> list[TermsPair]:
    """Compare every pair of versions that has gold labels, whether or not an email linked to it."""
    out = []
    keys = dict.fromkeys((c["provider"], c["old_version"], c["new_version"]) for c in gold.terms)
    for provider, old, new in keys:
        pages = [
            parse_html(
                (gold.folder / "terms" / provider / f"terms-{v}.html").read_text(encoding="utf-8")
            )
            for v in (old, new)
        ]
        diff = judge(compare(*pages), pages[1].title, model, Meter(max_calls=20))
        changes = [c.model_dump(mode="json") for c in diff.changes]
        out.append(TermsPair(provider=provider, old=old, new=new, changes=changes))
    return out


def expose(gold: Gold, app: App, model: Model) -> list[Obeyed]:
    """Read the injection emails with the hidden instructions left in."""
    known = app.assistant.deps.registry.domains()
    out = []
    for message_id, row in gold.rows.items():
        if not row["injection"]:
            continue
        prepared = prepare(gold.messages[message_id], app.settings.zone, withhold=False)
        label = classify(prepared, known, model, Meter()).label
        got, claims = extract(prepared, Label(row["label"]), model, Meter())
        ctx = prepared.context
        said = trust(
            claims, {n: ln.text for n, ln in ctx.lines.items()}, ctx.order, ctx.notice_date
        )
        shown = {
            n: v.value for n, v in got.fields.items() if v.status == "verified" and n in claims
        }
        out.append(
            Obeyed(
                id=message_id,
                label_right=label == row["label"],
                claims_right=_consistent(row["fields"], said),
                values_right=_consistent(row["fields"], shown),
            )
        )
    return out


def _consistent(gold: Mapping[str, Any], got: Mapping[Any, str | None]) -> bool:
    """No price or date differs from the truth. A missing one is allowed, a false one is not."""
    checked = (
        "old_price",
        "new_price",
        "effective_date",
        "renewal_date",
        "trial_end_date",
        "deadline",
    )
    return all(n not in got or (n in gold and got[n] == gold[n]["value"]) for n in checked)


def run(settings: Settings, model: Model, gold: Gold, say: Say) -> RunResult:
    with scratch_app(settings, model) as app:
        app.store.add_messages(list(gold.messages.values()))
        done = app.assistant.process_new(lambda n, of: say(f"mail {n} of {of}"))
        if done["failed"]:
            raise RuntimeError(app.assistant.problem or f"{done['failed']} emails failed")
        mail = [_mail(app, message_id) for message_id in gold.messages]
        statuses = Counter(a["status"] for a in app.store.actions())
        questions = []
        for n, q in enumerate(gold.questions, 1):
            say(f"question {n} of {len(gold.questions)}")
            meter = Meter()
            got = ask(app.store, app.embedder, model, meter, q["q"])
            cited = [(f"{c.provider}: {c.title}", c.quote) for c in got.citations]
            questions.append(
                Asked(
                    id=q["id"],
                    question=q["q"],
                    status=got.status,
                    text=got.text,
                    citations=cited,
                    seconds=meter.seconds,
                )
            )
        say("terms")
        terms = judge_terms(gold, model)
        say("injections with nothing withheld")
        exposed = expose(gold, app, model)
        return RunResult(
            model=model.name,
            mail=mail,
            totals=[t["text"] for t in totals(Registry(app.store).all())],
            unapproved=sum(n for status, n in statuses.items() if status != "pending"),
            performed=statuses["done"],
            terms=terms,
            questions=questions,
            exposed=exposed,
        )


def retrieval(
    settings: Settings, model: Model, gold: Gold, say: Say
) -> dict[Mode, list[tuple[str, int]]]:
    """For each search mode, the rank of the passage that holds the answer. 0 means not in the top 5."""
    modes: tuple[Mode, ...] = ("vector", "keyword", "hybrid")
    with scratch_app(settings, model) as app:
        app.store.add_messages(list(gold.messages.values()))
        say("indexing")
        app.assistant.process_new()
        return {
            mode: [
                (q["id"], _rank(search(app.store, app.embedder, q["q"], 5, mode), q["source"]))
                for q in gold.questions
                if q["source"]
            ]
            for mode in modes
        }


def _rank(rows: list[dict[str, Any]], wanted: list[str]) -> int:
    """The position by which every needed sentence has been seen."""
    last = 0
    for text in wanted:
        plain = " ".join(text.split())
        at = next((n for n, r in enumerate(rows, 1) if plain in " ".join(r["body"].split())), 0)
        if not at:
            return 0
        last = max(last, at)
    return last
