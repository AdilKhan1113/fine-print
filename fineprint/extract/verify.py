"""The deterministic verifier. Nothing the model says reaches the user without passing through here.

The model points at a line. This module reads the line with ordinary parsers and compares. A value
that is not in the line, or is there in the wrong role, becomes ``unknown`` with a reason, because a
wrong deadline does more harm than a missing one.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta

from fineprint.extract.models import FieldName, Value
from fineprint.lines import Line
from fineprint.money.amounts import Money, find_amounts
from fineprint.money.dates import SATURDAY_SUNDAY, Order, find_dates, show
from fineprint.money.deadlines import DeadlineContext, NoDeadline, read_deadline
from fineprint.money.periods import BillingPeriod, find_periods

MONEY: tuple[FieldName, ...] = ("old_price", "new_price")
QUOTES: tuple[FieldName, ...] = ("if_nothing", "how_to_cancel")
DATES: tuple[FieldName, ...] = ("effective_date", "renewal_date", "trial_end_date")

# Words directly before an amount that settle whether it is the old or the new price.
_OLD_LEAD = re.compile(
    r"\b(?:from|instead of|up from|down from|current (?:price|rate|fee) is|currently|currently (?:pay|paying|costs?|priced at)"
    r"|you (?:currently |now |still )?pay|you paid|was|were|used to (?:pay|be|cost)"
    r"|introductory (?:rate|price) of|stays at|last year's premium)\s*(?:\|\s*)?$",
    re.I,
)
_NEW_LEAD = re.compile(
    r"\b(?:to|will (?:be|cost|pay|become)|you'll pay|costs?|now costs?|this year's premium"
    r"|new price(?: is)?|price is|(?:standard|regular) (?:\w+ )?(?:rate|price) of)\s*(?:\|\s*)?$",
    re.I,
)
_ACTION = re.compile(
    r"\b(?:cancel\w*|leave|leaving|end\w*|opt\w*|tell us|let us know|contact|notice|switch\w*|return|clos(?:e|ing)"
    r"|terminat\w*|reply|stop\w*|undo|turn off|object\w*|withdraw|downgrade|unsubscribe|accept|decline|call|write)\b",
    re.I,
)
_CHANNEL = re.compile(
    r">|@|\[\d+\]|\b\d{3}[ -]\d{3}|\b(?:call|phone|(?<!of this )e-?mail|reply|write|visit|online|app|website|page|settings"
    r"|profile|portal|branch|desk|reception|counter|in person|form|chat|text|sms|tap|click|open|go to|head to|area)\b",
    re.I,
)
_INSTRUCTION = re.compile(
    r"^(?:to (?:cancel|leave|stop|opt out|object)\b.*|(?:please )?(?:reply|call|visit|go to|head to|cancel|switch back|write to"
    r"|email|tap|click|open|tell us|let us know)\b.*)$",
    re.I,
)
_UNAFFECTED = re.compile(
    r"\b(?:nothing (?:changes|will change|has changed)|no(?:thing)? change|(?:not|n't|never) (?:be )?(?:affected?|changed?|apply)"
    r"|(?:stays?|remains?) (?:the same|at|unchanged)|unchanged|unaffected)\b",
    re.I,
)
_CANCEL_LEAD = re.compile(
    r"(?:cancel|leave|tell us|let us know|end|close|return|stop|opt out)[^.]{0,60}\b(?:until|by|before|through|no later than)\s+(?:the\s+)?$",
    re.I,
)
_LABELLED_DIGITS = re.compile(r"(?<!\d)\d{3,6}(?!\d)")


@dataclass(frozen=True)
class Claim:
    """The model's reading of one field, before verification."""

    value: str
    line: int


# The model may point at more than one line for a field.
Claims = dict[FieldName, list[Claim]]


@dataclass(frozen=True)
class Context:
    lines: dict[int, Line]
    notice_date: date
    order: Order | None
    order_reason: str
    weekend: frozenset[int] = SATURDAY_SUNDAY


