"""Work out the last day the user can act, from the sentence that states the rule.

The language model only chooses the sentence. Everything here is plain code, so "before 1 March"
always means 28 February and every relative deadline can show its calculation.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta

from fineprint.money.dates import (
    SATURDAY_SUNDAY,
    FoundDate,
    Order,
    add_business_days,
    add_months,
    find_dates,
    show,
)

_WORD_NUM = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "fourteen": 14, "fifteen": 15, "twenty": 20,
    "thirty": 30, "sixty": 60, "ninety": 90,
}  # fmt: skip
_N = r"(?P<n>\d{1,3}|" + "|".join(sorted(_WORD_NUM, key=len, reverse=True)) + r")"
_UNIT = r"(?P<kind>business|working|calendar)?\s*(?P<unit>hour|day|week|month)s?'?"
_AFTER_NOTICE = re.compile(
    rf"\b(?:within|in the next|you have|have)\s+(?:the\s+next\s+)?{_N}\s+{_UNIT}\b"
    rf"(?P<tail>[^.;]*)",
    re.I,
)
_BEFORE = re.compile(
    rf"\b(?:at least\s+|no later than\s+|not later than\s+)?{_N}\s+{_UNIT}(?:\s+notice)?\s+"
    rf"(?:before|prior to|ahead of)\b(?P<tail>[^.;]*)",
    re.I,
)
_INCLUSIVE = (
    r"(?:up\s+to\s+and\s+including|on\s+or\s+before|no\s+later\s+than|not\s+later\s+than|"
    r"up\s+to|up\s+until|until|till|through|by)"
)
_LEAD = r"\s+(?:the\s+)?(?:end\s+of\s+)?(?:(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day,?\s+)?(?:the\s+)?$"
_INCLUSIVE_LEAD = re.compile(rf"\b{_INCLUSIVE}{_LEAD}", re.I)
_EXCLUSIVE_LEAD = re.compile(rf"(?<!on or )\b(?:before|prior to|ahead of){_LEAD}", re.I)
_ANY_CUE = re.compile(rf"\b{_INCLUSIVE}\b", re.I)
_BEFORE_EVENT = re.compile(r"\b(?:before|prior to)\s+(?P<tail>[^.;]+)", re.I)

_EVENTS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:trial|free (?:month|period|preview)|preview)\b", re.I), "trial_end_date"),
    (re.compile(r"\b(?:renew\w*|rolls? over|next billing|billing date)\b", re.I), "renewal_date"),
    (
        re.compile(
            r"\b(?:take[s]? effect|effective|new (?:price|rate|fee|terms)|change[s]?|increase|start[s]?)\b",
            re.I,
        ),
        "effective_date",
    ),
]
_NAMES = {
    "trial_end_date": "the trial ends",
    "renewal_date": "it renews",
    "effective_date": "the change takes effect",
    "notice_date": "the date of the notice",
}


@dataclass(frozen=True)
class DeadlineContext:
    notice_date: date
    order: Order | None
    known: Mapping[str, date] = field(default_factory=dict)
    weekend: frozenset[int] = SATURDAY_SUNDAY


@dataclass(frozen=True)
class Deadline:
    day: date
    calculation: str
    relative: bool
    used: FoundDate | None = None


@dataclass(frozen=True)
class NoDeadline:
    reason: str


def _shift(start: date, n: int, unit: str, kind: str | None, weekend: frozenset[int]) -> date:
    if unit == "hour":
        # Only whole days are safe to show. 24 hours is a day; 36 hours before rounds away from the
        # event, so the user is never told a time that is too late.
        days = -(-abs(n) // 24)
        return start + timedelta(days=days if n > 0 else -days)
    if unit == "week":
        return start + timedelta(weeks=n)
    if unit == "month":
        return add_months(start, n)
    if kind in {"business", "working"}:
        return add_business_days(start, n, weekend)
    return start + timedelta(days=n)


def _event(tail: str, known: Mapping[str, date]) -> tuple[str, date] | None:
    if re.match(r"\s*(?:that|this|the)\s+(?:date|day)\b", tail, re.I) or not tail.strip():
        # "before that date": usable only when there is exactly one date it can mean.
        days = set(known.values())
        if len(days) == 1:
            name = next(iter(known))
            return name, known[name]
        return None
    for pattern, name in _EVENTS:
        if pattern.search(tail) and name in known:
            return name, known[name]
    return None


def _number(text: str) -> int:
    return _WORD_NUM.get(text.lower()) or int(text)


def read_deadline(quote: str, ctx: DeadlineContext) -> Deadline | NoDeadline:
    """Return the last day to act according to ``quote``, or why it cannot be worked out."""
    dates = find_dates(quote, ctx.order, ctx.notice_date)

    def unreadable(d: FoundDate) -> NoDeadline:
        options = " or ".join(show(o) for o in d.options)
        return NoDeadline(f"“{d.text}” could mean {options}")

    if m := _BEFORE.search(quote):
        n, unit, kind = _number(m["n"]), m["unit"].lower(), (m["kind"] or "").lower() or None
        label = f"{n} {kind + ' ' if kind else ''}{unit}{'' if n == 1 else 's'}"
        after = [d for d in dates if d.start >= m.end("unit")]
        if after:
            if after[0].value is None:
                return unreadable(after[0])
            start, what = after[0].value, None
            used: FoundDate | None = after[0]
        elif event := _event(m["tail"], ctx.known):
            what, start = _NAMES[event[0]], event[1]
            used = None
        else:
            return NoDeadline("the rule counts back from a date that could not be verified")
        day = _shift(start, -n, unit, kind, ctx.weekend)
        shown = f"{show(start)}{f' ({what})' if what else ''} − {label} = {show(day)}"
        return Deadline(day, shown, True, used)

    if m := _AFTER_NOTICE.search(quote):
        n, unit, kind = _number(m["n"]), m["unit"].lower(), (m["kind"] or "").lower() or None
        label = f"{n} {kind + ' ' if kind else ''}{unit}{'' if n == 1 else 's'}"
        tail = m["tail"]
        event = None
        if not re.search(
            r"\b(?:notice|email|e-mail|message|letter|today|receiv\w+|being told)\b", tail, re.I
        ):
            event = (
                _event(tail, ctx.known) if re.match(r"\s*(?:of|from|after)\b", tail, re.I) else None
            )
        name, start = event or ("notice_date", ctx.notice_date)
        day = _shift(start, n, unit, kind, ctx.weekend)
        return Deadline(day, f"{show(start)} ({_NAMES[name]}) + {label} = {show(day)}", True)

    for d in dates:
        lead = quote[: d.start]
        if _EXCLUSIVE_LEAD.search(lead):
            if d.value is None:
                return unreadable(d)
            day = d.value - timedelta(days=1)
            return Deadline(day, f"“before {show(d.value)}” = {show(day)} at the latest", False, d)
        if _INCLUSIVE_LEAD.search(lead):
            if d.value is None:
                return unreadable(d)
            return Deadline(d.value, f"stated in the email: {d.text}", False, d)

    if len(dates) == 1 and _ANY_CUE.search(quote[: dates[0].start]):
        if dates[0].value is None:
            return unreadable(dates[0])
        return Deadline(dates[0].value, f"stated in the email: {dates[0].text}", False, dates[0])

    if not dates and (m := _BEFORE_EVENT.search(quote)):
        if event := _event(m["tail"], ctx.known):
            day = event[1] - timedelta(days=1)
            return Deadline(day, f"the day before {_NAMES[event[0]]} ({show(event[1])})", True)
        return NoDeadline("the rule refers to a date that could not be verified")

    return NoDeadline("the quoted sentence does not state a last day to act")
