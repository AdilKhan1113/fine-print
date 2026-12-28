"""Billing periods and yearly cost."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from typing import Literal

from fineprint.money.amounts import Money, round_minor

Unit = Literal["day", "week", "month", "year"]
_PER_YEAR: dict[str, int] = {"day": 365, "week": 52, "month": 12, "year": 1}


@dataclass(frozen=True)
class BillingPeriod:
    """``every`` units: (1, month) is monthly, (3, month) is quarterly, (28, day) is custom."""

    every: int
    unit: Unit

    def __post_init__(self) -> None:
        if self.every < 1:
            raise ValueError("a billing period must be at least one unit long")

    @property
    def name(self) -> str:
        return _NAMES.get((self.every, self.unit), f"every {self.every} {self.unit}s")

    @property
    def per_year(self) -> Fraction:
        return Fraction(_PER_YEAR[self.unit], self.every)

    @property
    def short(self) -> str:
        """For ``+30 AED/month``."""
        if self.every == 1:
            return self.unit
        return (
            "quarter" if (self.every, self.unit) == (3, "month") else f"{self.every} {self.unit}s"
        )

    @classmethod
    def parse(cls, text: str) -> BillingPeriod:
        """Read a stored name such as ``monthly`` or ``every 28 days``."""
        t = text.strip().lower()
        for (every, unit), name in _NAMES.items():
            if t == name:
                return cls(every, unit)
        if m := re.fullmatch(r"every (\d+) (day|week|month|year)s?", t):
            return cls(int(m.group(1)), m.group(2))  # type: ignore[arg-type]
        raise ValueError(f"unknown billing period {text!r}")


_NAMES: dict[tuple[int, Unit], str] = {
    (1, "week"): "weekly",
    (1, "month"): "monthly",
    (3, "month"): "quarterly",
    (1, "year"): "yearly",
}

_WORDS = {"two": 2, "three": 3, "four": 4, "six": 6, "twelve": 12}
_PATTERNS: list[tuple[re.Pattern[str], tuple[int, Unit] | None]] = [
    (re.compile(r"\b(?:quarterly|(?:per|a|each|every|/)\s*quarter)\b", re.I), (3, "month")),
    (re.compile(r"\bevery\s+(\d+|two|three|four|six|twelve)\s+(day|week|month|year)s?\b", re.I), None),
    (re.compile(r"\b(?:for|of|over)?\s*(?:another\s+)?(?:12|twelve)\s+months\b", re.I), (1, "year")),
    (re.compile(r"\b(?:weekly|(?:per|a|each|every)\s+week)\b|/\s*(?:week|wk)\b", re.I), (1, "week")),
    (re.compile(r"\b(?:monthly|(?:per|a|each|every)\s+month)\b|/\s*(?:month|mo)\b", re.I), (1, "month")),
    (
        re.compile(
            r"\b(?:yearly|annual(?:ly)?|(?:per|a|each|every)\s+(?:year|annum))\b|/\s*(?:year|yr)\b", re.I
        ),
        (1, "year"),
    ),
]  # fmt: skip


def find_periods(text: str) -> list[tuple[BillingPeriod, int, int]]:
    """Every billing period named in ``text`` with its position."""
    out: list[tuple[BillingPeriod, int, int]] = []
    for pattern, fixed in _PATTERNS:
        for m in pattern.finditer(text):
            if any(s < m.end() and m.start() < e for _, s, e in out):
                continue
            if fixed:
                period = BillingPeriod(*fixed)
            else:
                n = _WORDS.get(m.group(1).lower()) or int(m.group(1))
                unit: Unit = m.group(2).lower()  # type: ignore[assignment]
                period = (
                    BillingPeriod(1, "year")
                    if (n, unit) == (12, "month")
                    else BillingPeriod(n, unit)
                )
            out.append((period, m.start(), m.end()))
    return sorted(out, key=lambda x: x[1])


@dataclass(frozen=True)
class AnnualCost:
    money: Money
    formula: str


def annual_cost(price: Money, period: BillingPeriod) -> AnnualCost:
    """Yearly cost and the sum behind it, for example ``229 AED × 12 = 2,748 AED``."""
    factor = period.per_year
    exact = Fraction(price.minor) * factor
    total = Money(
        round_minor(Decimal(exact.numerator) / Decimal(exact.denominator)), price.currency
    )
    if factor == 1:
        return AnnualCost(total, f"{price} × 1 = {total}")
    if factor.denominator == 1:
        return AnnualCost(total, f"{price} × {factor.numerator} = {total}")
    return AnnualCost(total, f"{price} × {_PER_YEAR[period.unit]} ÷ {period.every} = {total}")