def _found(
    line: Line, start: int, end: int, value: str, display: str, note: str | None = None
) -> Value:
    """``start`` and ``end`` are offsets inside the line."""
    return Value(
        status="verified",
        value=value,
        display=display,
        start=line.start + start,
        end=line.start + end,
        quote=line.text,
        quote_start=line.start,
        quote_end=line.end,
        confidence="medium" if note else "high",
        note=note,
    )


def _norm(text: str) -> str:
    return re.sub(r"[^\w]+", " ", text.casefold()).strip()


# "your Fibre Home 250 plan": the lower-case words around a name are not part of it.
_AROUND_NAME = re.compile(
    r"^(?:your|the|our)\s+|\s+(?:plan|membership|subscription|policy|account|line|service|package)s?$"
)

_DOCUMENT = re.compile(r"\b(?:terms|conditions|agreement|notice|guidelines|rules)$", re.I)


def check_text(claim: Claim, line: Line, ctx: Context) -> Value:
    """A name must be in the email word for word. It means the same in whichever line it stands, so a
    right name with a wrong line number is taken from the first line that has it."""
    wanted = _AROUND_NAME.sub("", claim.value.strip(" .\"'“”"))
    pattern = r"\W+".join(re.escape(w) for w in re.findall(r"\w+", wanted))
    if ">" in claim.value:
        return Value.unknown("the model gave a menu path instead of a name")
    if _DOCUMENT.search(wanted):
        return Value.unknown("the model gave the title of a document instead of a plan")
    for here in (line, *ctx.lines.values()) if pattern else ():
        if m := re.search(rf"\b{pattern}\b", here.text, re.I):
            if not re.search(r"[A-Z0-9]", m.group()):
                return Value.unknown("the model gave ordinary words instead of a name")
            return _found(here, m.start(), m.end(), m.group(), m.group())
    return Value.unknown("the name the model gave is not in the email")


def check_sentence(name: FieldName, line: Line, ctx: Context) -> Value:
    """A whole sentence has no value to compare, so check that it is the right kind of sentence."""
    if name == "how_to_cancel" and not _CHANNEL.search(line.text):
        # "Leave by 16 January. It's in Settings > Plan." The place is often in the next sentence.
        after = ctx.lines.get(line.number + 1)
        if after is None or not _CHANNEL.search(after.text):
            return Value.unknown(
                "the line the model pointed to does not say where or how to cancel"
            )
        line = after
    if name == "if_nothing" and _INSTRUCTION.search(line.text):
        return Value.unknown("the line the model pointed to tells you to do something")
    return _found(line, 0, len(line.text), line.text, line.text)


def check_hint(claim: Claim, line: Line) -> Value:
    digits = re.sub(r"\D", "", claim.value)
    for m in _LABELLED_DIGITS.finditer(line.text):
        if m.group() == digits:
            return _found(line, m.start(), m.end(), digits, f"ending {digits}")
    return Value.unknown("the account number the model gave is not in the line it pointed to")


def _wrong_role(name: FieldName, lead: str) -> bool:
    is_old, is_new = bool(_OLD_LEAD.search(lead)), bool(_NEW_LEAD.search(lead))
    return (is_new and not is_old) if name == "old_price" else (is_old and not is_new)


def _line_with(name: FieldName, claim: Claim, line: Line, ctx: Context) -> Line:
    """A right amount with a wrong line number is only accepted from the one other line that has it,
    and only when the words before it say outright that it is the old, or the new, price."""
    claimed = {a.money for a in find_amounts(claim.value)}
    if len(claimed) != 1 or claimed & {a.money for a in find_amounts(line.text)}:
        return line
    spots = [
        (ln, a) for ln in ctx.lines.values() for a in find_amounts(ln.text) if a.money in claimed
    ]
    if len(spots) != 1:
        return line
    here, amount = spots[0]
    lead = here.text[: amount.start]
    outright = (_OLD_LEAD if name == "old_price" else _NEW_LEAD).search(lead)
    return here if outright and not _wrong_role(name, lead) else line


