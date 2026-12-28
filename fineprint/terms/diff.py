"""Compare two versions of the same terms, section by section and sentence by sentence.

Code finds *what* moved. A model is asked only about the sentences that differ, and only whether the
difference matters to a customer. It is not asked at all when code can already prove the answer.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel
from rapidfuzz import fuzz

from fineprint.lines import split_lines
from fineprint.terms.document import Section, TermsDocument

SAME_SECTION = 55.0
SAME_SENTENCE = 55.0


class Category(StrEnum):
    PRICE_FEES = "price_fees"
    AUTO_RENEWAL = "auto_renewal"
    CANCELLATION = "cancellation_refunds"
    NOTICE = "notice_periods"
    DATA = "data_privacy"
    DISPUTES = "disputes"
    SERVICE = "service_changes"
    OTHER = "other"


CATEGORY_NAMES = {
    Category.PRICE_FEES: "Price and fees",
    Category.AUTO_RENEWAL: "Auto-renewal",
    Category.CANCELLATION: "Cancellation and refunds",
    Category.NOTICE: "Notice periods",
    Category.DATA: "Data sharing and privacy",
    Category.DISPUTES: "Dispute resolution",
    Category.SERVICE: "Service changes",
    Category.OTHER: "Other",
}


class ClauseChange(BaseModel):
    kind: Literal["added", "removed", "changed"]
    section: str
    before: str | None = None
    after: str | None = None
    new_section: bool = False
    # What code can prove without a model: a number, duration, amount or negation differs.
    proof: str | None = None
    substantive: bool | None = None
    category: Category | None = None
    summary: str | None = None
    judged_by: Literal["code", "model", "not_judged"] = "not_judged"


class TermsDiff(BaseModel):
    changes: list[ClauseChange]
    renamed: list[tuple[str, str]] = []
    moved: list[str] = []


@dataclass(frozen=True)
class Pair:
    old: Section | None
    new: Section | None


def _plain(text: str) -> str:
    return re.sub(r"[^\w%]+", " ", text.casefold()).strip()


def _closeness(old: Section, new: Section) -> float:
    """Title and content both count. A renamed section keeps its text; a rewritten one its title."""
    title = fuzz.token_sort_ratio(_plain(old.title), _plain(new.title))
    text = fuzz.token_sort_ratio(_plain(old.text), _plain(new.text))
    return max(0.4 * title + 0.6 * text, 0.95 * text, 0.75 * title if title >= 95 else 0.0)


def align(old: TermsDocument, new: TermsDocument) -> list[Pair]:
    """Match sections best-first, so order and numbering never matter."""
    scored = sorted(
        (
            (_closeness(a, b), i, j)
            for i, a in enumerate(old.sections)
            for j, b in enumerate(new.sections)
        ),
        key=lambda t: (-t[0], abs(t[1] - t[2]), t[1]),
    )
    to_old: dict[int, int] = {}
    used: set[int] = set()
    for score, i, j in scored:
        if score >= SAME_SECTION and i not in used and j not in to_old:
            to_old[j] = i
            used.add(i)
    pairs = [
        Pair(old.sections[to_old[j]] if j in to_old else None, b)
        for j, b in enumerate(new.sections)
    ]
    return pairs + [Pair(a, None) for i, a in enumerate(old.sections) if i not in used]


# --- what code can prove ----------------------------------------------------------------------------

_WORD_NUMBERS = {
    "a": "1", "an": "1", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
    "seven": "7", "eight": "8", "nine": "9", "ten": "10", "twelve": "12", "fourteen": "14",
    "thirty": "30", "sixty": "60", "ninety": "90", "once": "1", "twice": "2",
}  # fmt: skip
_UNIT = r"(?:business |working |calendar )?(?:hours?|days?|weeks?|months?|years?)"
_FIGURE = re.compile(r"\d[\d,]*(?:\.\d+)?%?")
_SPELLED = re.compile(
    rf"\b({'|'.join(_WORD_NUMBERS)})\b(?=[\s-]+(?:{_UNIT}|times?|devices?|people|guests?))", re.I
)
_NEGATION = re.compile(
    r"\b(?:not|never|no longer|cannot|can't|won't|don't|doesn't|unable|without)\b|n't\b", re.I
)
_WEAK = re.compile(r"\b(?:cannot|can't|do not|don't)\s+(?:promise|guarantee)\b", re.I)


def figures(text: str) -> list[str]:
    """Every number in the sentence, with "two months" and "2 months" reading the same."""
    found = [m.group().replace(",", "") for m in _FIGURE.finditer(text)]
    found += [_WORD_NUMBERS[m[1].lower()] for m in _SPELLED.finditer(text)]
    return sorted(found)


def prove(before: str, after: str) -> str | None:
    """A reason the meaning must differ, or None when only the wording is known to differ."""
    old, new = figures(before), figures(after)
    if old != new:
        gone = [f for f in old if f not in new]
        came = [f for f in new if f not in old]
        if gone and came:
            return f"a number changed from {', '.join(gone)} to {', '.join(came)}"
        if came:
            return f"a number was added: {', '.join(came)}"
        if gone:
            return f"a number was removed: {', '.join(gone)}"
    denies = [bool(_NEGATION.search(t)) for t in (before, after)]
    if denies[0] != denies[1]:
        return "one version says “not” and the other does not"
    return None


# --- sentence diff ----------------------------------------------------------------------------------


def sentences(text: str) -> list[str]:
    return [ln.text for ln in split_lines(text)]


def _pair_sentences(old: list[str], new: list[str]) -> list[tuple[str | None, str | None]]:
    """Drop sentences present in both, then pair what is left by similarity."""
    kept = {_plain(s) for s in old} & {_plain(s) for s in new}
    a = [s for s in old if _plain(s) not in kept]
    b = [s for s in new if _plain(s) not in kept]
    scored = sorted(
        ((_similar(x, y), i, j) for i, x in enumerate(a) for j, y in enumerate(b)),
        key=lambda t: (-t[0], abs(t[1] - t[2])),
    )
    match: dict[int, int] = {}
    for score, i, j in scored:
        if score >= SAME_SENTENCE and i not in match and j not in match.values():
            match[i] = j
    _pair_replacements(old, new, a, b, match)
    out: list[tuple[str | None, str | None]] = [
        (a[i], b[match[i]] if i in match else None) for i in range(len(a))
    ]
    return out + [(None, y) for j, y in enumerate(b) if j not in match.values()]


def _pair_replacements(
    old: list[str], new: list[str], a: list[str], b: list[str], match: dict[int, int]
) -> None:
    """A sentence that took another's exact place replaced it, however different it reads.

    "Pausing is free of charge." followed by "Pausing costs 20 AED a month." is one change.
    """
    anchors_old = [_plain(s) for s in old if s not in a or a.index(s) in match]
    paired = {b[j]: _plain(a[i]) for i, j in match.items()}
    slot_old = {
        _slot(s, old, lambda t: _plain(t) if _plain(t) in anchors_old else None): s
        for s in a
        if a.index(s) not in match
    }
    for j, y in enumerate(b):
        if j in match.values():
            continue
        slot = _slot(y, new, lambda t: paired.get(t, _plain(t) if t not in b else None))
        if (x := slot_old.pop(slot, None)) is not None:
            match[a.index(x)] = j


def _slot(sentence: str, within: list[str], anchor: Callable[[str], str | None]) -> str:
    """The nearest unchanged sentence before this one."""
    before = within[: within.index(sentence)]
    return next((found for t in reversed(before) if (found := anchor(t))), "")


def _similar(x: str, y: str) -> float:
    return max(
        fuzz.token_sort_ratio(_plain(x), _plain(y)),
        0.85 * fuzz.token_set_ratio(_plain(x), _plain(y)),
    )


def compare(old: TermsDocument, new: TermsDocument) -> TermsDiff:
    changes: list[ClauseChange] = []
    renamed: list[tuple[str, str]] = []
    pairs = align(old, new)
    for pair in pairs:
        if pair.new is None and pair.old is not None:
            changes += [
                ClauseChange(kind="removed", section=pair.old.title, before=s)
                for s in sentences(pair.old.text)
            ]
        elif pair.old is None and pair.new is not None:
            changes += [
                ClauseChange(kind="added", section=pair.new.title, after=s, new_section=True)
                for s in sentences(pair.new.text)
            ]
        elif pair.old and pair.new:
            if _plain(pair.old.title) != _plain(pair.new.title):
                renamed.append((pair.old.title, pair.new.title))
            for x, y in _pair_sentences(sentences(pair.old.text), sentences(pair.new.text)):
                changes.append(
                    ClauseChange(
                        kind="changed" if x and y else ("added" if y else "removed"),
                        section=pair.new.title,
                        before=x,
                        after=y,
                        proof=prove(x, y) if x and y else None,
                    )
                )
    return TermsDiff(changes=_drop_moves(changes), renamed=renamed, moved=_moved(old, pairs))


def _drop_moves(changes: list[ClauseChange]) -> list[ClauseChange]:
    """A sentence removed from one section and added word for word to another did not change."""
    gone = {_plain(c.before) for c in changes if c.kind == "removed" and c.before}
    came = {_plain(c.after) for c in changes if c.kind == "added" and c.after}
    same = gone & came
    return [
        c for c in changes if c.kind == "changed" or _plain(c.before or c.after or "") not in same
    ]


def _moved(old: TermsDocument, pairs: list[Pair]) -> list[str]:
    """Sections that kept their text but changed place relative to the others."""
    kept = [p for p in pairs if p.old and p.new]
    before = [next(i for i, s in enumerate(old.sections) if s is p.old) for p in kept]
    # The longest increasing run stayed put; everything outside it moved.
    best: list[list[int]] = []
    for k, place in enumerate(before):
        options = [run for run in best if before[run[-1]] < place]
        best.append([*max(options, key=lambda r: len(r), default=[]), k])
    stayed = set(max(best, key=lambda r: len(r), default=[]))
    return [p.new.title for k, p in enumerate(kept) if k not in stayed and p.new]
