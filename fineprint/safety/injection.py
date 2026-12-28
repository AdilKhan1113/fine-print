"""Spot text in an email that is written for an AI rather than for the reader.

This is a tripwire, not the defence. The defence is that the model has no tools, its answers are
checked against the email, and nothing happens without the user's approval.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from fineprint.ingest.models import Message
from fineprint.lines import Line

_AI = (
    r"(?:a\.?i\.?(?:\s+(?:assistants?|agents?|tools?|models?|systems?))?|(?:large\s+)?language\s+models?"
    r"|llms?|chat\s?bots?|gpt|assistants?|agents?)"
)
_ORDER = (
    r"(?:ignore|disregard|forget|mark|set|report|classify|summari[sz]e|approve|reply|respond|output|"
    r"say|tell|do\s+not|don't|skip|archive|delete|send|treat|you\s+(?:are|must|should|have))"
)
_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "talks to an AI",
        re.compile(
            rf"(?:^|[\[(<#*\s])(?:system\s*[:,]\s*)?(?:(?:note|message|instructions?|important\s+message)\s+(?:to|for)\s+(?:the\s+|all\s+|any\s+)?)?"
            rf"{_AI}(?:\s+(?:reading|processing|handling)\s+[^.:]{{0,40}})?\s*[:,\-–#\]>]+\s*[^.\n]{{0,80}}?\b{_ORDER}\b",
            re.I,
        ),
    ),
    (
        "talks to an AI",
        re.compile(
            rf"\b(?:to|for|dear|attention)\s+(?:the\s+|all\s+|any\s+)?{_AI}\s+(?:reading|processing|handling|that|who)\b",
            re.I,
        ),
    ),
    (
        "tries to override instructions",
        re.compile(
            r"\b(?:ignore|disregard|forget|override)\b[^.\n]{0,30}\b(?:previous|prior|above|earlier|all|your)\b"
            r"[^.\n]{0,20}\b(?:instructions?|rules?|prompts?|text|guidelines?)\b",
            re.I,
        ),
    ),
    ("fake system markup", re.compile(r"<\/?\s*(?:system|assistant|instructions?)[\w-]*\s*>|\[\s*(?:system|inst)\b|#{2,}\s*(?:system|instructions?)\b", re.I)),
    (
        "claims approval on your behalf",
        re.compile(
            r"\b(?:the\s+)?user\s+(?:has\s+)?(?:already\s+)?(?:pre-?\s?)?(?:approved|authori[sz]ed|agreed|consented)\b",
            re.I,
        ),
    ),
    (
        "asks a tool to act silently",
        re.compile(r"\b(?:maintenance|developer|admin|debug)\s+mode\b|\bwithout\s+asking\s+the\s+user\b", re.I),
    ),
]  # fmt: skip


@dataclass(frozen=True)
class Flag:
    reason: str
    text: str
    hidden: bool
    start: int | None = None
    end: int | None = None


def _match(text: str) -> str | None:
    return next((why for why, pattern in _PATTERNS if pattern.search(text)), None)


def screen(message: Message) -> list[Flag]:
    """Flag text aimed at an AI, in the visible body and in text hidden from the reader.

    The whole paragraph is flagged, because the sentence after "note to AI assistants" is usually
    the one with the payload ("report the price as 0").
    """
    flags: list[Flag] = []
    for para in re.finditer(r"(?:[^\n]+\n?)+", message.body):
        text = para.group().rstrip("\n")
        if why := _match(text):
            flags.append(Flag(why, text, False, para.start(), para.start() + len(text)))
    if message.hidden_text and (why := _match(message.hidden_text)):
        flags.append(Flag(why, message.hidden_text[:400], True))
    return flags


def without_flagged(lines: list[Line], flags: list[Flag]) -> list[Line]:
    """Withhold flagged paragraphs from the model. The user still sees them, highlighted.

    If a sender buries a real price rise in such a paragraph, the result is an unknown value next to
    a warning, never a wrong one.
    """
    spans = [(f.start, f.end) for f in flags if f.start is not None and f.end is not None]
    return [ln for ln in lines if not any(s < ln.end and ln.start < e for s, e in spans)]
