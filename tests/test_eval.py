"""The scoring itself is tested, or its numbers would mean nothing."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

import pytest

from fineprint.eval.gold import load_gold
from fineprint.eval.metrics import FieldCount, diff_score, field_table, macro_f1, percentile, scores
from fineprint.eval.report import render, spot_sheet
from fineprint.eval.run import Asked, RunResult, retrieval, run
from fineprint.settings import DEMO_NOW, Settings
from tests.conftest import DEMO, database_url
from tests.demo import DemoRun


def test_label_scores() -> None:
    got = {
        s.label: s
        for s in scores([("a", "a"), ("a", "b"), ("b", "b"), ("b", "b")], ["a", "b", "c"])
    }
    assert (got["a"].precision, got["a"].recall, got["a"].support) == (1, 0.5, 2)
    assert got["b"].precision == pytest.approx(2 / 3) and got["b"].recall == 1
    assert got["a"].f1 == pytest.approx(2 / 3) and got["c"].f1 == 0
    assert macro_f1(list(got.values())) == pytest.approx((2 / 3 + 0.8) / 2)  # c never occurs


def test_field_outcomes_are_kept_apart() -> None:
    gold = {
        "new_price": {"value": "5.00 AED", "text": "5 AED"},
        "if_nothing": {"value": "x", "text": "it renews"},
    }
    names = ["new_price", "deadline", "if_nothing", "old_price"]
    items = [
        ("1", names, gold, {"new_price": "5.00 AED", "if_nothing": "Otherwise it renews."}),
        ("2", names, gold, {"new_price": "6.00 AED", "deadline": "2026-01-01"}),
        ("3", names, gold, {}),
    ]
    t = field_table(items)
    assert t.fields["new_price"] == FieldCount(right=1, wrong=1, missed=1)
    assert t.fields["deadline"] == FieldCount(invented=1, blank=2)
    assert t.fields["if_nothing"] == FieldCount(right=1, missed=2)
    assert t.total.exact == pytest.approx(2 / 6) and t.total.wrong_rate == pytest.approx(2 / 4)
    assert [m["message"] for m in t.mistakes] == ["2", "2"]


def test_terms_scores_punish_missed_changes_and_false_alarms() -> None:
    def gold(
        old: str | None, new: str | None, real: bool, category: str | None = None
    ) -> dict[str, Any]:
        return {
            "old": old,
            "new": new,
            "substantive": real,
            "category": category,
            "kind": "changed",
        }

    def shown(
        before: str | None, after: str | None, real: bool | None, category: str | None = None
    ) -> dict[str, Any]:
        return {"before": before, "after": after, "substantive": real, "category": category}

    truth = [
        gold("a fee", "a big fee", True, "price_fees"),
        gold("one way", "another way", False),
        gold("gone", None, True, "other"),
    ]
    perfect = [
        shown("a fee", "a big fee", True, "price_fees"),
        shown("one way", "another way", False),
        shown("gone", None, True, "other"),
    ]
    d = diff_score([(truth, perfect)])
    assert (d.precision, d.recall, d.false_alarms, d.category_right) == (1, 1, 0, 2)
    # An unjudged difference is shown to the user, so it counts as reported.
    bad = [
        shown("a fee", "a big fee", False),
        shown("one way", "another way", None),
        shown("gone", None, True, "price_fees"),
    ]
    d = diff_score([(truth, bad)])
    assert (d.found, d.reported, d.false_alarms, d.category_right) == (1, 2, 1, 0)


def test_percentile() -> None:
    assert (
        percentile([], 0.5) == 0
        and percentile([3, 1, 2], 0.5) == 2
        and percentile([1, 2, 3], 1) == 3
    )


def _asked(n: int, text: str) -> Asked:
    return Asked(
        id=f"q{n:02}",
        question="Q?",
        status="answered",
        text=text,
        citations=[("Halyra: Fees", "A fee.")],
    )


def test_the_human_verdicts_survive_until_the_answer_changes(tmp_path: Path) -> None:
    path = tmp_path / "spot.csv"

    def sheet(first: str) -> tuple[int, int]:
        questions = [_asked(1, first), *(_asked(n, "same") for n in range(2, 20))]
        result = RunResult(
            model="m",
            mail=[],
            totals=[],
            unapproved=0,
            performed=0,
            terms=[],
            questions=questions,
            exposed=[],
        )
        return spot_sheet(result, path)

    assert sheet("a") == (0, 0)
    rows = list(csv.reader(path.open(encoding="utf-8")))
    assert len(rows) == 16
    rows[1][-1], rows[2][-1] = "Yes", "no"
    with path.open("w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows(rows)
    assert sheet("a") == (2, 1)
    assert sheet("b") == (1, 0)


@pytest.mark.db
def test_a_perfect_model_scores_perfectly(demo: DemoRun, tmp_path: Path) -> None:
    """The gold model points at every fact, so anything below 100% is a bug in the pipeline or the scoring."""
    gold = load_gold(DEMO)
    settings = Settings(
        database_url=database_url(), demo_now=DEMO_NOW, var_dir=tmp_path, embedding="hash"
    )
    result = run(settings, demo.app.model, gold, lambda _: None)
    ranks = retrieval(settings, demo.app.model, gold, lambda _: None)
    page = render(gold, result, [("hosted", None)], ranks, (0, 0), "")
    summary = [ln for ln in page.splitlines() if ln.startswith(("| dev |", "| test |"))][:2]
    assert result.totals == ["6,840 AED"] and result.unapproved == 0
    dev, test = summary
    assert "| 100% | 100% | 0% | 0 | 100% | 100% |" in dev, dev
    # One known false alarm in the comparison of terms, where a re-wording adds a "cannot". The rule that
    # reports it cannot be overruled by any model, not even a perfect one. See docs/INTERVIEW-NOTES.md.
    assert "| 100% | 100% | 0% | 0 | 94.7% | 100% |" in test, test
    assert "| 213 | 213 of 213 |" in page and "| 1 | 1 of 1 |" in page  # plans
    assert "not run" in page and "not done yet" in page
    assert all(m.ungrounded == [] for m in result.mail)
    assert [m.id for m in result.mail if m.flagged] == [
        i for i, r in gold.rows.items() if r["injection"]
    ]
