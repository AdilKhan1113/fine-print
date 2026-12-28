"""Split text into numbered lines: one sentence, table row or list item each, with offsets.

The model answers with a line number instead of copying a quote. It cannot misquote a number, and the
character span is exact because code already knows it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_ABBREVIATIONS = re.compile(
    r"(?:\b(?:Mr|Mrs|Ms|Dr|St|No|vs|etc|approx|incl|excl|Dhs|Inc|Ltd|e\.g|i\.e"
    r"|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)|\b[A-Z])\.$"
)
_BREAK = re.compile(r"(?<=[.!?…])[\"”')\]]*\s+(?=[\"“'(\[<#]*[A-Z0-9<\[#\u0600-\u06FF])")


@dataclass(frozen=True)
class Line:
    number: int
    start: int
    end: int
    text: str


def split_lines(text: str) -> list[Line]:
    out: list[Line] = []

    def add(start: int, end: int) -> None:
        raw = text[start:end]
        left = len(raw) - len(raw.lstrip())
        stripped = raw.strip()
        if stripped:
            s = start + left
            out.append(Line(len(out) + 1, s, s + len(stripped), stripped))

    for row in re.finditer(r"[^\n]+", text):
        begin = row.start()
        if " | " in row.group():  # a table row stays whole
            add(begin, row.end())
            continue
        for m in _BREAK.finditer(row.group()):
            at = row.start() + m.start()
            if _ABBREVIATIONS.search(text[begin:at]):
                continue
            add(begin, row.start() + m.end())
            begin = row.start() + m.end()
        add(begin, row.end())
    return out


def numbered(lines: list[Line]) -> str:
    return "\n".join(f"{ln.number}: {ln.text}" for ln in lines)
