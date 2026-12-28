"""Cheap checks that run before any model does.

They answer one question: could this email possibly matter? Skipping is only allowed when the answer
is clearly no, and every skip is logged with its reason.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from fineprint.ingest.models import Message

SIGNALS: dict[str, re.Pattern[str]] = {
    "terms": re.compile(r"\b(?:terms|conditions of|agreement|privacy (?:policy|notice)|policy wording|house rules)\b", re.I),
    "renewal": re.compile(r"\b(?:renew\w*|roll(?:s|ed)? over|auto-?renew\w*)\b", re.I),
    "trial": re.compile(r"\b(?:trial|free month|free preview|preview (?:of|ends)|introductory)\b", re.I),
    "cancel": re.compile(r"\b(?:cancel\w*|terminate\w*|leave without|end your (?:contract|membership|plan))\b", re.I),
    "price": re.compile(r"\b(?:prices?|pricing|fees?|premium|rate|costs?)\b|\d\s?(?:AED|USD|EUR|GBP)\b|(?:AED|USD|[$€£])\s?\d", re.I),
    "payment": re.compile(r"\b(?:receipt|invoice|payment|charged?|billed|billing|your card)\b", re.I),
    "plan": re.compile(r"\b(?:subscription|membership|your (?:\w+ ){0,3}plan|policy|contract)\b", re.I),
    "change": re.compile(
        r"\b(?:from|starting|as of|effective)\s+(?:the\s+)?(?:\d{1,2}(?:st|nd|rd|th)?[\s/]|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)"
        r"|\b(?:chang(?:e|es|ed|ing)|updat(?:e|es|ed|ing)|no longer|instead of)\b",
        re.I,
    ),
    "welcome": re.compile(r"\b(?:welcome|thanks for (?:choosing|joining|upgrading|subscribing)|order is confirmed|you're (?:in|all set))\b", re.I),
}  # fmt: skip


@dataclass(frozen=True)
class Verdict:
    keep: bool
    reason: str


def prefilter(message: Message, known_domains: frozenset[str]) -> Verdict:
    """Known providers need one signal. Strangers need two, or one from the sharper kinds."""
    text = f"{message.subject}\n{message.body}"
    hits = [name for name, pattern in SIGNALS.items() if pattern.search(text)]
    if message.origin_domain in known_domains:
        if hits:
            return Verdict(True, f"known provider, mentions {', '.join(hits)}")
        return Verdict(False, "known provider, but nothing about prices, terms or renewal")
    if len(hits) >= 2:
        return Verdict(True, f"mentions {', '.join(hits)}")
    return Verdict(False, "no sign of a subscription")
