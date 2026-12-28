"""Answer a question from the user's own mail and terms, with a source for every claim."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from fineprint.db.store import Store
from fineprint.lines import split_lines
from fineprint.llm.base import Meter, Model, ModelError, ModelUnavailable
from fineprint.llm.prompting import as_data
from fineprint.llm.replay import MissingRecording
from fineprint.money.dates import show
from fineprint.plans.registry import Registry, totals
from fineprint.rag.embed import Embedder
from fineprint.rag.prompts import ASK_SYSTEM, ask_user
from fineprint.rag.search import Mode, search
from fineprint.terms.diff import figures

NOT_FOUND = "I couldn't find that in your emails or the terms you were sent."


class AskAnswer(BaseModel):
    found: bool
    answer: str
    lines: list[int]


class Citation(BaseModel):
    quote: str
    title: str
    provider: str
    day: date | None = None
    kind: Literal["message", "terms", "plans"]
    message_id: str | None = None
    snapshot_id: int | None = None
    url: str | None = None


class Answer(BaseModel):
    status: Literal["answered", "not_found", "sources_only"]
    text: str
    citations: list[Citation] = Field(default_factory=list)


@dataclass(frozen=True)
class _Source:
    text: str
    citation: Citation


def _plans(store: Store) -> list[_Source]:
    """The user's plan table as readable lines, so totals and current prices can be cited too."""
    registry = Registry(store)
    plans = registry.all()
    said = []
    for p in plans:
        if p.status == "cancelled":
            said.append(f"Your {p.provider} plan {p.name} is cancelled.")
        elif p.price and p.period:
            yearly = p.yearly()
            renews = f", next payment or renewal {show(p.renewal_date)}" if p.renewal_date else ""
            said.append(
                f"Your {p.provider} plan {p.name} costs {p.price} {p.period} ({yearly.money if yearly else ''} a year){renews}."
            )
    for t in totals(plans):
        said.append(f"All your active plans together cost {t['text']} a year.")
    return [
        _Source(s, Citation(quote=s, title="My plans", provider="Fine Print", kind="plans"))
        for s in said
    ]


def _sources(store: Store, embedder: Embedder, question: str, k: int, mode: Mode) -> list[_Source]:
    out = []
    # In reading order, not rank order. The same passages then always make the same prompt.
    for row in sorted(search(store, embedder, question, k, mode), key=lambda r: r["id"]):
        for line in split_lines(row["body"]):
            cite = Citation(
                quote=line.text, title=row["title"], provider=row["provider"], day=row["day"], kind=row["source_kind"],
                message_id=row["message_id"], snapshot_id=row["snapshot_id"], url=row["url"],
            )  # fmt: skip
            out.append(_Source(line.text, cite))
    return out


def _as_lines(sources: list[_Source]) -> str:
    """Numbered lines under a heading for each document."""
    out: list[str] = []
    heading = ""
    for n, s in enumerate(sources, 1):
        c = s.citation
        kind = {"message": "Email", "terms": "Terms", "plans": "Plans"}[c.kind]
        dated = f", {show(c.day)}" if c.day else ""
        here = (
            f"[{kind} from {c.provider}{dated}: {c.title}]"
            if c.kind != "plans"
            else "[The person's plans now]"
        )
        if here != heading:
            out.append(here)
            heading = here
        out.append(f"{n}: {s.text}")
    return "\n".join(out)


def _sources_only(sources: list[_Source], question: str, why: str) -> Answer:
    """No checked answer, so show the line of each document that shares most words with the question."""
    asked = _stems(question)
    best: dict[tuple[str | None, int | None], tuple[int, Citation]] = {}
    for s in sources:
        if s.citation.kind == "plans":
            continue
        document = (s.citation.message_id, s.citation.snapshot_id)
        shared = len(asked & _stems(s.text))
        if document not in best or shared > best[document][0]:
            best[document] = (shared, s.citation)
    return Answer(status="sources_only", text=why, citations=[c for _, c in best.values()][:3])


def _stems(text: str) -> set[str]:
    """Words cut to their first six letters, so "cancel" meets "cancelling"."""
    return {w[:6] for w in re.findall(r"[^\W\d_]{4,}", text.lower())}


def ask(
    store: Store,
    embedder: Embedder,
    model: Model,
    meter: Meter,
    question: str,
    *,
    k: int = 5,
    mode: Mode = "hybrid",
) -> Answer:
    """The model answers and points at lines. Code then checks that those lines hold every figure."""
    question = " ".join(question.split())[:300]
    found = _sources(store, embedder, question, k, mode)
    sources = found + _plans(store)
    if not sources:
        return Answer(status="not_found", text=NOT_FOUND)
    try:
        meter.check()
        prompt = ask_user(question, as_data(_as_lines(sources), "passages"))
        got, usage = model.ask("ask", ASK_SYSTEM, prompt, AskAnswer)
        meter.add(usage)
    except MissingRecording:
        return _sources_only(
            found,
            question,
            "This demo replays recorded answers and has none for that question. These are the closest passages.",
        )
    except (ModelError, ModelUnavailable) as exc:
        return _sources_only(
            found, question, f"The model gave no answer ({exc}). These are the closest passages."
        )
    if not got.found or not got.answer.strip():
        return Answer(status="not_found", text=NOT_FOUND)
    cited = [sources[n - 1] for n in dict.fromkeys(got.lines) if 1 <= n <= len(sources)]
    known = set(figures(" ".join(f"{s.text} {s.citation.title}" for s in cited)))
    if not cited or not set(figures(got.answer)) <= known:
        return _sources_only(
            cited or found,
            question,
            "I found something, but could not check every figure against its source. Please read the passages.",
        )
    return Answer(status="answered", text=got.answer.strip(), citations=[s.citation for s in cited])
