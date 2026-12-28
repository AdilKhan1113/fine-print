"""Read dates out of text, and do date arithmetic that shows its working."""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

Order = Literal["dmy", "mdy"]
SATURDAY_SUNDAY = frozenset({5, 6})

_MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
_MONTHS |= {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}
_MONTHS["sept"] = 9
_MON = "(?:" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\b\.?"
_DAY = r"(?:0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?"
_YEAR = r"(?:,?\s+(?P<y{0}>20\d\d)\b)?"

_ISO = re.compile(r"(?<!\d)(20\d\d)-(\d{2})-(\d{2})(?!\d)")
_NUMERIC = re.compile(r"(?<![\d/.-])(\d{1,2})([/.-])(\d{1,2})\2((?:20)?\d\d)(?![\d/-]|\.\d)")
_DAY_FIRST = re.compile(rf"\b(?P<d>{_DAY})\s+(?:of\s+)?(?P<m>{_MON})" + _YEAR.format(""), re.I)
_MONTH_FIRST = re.compile(
    rf"\b(?P<m>{_MON})\s+(?:the\s+)?(?P<d>{_DAY})(?!\d|:)" + _YEAR.format(""), re.I
)


@dataclass(frozen=True)
class FoundDate:
    """A date in the text.

    ``value`` is None when a numeric date is ambiguous and nothing says which way to read it.
    """

    value: date | None
    start: int
    end: int
    text: str
    ambiguous: bool = False
    options: tuple[date, ...] = ()
    year_inferred: bool = False


def _safe(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _infer_year(month: int, day: int, reference: date) -> date | None:
    """Notices look forward: pick the first such date no more than 45 days before the notice."""
    floor = reference - timedelta(days=45)
    for y in (reference.year - 1, reference.year, reference.year + 1, reference.year + 2):
        d = _safe(y, month, day)
        if d and d >= floor:
            return d
    return None


def find_dates(text: str, order: Order | None, reference: date) -> list[FoundDate]:
    """Every date in ``text``. ``reference`` supplies the year when the text leaves it out."""
    found: list[FoundDate] = []

    def free(s: int, e: int) -> bool:
        return not any(f.start < e and s < f.end for f in found)

    for m in _ISO.finditer(text):
        if d := _safe(int(m[1]), int(m[2]), int(m[3])):
            found.append(FoundDate(d, m.start(), m.end(), m.group()))
    for m in _NUMERIC.finditer(text):
        if not free(m.start(), m.end()):
            continue
        a, b, y = int(m[1]), int(m[3]), int(m[4])
        y = y + 2000 if y < 100 else y
        dmy, mdy = _safe(y, b, a), _safe(y, a, b)
        if dmy and mdy and dmy != mdy:
            value = {"dmy": dmy, "mdy": mdy}[order] if order else None
            found.append(FoundDate(value, m.start(), m.end(), m.group(), True, (dmy, mdy)))
        elif one := dmy or mdy:
            found.append(FoundDate(one, m.start(), m.end(), m.group()))
    for pattern in (_DAY_FIRST, _MONTH_FIRST):
        for m in pattern.finditer(text):
            if not free(m.start(), m.end()) or m["m"] in {"may", "march", "mar"}:
                continue  # in lower case these are more often a verb than a month
            month = _MONTHS[m["m"].lower().rstrip(".")]
            day = int(re.sub(r"\D", "", m["d"]))
            if m["y"]:
                d, inferred = _safe(int(m["y"]), month, day), False
            else:
                d, inferred = _infer_year(month, day, reference), True
            if d:
                found.append(FoundDate(d, m.start(), m.end(), m.group(), year_inferred=inferred))
    return sorted(found, key=lambda f: f.start)


_MDY_REGIONS = {"US", "PH", "FM", "MH", "PW"}
_DMY_TLDS = {"ae", "uk", "in", "au", "nz", "ie", "za", "sa", "eg", "de", "fr", "es", "it", "pk"}
_DMY_CURRENCY = re.compile(r"\b(?:AED|Dhs|GBP|EUR|INR|PKR|SAR|QAR|EGP)\b|[£€₹]", re.I)


def infer_order(text: str, locale: str | None, domain: str = "") -> tuple[Order | None, str]:
    """Decide how this sender writes numeric dates, and say why.

    Strongest evidence first: a date in the same message that can only be read one way.
    """
    seen: set[Order] = set()
    for m in _NUMERIC.finditer(text):
        a, b = int(m[1]), int(m[3])
        if a > 12 >= b:
            seen.add("dmy")
        elif b > 12 >= a:
            seen.add("mdy")
    if len(seen) == 2:
        return None, "this message mixes day-first and month-first dates"
    if seen:
        order = seen.pop()
        return order, f"another date in this message is clearly {_ORDER_NAME[order]}"
    if locale and (m2 := re.search(r"[-_]([A-Za-z]{2})\b", locale)):
        order = "mdy" if m2[1].upper() in _MDY_REGIONS else "dmy"
        return order, f"the sender's language setting is {locale}"
    tld = domain.rpartition(".")[2].lower()
    if tld in _DMY_TLDS:
        return "dmy", f"the sender's address ends in .{tld}"
    if _DMY_CURRENCY.search(text):
        return "dmy", "the prices are in a currency from a day-first region"
    return None, "nothing in the message shows whether the day or the month comes first"


_ORDER_NAME = {"dmy": "day-first", "mdy": "month-first"}


def order_name(order: Order) -> str:
    return _ORDER_NAME[order]


def add_months(d: date, n: int) -> date:
    """Month arithmetic with month-end rollover: 31 January + 1 month is the last of February."""
    total = d.year * 12 + d.month - 1 + n
    year, month = divmod(total, 12)
    return date(year, month + 1, min(d.day, calendar.monthrange(year, month + 1)[1]))


def add_business_days(d: date, n: int, weekend: frozenset[int] = SATURDAY_SUNDAY) -> date:
    """Step over weekend days. ``n`` may be negative. Public holidays are not known, so not skipped."""
    if len(weekend) >= 7:
        raise ValueError("at least one day of the week must be a working day")
    step = timedelta(days=1 if n >= 0 else -1)
    left = abs(n)
    while left:
        d += step
        if d.weekday() not in weekend:
            left -= 1
    return d


def show(d: date) -> str:
    return f"{d.day} {calendar.month_name[d.month]} {d.year}"
