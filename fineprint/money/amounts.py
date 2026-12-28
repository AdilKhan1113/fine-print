"""Money as integer minor units plus an ISO currency code. Never floats."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation

_EXPONENT = {
    "JPY": 0,
    "KRW": 0,
    "VND": 0,
    "CLP": 0,
    "BHD": 3,
    "KWD": 3,
    "OMR": 3,
    "JOD": 3,
    "TND": 3,
}

_ALIASES = {
    "AED": "AED", "DHS": "AED", "DH": "AED", "DIRHAMS": "AED", "DIRHAM": "AED", "د.إ": "AED",
    "درهم": "AED", "USD": "USD", "US$": "USD", "$": "USD", "DOLLARS": "USD", "EUR": "EUR",
    "€": "EUR", "EUROS": "EUR", "GBP": "GBP", "£": "GBP", "POUNDS": "GBP", "INR": "INR",
    "₹": "INR", "RS": "INR", "PKR": "PKR", "SAR": "SAR", "QAR": "QAR", "OMR": "OMR", "KWD": "KWD",
    "BHD": "BHD", "EGP": "EGP", "JPY": "JPY", "¥": "JPY", "CAD": "CAD", "AUD": "AUD",
    "CHF": "CHF", "SGD": "SGD",
}  # fmt: skip

_WORDS = sorted((a for a in _ALIASES if a.isascii() and a.isalpha()), key=len, reverse=True)
_SYMBOLS = sorted((a for a in _ALIASES if a not in _WORDS), key=len, reverse=True)
_CUR = (
    r"(?:(?<![A-Za-z])(?:"
    + "|".join(_WORDS)
    + r")(?![A-Za-z])\.?|"
    + "|".join(re.escape(s) for s in _SYMBOLS)
    + ")"
)
_NUM = r"\d{1,3}(?:[,.' ]\d{3})+(?:[.,]\d{1,3})?(?!\d)|\d+(?:[.,]\d{1,3})?(?!\d)"
_WITH_CURRENCY = re.compile(
    rf"(?P<c1>{_CUR})\s?(?P<n1>{_NUM})|(?<![\d.,/-])(?P<n2>{_NUM})\s?(?P<c2>{_CUR})", re.I
)
_JOIN = re.compile(r"\s*(?:to|and|or|–|-|→|instead of|rather than|up to|down to)\s*", re.I)
_BARE = re.compile(rf"(?<![\w.,/:-])({_NUM})(?![\w%/:-]|[.,]\d)")


@dataclass(frozen=True, order=True)
class Money:
    minor: int
    currency: str

    @classmethod
    def of(cls, amount: str | int | Decimal, currency: str) -> Money:
        code = currency.upper()
        value = Decimal(amount).scaleb(_EXPONENT.get(code, 2))
        if value != value.to_integral_value():
            raise ValueError(f"{amount} has too many decimal places for {code}")
        return cls(int(value), code)

    @property
    def exponent(self) -> int:
        return _EXPONENT.get(self.currency, 2)

    @property
    def amount(self) -> Decimal:
        return Decimal(self.minor).scaleb(-self.exponent)

    def __add__(self, other: Money) -> Money:
        self._same(other)
        return Money(self.minor + other.minor, self.currency)

    def __sub__(self, other: Money) -> Money:
        self._same(other)
        return Money(self.minor - other.minor, self.currency)

    def __mul__(self, n: int) -> Money:
        return Money(self.minor * n, self.currency)

    def _same(self, other: Money) -> None:
        if self.currency != other.currency:
            raise ValueError(f"cannot combine {self.currency} and {other.currency}")

    def exact(self) -> str:
        """Always with decimals and without separators, for comparing: "1200.00 AED"."""
        return f"{self.amount:.{self.exponent}f} {self.currency}"

    def __str__(self) -> str:
        """``1,200 AED`` or ``12.75 AED``. Whole amounts drop the decimals."""
        if self.exponent == 0 or self.minor % 10**self.exponent == 0:
            return f"{int(self.amount):,} {self.currency}"
        return f"{self.amount:,.{self.exponent}f} {self.currency}"


@dataclass(frozen=True)
class FoundAmount:
    money: Money
    start: int
    end: int
    currency_inferred: bool = False


def currency_code(token: str) -> str | None:
    return _ALIASES.get(token.strip().rstrip(".").upper()) or _ALIASES.get(token.strip())


def parse_number(text: str, currency: str = "") -> Decimal | None:
    """Read ``1,200.50``, ``1.200,50``, ``1 200`` or ``9,99``.

    ``1.250`` is a thousand and a bit in most currencies, but one and a quarter in Kuwaiti dinars.
    """
    s = re.sub(r"[' ]", "", text)
    last = max(s.rfind(","), s.rfind("."))
    if last >= 0:
        sep, other = s[last], "," if s[last] == "." else "."
        tail = len(s) - last - 1
        three_places = sep == "." and _EXPONENT.get(currency) == 3
        if other in s or (s.count(sep) == 1 and (tail != 3 or three_places)):
            s = s.replace(other, "").replace(sep, ".")  # the last separator is the decimal point
        else:
            s = s.replace(sep, "")  # a thousands separator, as in 1,200
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def find_amounts(text: str) -> list[FoundAmount]:
    """Every amount of money in ``text``.

    ``from 199 to 229 AED`` names the currency once. A bare number gets that currency, and is marked
    as inferred, only when it is joined to an amount by a word such as "to". Other bare numbers
    ("12 months", "Fibre Home 250") are never money.
    """
    found: list[FoundAmount] = []
    for m in _WITH_CURRENCY.finditer(text):
        code = currency_code(m.group("c1") or m.group("c2"))
        if code is None:
            continue
        number = parse_number(m.group("n1") or m.group("n2"), code)
        if number is None:
            continue
        try:
            found.append(FoundAmount(Money.of(number, code), m.start(), m.end()))
        except ValueError:
            continue
    codes = {f.money.currency for f in found}
    if len(codes) == 1:
        code = codes.pop()
        taken = [(f.start, f.end) for f in found]
        for m in _BARE.finditer(text):
            if any(s < m.end() and m.start() < e for s, e in taken):
                continue
            joined = any(
                _JOIN.fullmatch(text[m.end() : s]) or _JOIN.fullmatch(text[e : m.start()])
                for s, e in taken
            )
            if not joined:
                continue
            number = parse_number(m.group(1), code)
            if number is None:
                continue
            try:
                money = Money.of(number, code)
            except ValueError:
                continue
            found.append(FoundAmount(money, m.start(), m.end(), currency_inferred=True))
    return sorted(found, key=lambda f: f.start)


def round_minor(value: Decimal) -> int:
    return int(value.to_integral_value(rounding=ROUND_HALF_EVEN))
