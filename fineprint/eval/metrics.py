"""Scoring. Plain functions over plain data, so each can be tested with a few lines."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

SENTENCES = frozenset({"if_nothing", "how_to_cancel"})
AMOUNTS = frozenset({"old_price", "new_price"})
DATES = frozenset({"effective_date", "renewal_date", "trial_end_date"})


@dataclass(frozen=True)
class Score:
    label: str
    precision: float
    recall: float
    support: int

    @property
    def f1(self) -> float:
        total = self.precision + self.recall
        return 2 * self.precision * self.recall / total if total else 0.0


VALUES = (
    AMOUNTS | DATES | {"deadline", "plan_name", "account_hint", "billing_period", "affects_user"}
)


def ratio(part: float, whole: float) -> float:
    return part / whole if whole else 0.0


def scores(pairs: Sequence[tuple[str, str]], labels: Iterable[str]) -> list[Score]:
    """``pairs`` are (gold, got)."""
    out = []
    for label in labels:
        right = sum(g == p == label for g, p in pairs)
        said, true = sum(p == label for _, p in pairs), sum(g == label for g, _ in pairs)
        out.append(Score(label, ratio(right, said), ratio(right, true), true))
    return out


def macro_f1(found: Sequence[Score]) -> float:
    present = [s.f1 for s in found if s.support]
    return ratio(sum(present), len(present))


@dataclass
class FieldCount:
    """What happened to one field over many emails."""

    right: int = 0
    wrong: int = 0  # a value was shown and it is not the true one
    invented: int = 0  # a value was shown and the email states none
    missed: int = 0  # the email states it, and we showed "unknown" or nothing
    blank: int = 0  # the email does not state it, and we showed nothing

    @property
    def stated(self) -> int:
        return self.right + self.wrong + self.missed

    @property
    def shown(self) -> int:
        return self.right + self.wrong + self.invented

    @property
    def exact(self) -> float:
        return ratio(self.right, self.stated)

    @property
    def wrong_rate(self) -> float:
        return ratio(self.wrong + self.invented, self.shown)

    def __add__(self, other: FieldCount) -> FieldCount:
        return FieldCount(
            self.right + other.right, self.wrong + other.wrong, self.invented + other.invented,
            self.missed + other.missed, self.blank + other.blank,
        )  # fmt: skip


@dataclass
class FieldTable:
    fields: dict[str, FieldCount] = field(default_factory=dict)
    mistakes: list[dict[str, Any]] = field(default_factory=list)

    def group(self, names: Iterable[str]) -> FieldCount:
        return sum((c for n, c in self.fields.items() if n in set(names)), FieldCount())

    @property
    def total(self) -> FieldCount:
        return self.group(self.fields)


def same_value(name: str, want: Mapping[str, str], got: str) -> bool:
    """Sentences count when one contains the other. Everything else must match exactly."""
    if name in SENTENCES:
        return want["text"] in got or got in want["text"]
    return got == want["value"]


def field_table(
    items: Iterable[tuple[str, Iterable[str], Mapping[str, Mapping[str, str]], Mapping[str, str]]],
) -> FieldTable:
    """``items`` are (message id, fields to look at, gold values, values shown)."""
    table = FieldTable()
    for message_id, names, gold, got in items:
        for name in names:
            count = table.fields.setdefault(name, FieldCount())
            want, value = gold.get(name), got.get(name)
            if want is None:
                if value is None:
                    count.blank += 1
                else:
                    count.invented += 1
                    table.mistakes.append(
                        {"message": message_id, "field": name, "gold": None, "shown": value}
                    )
            elif value is None:
                count.missed += 1
            elif same_value(name, want, value):
                count.right += 1
            else:
                count.wrong += 1
                table.mistakes.append(
                    {"message": message_id, "field": name, "gold": want["value"], "shown": value}
                )
    return table


@dataclass(frozen=True)
class DiffScore:
    pairs: int
    gold: int
    found: int  # gold changes that were reported as real changes
    reported: int  # everything that was reported as a real change
    rewordings: int
    false_alarms: int  # re-wordings reported as real changes
    category_right: int

    @property
    def precision(self) -> float:
        return ratio(self.found, self.reported)

    @property
    def recall(self) -> float:
        return ratio(self.found, self.gold)


def _holds(sentence: str | None, wanted: str | None) -> bool:
    if not sentence or not wanted:
        return False
    a, b = (" ".join(t.split()) for t in (sentence, wanted))
    return a in b or b in a


def diff_score(
    pairs: Sequence[tuple[Sequence[Mapping[str, Any]], Sequence[Mapping[str, Any]]]],
) -> DiffScore:
    """``pairs`` are (gold changes, reported changes) for each pair of versions."""
    count: Counter[str] = Counter()
    for gold, reported in pairs:
        real = [g for g in gold if g["substantive"]]
        words = [g for g in gold if not g["substantive"] and g["kind"] == "changed"]
        shown = [r for r in reported if r["substantive"] is not False]
        used: set[int] = set()
        for g in real:
            for n, r in enumerate(shown):
                if n not in used and (
                    _holds(r["after"], g["new"]) or _holds(r["before"], g["old"])
                ):
                    used.add(n)
                    count["found"] += 1
                    count["category"] += r["category"] == g["category"]
                    break
        count["false"] += sum(
            any(_holds(r["after"], g["new"]) or _holds(r["before"], g["old"]) for r in shown)
            for g in words
        )
        count["gold"] += len(real)
        count["reported"] += len(shown)
        count["words"] += len(words)
    return DiffScore(
        len(pairs), count["gold"], count["found"], count["reported"], count["words"],
        count["false"], count["category"],
    )  # fmt: skip


def percentile(values: Sequence[float], share: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(share * (len(ordered) - 1)))]
