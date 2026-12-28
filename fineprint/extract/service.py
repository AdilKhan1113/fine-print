"""Message in, verified extraction out."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from annotated_types import Len
from pydantic import BaseModel, create_model

from fineprint.classify.models import Classification, ClassifyAnswer, Label
from fineprint.classify.prefilter import prefilter
from fineprint.classify.prompts import CLASSIFY_SYSTEM, classify_user
from fineprint.extract.models import FIELDS, Extraction, FieldName, Value
from fineprint.extract.prompts import EXTRACT_SYSTEM, GUIDE, LINE_NAMES, extract_user
from fineprint.extract.receipts import read_receipt
from fineprint.extract.verify import Claim, Claims, Context, verify
from fineprint.ingest.models import Link, Message
from fineprint.lines import Line, numbered, split_lines
from fineprint.llm.base import Meter, Model, ModelError
from fineprint.llm.prompting import as_data
from fineprint.money.dates import SATURDAY_SUNDAY, find_dates, infer_order, show
from fineprint.safety.injection import Flag, screen, without_flagged

_TERMS = re.compile(r"terms|conditions|agreement|policy|wording|legal", re.I)


@lru_cache
def schema_for(label: Label) -> type[BaseModel]:
    """A list of facts. Small models fill a list well, but leave most of a wide form empty.

    Models write in schema order, and Ollama sorts the names, so the names here are also in alphabetical
    order: where a fact is comes before what it says. Whole-sentence fields are required line numbers
    of their own, because in the list a small model forgot them. The list has a limit, because without
    one a small model can repeat itself until it runs out of tokens.
    """
    names = tuple(n for n in FIELDS[label] if n in GUIDE)
    field: Any = Literal[names]
    fact = create_model("Fact", at=(int, ...), field=(field, ...), value=(str, ...))
    lines: dict[str, Any] = {ln: (int, ...) for n, ln in LINE_NAMES.items() if n in FIELDS[label]}
    facts: Any = Annotated[list[fact], Len(max_length=len(names) + 2)]
    return create_model(f"Extract_{label.value}", **lines, facts=(facts, ...))


@dataclass(frozen=True)
class Prepared:
    """A message ready for the model: screened, split into lines, with its date order worked out."""

    message: Message
    flags: list[Flag]
    lines: list[Line]
    context: Context

    @property
    def data(self) -> str:
        return as_data(numbered(self.lines), "email")


def prepare(
    message: Message,
    zone: ZoneInfo,
    weekend: frozenset[int] = SATURDAY_SUNDAY,
    *,
    withhold: bool = True,
) -> Prepared:
    flags = screen(message)
    lines = split_lines(message.body)
    if withhold:
        lines = without_flagged(lines, flags)
    order, reason = infer_order(message.body, message.locale, message.origin_domain)
    notice = message.notice_at.astimezone(zone).date()
    context = Context({ln.number: ln for ln in lines}, notice, order, reason, weekend)
    return Prepared(message, flags, lines, context)


def classify(
    prepared: Prepared, known_domains: frozenset[str], model: Model, meter: Meter
) -> Classification:
    message = prepared.message
    verdict = prefilter(message, known_domains)
    if not verdict.keep:
        return Classification(
            label=Label.OTHER, confidence="high", method="prefilter", reason=verdict.reason
        )
    if read_receipt(message.subject, prepared.lines):
        return Classification(
            label=Label.BILLING_RECEIPT,
            confidence="high",
            method="receipt_rules",
            reason="plain receipt",
        )
    try:
        meter.check()
        user = classify_user(message.origin_name, message.subject, prepared.data)
        answer, usage = model.ask("classify", CLASSIFY_SYSTEM, user, ClassifyAnswer)
    except ModelError as exc:
        return Classification(
            label=Label.OTHER, confidence="low", method="model_failed", reason=str(exc)
        )
    meter.add(usage)
    return Classification(
        label=answer.label, confidence=answer.confidence, method="model", reason=verdict.reason
    )


def terms_link(message: Message) -> Link | None:
    return next((ln for ln in message.links if _TERMS.search(f"{ln.text} {ln.url}")), None)


def _code_fields(message: Message) -> dict[FieldName, Value]:
    sender = f"{message.origin_name} <{message.origin_email}>"
    out: dict[FieldName, Value] = {
        "provider": Value(
            status="verified", value=message.origin_name, display=message.origin_name,
            quote=f"From: {sender}", confidence="high", note="read from the sender",
        )
    }  # fmt: skip
    if link := terms_link(message):
        at = message.body.find(link.text)
        out["terms_link"] = Value(
            status="verified", value=link.url, display=link.url, quote=link.text, confidence="high",
            start=at if at >= 0 else None, end=at + len(link.text) if at >= 0 else None,
        )  # fmt: skip
    return out


def ask_claims(prepared: Prepared, label: Label, model: Model, meter: Meter) -> Claims:
    """Ask the model to point at each fact. No checking happens here."""
    names = FIELDS[label]
    message = prepared.message
    meter.check()
    sent = show(prepared.context.notice_date)
    user = extract_user(message.origin_name, message.subject, sent, names, prepared.data)
    answer, usage = model.ask("extract", EXTRACT_SYSTEM, user, schema_for(label))
    meter.add(usage)
    claims: Claims = {name: [] for name in names}
    for fact in getattr(answer, "facts", []):
        claims[fact.field].append(Claim(fact.value, fact.at))
    for name, attribute in LINE_NAMES.items():
        if line := getattr(answer, attribute, 0):
            claims[name].append(Claim("", line))
    return claims


def _receipt_date(claims: Claims, ctx: Context) -> None:
    """The rules find the "next payment" line; the ordinary date parser reads it."""
    for claim in claims.get("renewal_date", []):
        dates = find_dates(ctx.lines[claim.line].text, ctx.order, ctx.notice_date)
        value = dates[0].value if len(dates) == 1 else None
        claims["renewal_date"] = [Claim(value.isoformat() if value else "", claim.line)]


def raw_claims(prepared: Prepared, label: Label, model: Model, meter: Meter) -> Claims:
    """What is claimed about the email, before any checking. Plain receipts need no model."""
    if label is Label.BILLING_RECEIPT and (
        found := read_receipt(prepared.message.subject, prepared.lines)
    ):
        _receipt_date(found, prepared.context)
        return found
    return ask_claims(prepared, label, model, meter)


def finish_extraction(
    prepared: Prepared, label: Label, claims: Claims, error: str | None = None
) -> Extraction:
    """Verify the claims. With no answer from the model, every field is unknown and says why."""
    fields = _code_fields(prepared.message)
    if error is not None:
        why = f"the model gave no answer: {error}"
        fields |= {n: Value.unknown(why) for n in FIELDS.get(label, ())}
    else:
        fields |= verify(claims, prepared.context)
    return Extraction(label=label, notice_date=prepared.context.notice_date, fields=fields)


def extract(
    prepared: Prepared, label: Label, model: Model, meter: Meter
) -> tuple[Extraction, Claims]:
    """Claims and verification in one step. The graph runs them as two nodes."""
    try:
        claims = raw_claims(prepared, label, model, meter)
    except ModelError as exc:
        return finish_extraction(prepared, label, {}, str(exc)), {}
    return finish_extraction(prepared, label, claims), claims
