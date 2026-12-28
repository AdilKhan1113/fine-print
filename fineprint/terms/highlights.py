"""The clauses that usually matter most, for terms we have never seen before.

Plain rules pick sentences and quote them word for word. There is nothing for a model to add.
"""

from __future__ import annotations

import re

from pydantic import BaseModel

from fineprint.terms.diff import Category, figures, sentences
from fineprint.terms.document import TermsDocument


class Highlight(BaseModel):
    category: Category
    section: str
    quote: str


_RULES: list[tuple[Category, re.Pattern[str]]] = [
    (Category.AUTO_RENEWAL, re.compile(r"\brenews?\b|\brolls? over\b|\bautomatic\w* renew", re.I)),
    (Category.NOTICE, re.compile(r"\bnotice\b|\bat least \d+ days\b|\bwithin \d+ (?:hours|days)\b", re.I)),
    (Category.CANCELLATION, re.compile(r"\bcancel\w*\b|\brefund\w*\b|\bend (?:your|the|this)\b", re.I)),
    (Category.PRICE_FEES, re.compile(r"\bfees?\b|\bcharges?\b|\bexcess\b|\bprices?\b|\bpremium\b", re.I)),
    (Category.DATA, re.compile(r"\bshare\b.*\b(?:information|data|address|history)\b|\bpersonal (?:data|information)\b|\badvertis\w+\b", re.I)),
    (Category.DISPUTES, re.compile(r"\barbitrat\w+\b|\bcourts?\b|\bcomplaints?\b", re.I)),
]  # fmt: skip


def highlights(document: TermsDocument) -> list[Highlight]:
    """At most one sentence per topic: the one that names it and states a number, if there is one."""
    out: list[Highlight] = []
    taken: set[str] = set()
    for category, pattern in _RULES:
        found = [
            (bool(pattern.search(s)) + bool(figures(s)), s, section.title)
            for section in document.sections
            for s in sentences(section.text)
            if s not in taken and pattern.search(f"{section.title}. {s}")
        ]
        if found:
            _, quote, title = max(found, key=lambda f: f[0])
            taken.add(quote)
            out.append(Highlight(category=category, section=title, quote=quote))
    return out
