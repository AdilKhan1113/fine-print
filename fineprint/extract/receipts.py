"""Read ordinary receipts with rules, so routine mail never costs a model call.

Rules only decide *where* to look. The values still go through the verifier. Anything that does not
look exactly like a plain receipt is left for the model.
"""

from __future__ import annotations

import re

from fineprint.extract.verify import Claim, Claims
from fineprint.lines import Line
from fineprint.money.amounts import find_amounts
from fineprint.money.periods import find_periods

_RECEIPT = re.compile(
    r"\b(?:your (?:[\w' ]+ )?receipt|here is your receipt|receipt [A-Z]{2}|thanks for your payment"
    r"|payment (?:received|confirmation)|(?:we've|we have) received your payment)\b",
    re.I,
)
_NOT_PLAIN = re.compile(
    r"\b(?:will (?:change|increase|cost)|new price|going up|trial|welcome|updat(?:ed|ing) our terms"
    r"|instead of|renews? on|cancel(?:led|ed)?|refund(?:ed)?)\b",
    re.I,
)
_NEXT = re.compile(r"\bnext (?:payment|bill|charge)\b", re.I)
_ACCOUNT = re.compile(
    r"\b(?:account|card|line|member|policy|number)\b[^\n]*?\bending\s+(\d{3,6})\b", re.I
)
_PLAN_LINE = re.compile(r"^(?:plan|subscription|membership|product)\s*[:|]\s*(.+)$", re.I)
_PLAN_IN_TEXT = re.compile(r"\bfor ([A-Z][\w']*(?: [A-Z0-9][\w']*){0,4})")


def read_receipt(subject: str, lines: list[Line]) -> Claims | None:
    """Return claims when this is plainly a receipt, otherwise None."""
    text = "\n".join(ln.text for ln in lines)
    if not _RECEIPT.search(f"{subject}\n{text}") or _NOT_PLAIN.search(text):
        return None
    priced = [(ln, find_amounts(ln.text)) for ln in lines]
    amounts = {a.money for _, found in priced for a in found}
    if len(amounts) != 1:
        return None
    price_line = next(ln for ln, found in priced if found)
    claims: Claims = {
        "plan_name": [],
        "account_hint": [],
        "new_price": [Claim(str(amounts.pop()), price_line.number)],
        "billing_period": [],
        "renewal_date": [],
    }
    for ln in lines:
        plan = _PLAN_LINE.search(ln.text) or _PLAN_IN_TEXT.search(ln.text)
        if plan and not claims["plan_name"]:
            claims["plan_name"] = [Claim(plan[1].strip(), ln.number)]
        if account := _ACCOUNT.search(ln.text):
            claims["account_hint"] = [Claim(account[1], ln.number)]
        periods = find_periods(ln.text)
        if len(periods) == 1 and not claims["billing_period"]:
            claims["billing_period"] = [Claim(periods[0][0].name, ln.number)]
        if _NEXT.search(ln.text):
            claims["renewal_date"] = [Claim("next", ln.number)]
    return claims