def check_money(name: FieldName, claim: Claim, line: Line, both_prices: bool = True) -> Value:
    """``both_prices`` is false for emails that only have one price, where roles cannot be mixed up."""
    claimed = [a.money for a in find_amounts(claim.value)]
    found = find_amounts(line.text)
    if not claimed:
        # "199" without a currency still counts, if the line supplies exactly one matching amount.
        number = re.fullmatch(r"\s*([\d.,]+)\s*", claim.value)
        options = [a for a in found if number and _same_number(number[1], a.money)]
        claimed = [options[0].money] if len({a.money for a in options}) == 1 else []
    if len(set(claimed)) != 1:
        return Value.unknown("the model did not give one clear amount")
    matches = [a for a in found if a.money == claimed[0]]
    if not matches:
        return Value.unknown("the amount the model gave is not in the line it pointed to")
    fits = [a for a in matches if not (both_prices and _wrong_role(name, line.text[: a.start]))]
    if not fits:
        role = "new" if name == "old_price" else "old"
        return Value.unknown(f"the sentence presents this amount as the {role} price")
    best = fits[0]
    note = "the currency is written once for both prices" if best.currency_inferred else None
    money = best.money
    return _found(
        line,
        best.start,
        best.end,
        money.exact(),
        str(money),
        note,
    )


def _same_number(text: str, money: Money) -> bool:
    try:
        return Money.of(text.replace(",", ""), money.currency) == money
    except (ValueError, ArithmeticError):
        return False


def check_period(claim: Claim, line: Line) -> Value:
    try:
        wanted = BillingPeriod.parse(claim.value)
    except ValueError:
        spoken = find_periods(claim.value)
        if len(spoken) != 1:
            return Value.unknown("the model did not give a billing period we understand")
        wanted = spoken[0][0]
    for period, start, end in find_periods(line.text):
        if period == wanted:
            return _found(line, start, end, period.name, period.name)
    return Value.unknown("the billing period is not in the line the model pointed to")


def _dates_meant(claim: Claim, ctx: Context) -> set[date]:
    """The model may copy the date as written or normalise it. Either is fine, the line decides."""
    try:
        return {date.fromisoformat(claim.value.strip())}
    except ValueError:
        found = find_dates(claim.value, ctx.order, ctx.notice_date)
        return {d for f in found[:1] for d in (f.value, *f.options) if d}


def check_date(name: FieldName, claim: Claim, line: Line, ctx: Context) -> Value:
    found = find_dates(line.text, ctx.order, ctx.notice_date)
    if not found:
        return Value.unknown("there is no date in the line the model pointed to")
    wanted = _dates_meant(claim, ctx)
    match = next((d for d in found if wanted & {d.value, *d.options}), None)
    if match is None:
        return Value.unknown("the date the model gave is not in the line it pointed to")
    if match.value is None:
        first, second = (show(d) for d in match.options)
        return Value.unknown(f"“{match.text}” could mean {first} or {second}: {ctx.order_reason}")
    if name == "effective_date" and _CANCEL_LEAD.search(line.text[: match.start]):
        return Value.unknown("this date is a cancellation deadline, not the day the change starts")
    if match.value < ctx.notice_date - timedelta(
        days=60
    ) or match.value > ctx.notice_date + timedelta(days=800):
        return Value.unknown(
            f"{show(match.value)} is too far from the date of the email to be right"
        )
    note = None
    if match.ambiguous:
        other = next(d for d in match.options if d != match.value)
        note = f"“{match.text}” could also mean {show(other)}. Read as {show(match.value)} because {ctx.order_reason}."
    elif match.year_inferred:
        note = f"the email leaves out the year; {match.value.year} is the next one"
    return _found(line, match.start, match.end, match.value.isoformat(), show(match.value), note)


