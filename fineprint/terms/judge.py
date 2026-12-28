"""Ask a model which wording differences matter, and keep it honest."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from fineprint.llm.base import Meter, Model, ModelError
from fineprint.llm.prompting import as_data
from fineprint.terms.diff import Category, ClauseChange, TermsDiff, figures
from fineprint.terms.prompts import JUDGE_SYSTEM, judge_user, show_change

BATCH = 6


class Judgement(BaseModel):
    number: int
    effect: Literal["same", "different"]
    category: Category
    summary: str


class Judgements(BaseModel):
    changes: list[Judgement]


def _apply(change: ClauseChange, got: Judgement) -> ClauseChange:
    """Code's proof always wins: a changed number can never be waved through as re-wording."""
    substantive = got.effect == "different" or change.proof is not None
    known = set(figures(f"{change.before or ''} {change.after or ''}"))
    grounded = set(figures(got.summary)) <= known
    return change.model_copy(
        update={
            "substantive": substantive,
            "category": got.category if substantive else None,
            "summary": got.summary.strip() if substantive and grounded else None,
            "judged_by": "code" if change.proof else "model",
        }
    )


def judge(diff: TermsDiff, title: str, model: Model, meter: Meter) -> TermsDiff:
    """Only sentences that differ are sent. Anything left unjudged is shown to the user as it is."""
    out: list[ClauseChange] = []
    for at in range(0, len(diff.changes), BATCH):
        batch = diff.changes[at : at + BATCH]
        data = "\n\n".join(show_change(n, c) for n, c in enumerate(batch, 1))
        answers: dict[int, Judgement] = {}
        try:
            meter.check()
            answer, usage = model.ask(
                "terms", JUDGE_SYSTEM, judge_user(title, as_data(data, "terms")), Judgements
            )
            meter.add(usage)
            answers = {j.number: j for j in answer.changes}
        except ModelError:
            pass
        for n, change in enumerate(batch, 1):
            if n in answers:
                out.append(_apply(change, answers[n]))
            elif change.proof:
                out.append(change.model_copy(update={"substantive": True, "judged_by": "code"}))
            else:
                out.append(change)
    return diff.model_copy(update={"changes": out})