def check_deadline(line: Line, ctx: Context, known: Mapping[str, date]) -> Value:
    """The model's own date is ignored. Code works the date out from the quoted rule."""
    if not _ACTION.search(line.text):
        return Value.unknown("the sentence does not say what you can do by that date")
    got = read_deadline(line.text, DeadlineContext(ctx.notice_date, ctx.order, known, ctx.weekend))
    if isinstance(got, NoDeadline):
        return Value.unknown(got.reason)
    if got.day < ctx.notice_date:
        return Value.unknown("the deadline would fall before the email was sent")
    notes = [got.calculation] if got.relative or "before" in got.calculation else []
    start, end = 0, len(line.text)
    if got.used:
        start, end = got.used.start, got.used.end
        if got.used.ambiguous:
            notes.append(
                f"“{got.used.text}” read as {show(got.used.value or got.day)} because {ctx.order_reason}"
            )
        elif got.used.year_inferred:
            notes.append(f"the email leaves out the year; {got.day.year} is the next one")
    return _found(line, start, end, got.day.isoformat(), show(got.day), "; ".join(notes) or None)


def _period_beside_price(line: Line, price_end: int) -> Value | None:
    """In "25 AED a month" the period belongs to the price, so code can read it unprompted."""
    for period, start, end in find_periods(line.text):
        if 0 <= start - price_end <= 3:
            return _found(line, start, end, period.name, period.name)
    return None


def _check(
    name: FieldName,
    claim: Claim,
    line: Line,
    ctx: Context,
    out: Mapping[FieldName, Value],
    both: bool,
) -> Value:
    if name in MONEY:
        return check_money(name, claim, _line_with(name, claim, line, ctx), both_prices=both)
    if name in DATES:
        return check_date(name, claim, line, ctx)
    if name == "deadline":
        known: dict[str, date] = {
            str(n): date.fromisoformat(v.value)
            for n in DATES
            if (v := out.get(n)) and v.status == "verified" and v.value
        }
        return check_deadline(line, ctx, known)
    if name == "billing_period":
        return check_period(claim, line)
    if name == "account_hint":
        return check_hint(claim, line)
    if name == "affects_user":
        if _UNAFFECTED.search(line.text):
            return _found(line, 0, len(line.text), "no", "does not apply to you")
        return Value.unknown("the sentence does not say that you are unaffected")
    if name in QUOTES:
        return check_sentence(name, line, ctx)
    return check_text(claim, line, ctx)


def _settle(name: FieldName, checked: list[Value]) -> Value:
    """Several claims for one field: agree on one value, or admit there are two."""
    good = [v for v in checked if v.status == "verified"]
    if not good:
        return checked[0]
    if len({v.value for v in good}) > 1 and name not in QUOTES:
        shown = " and ".join(dict.fromkeys(v.display or "" for v in good))
        return Value.unknown(f"the email gives more than one possible value: {shown}")
    return good[0]


def verify(claims: Claims, ctx: Context) -> dict[FieldName, Value]:
    """Check every claim. Dates come first, because deadlines may count back from them."""
    out: dict[FieldName, Value] = {}
    both = bool(claims.get("old_price"))
    for name in sorted(claims, key=lambda n: n == "deadline"):
        checked = [
            _check(name, claim, line, ctx, out, both)
            if (line := ctx.lines.get(claim.line))
            else Value.unknown("the model pointed to a line that does not exist")
            for claim in claims[name]
        ]
        out[name] = _settle(name, checked) if checked else Value.not_stated()

    old, new, period = out.get("old_price"), out.get("new_price"), out.get("billing_period")
    if old and new and old.status == new.status == "verified" and old.value == new.value:
        out["old_price"] = Value.unknown(
            "the same amount was given as both the old and the new price"
        )
    if period and period.status != "verified" and new and new.end is not None:
        at = new.end
        line = next((ln for ln in ctx.lines.values() if ln.start <= at <= ln.end), None)
        if line and (found := _period_beside_price(line, at - line.start)):
            out["billing_period"] = found
    trial, renewal = out.get("trial_end_date"), out.get("renewal_date")
    if trial and renewal and trial.value and trial.value == renewal.value:
        out["renewal_date"] = Value.not_stated()  # a trial's last day is not a renewal
    return {n: out[n] for n in claims}
