"""Changes as the user sees them today: urgency and countdown depend on the current date."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel

from fineprint.agent.assess import Impact, Urgency, urgency
from fineprint.classify.models import Label
from fineprint.db.store import Row, Store


class ChangeView(BaseModel):
    id: int
    message_id: str
    label: Label
    subject: str
    provider: str
    plan_id: str | None
    plan_name: str | None
    headline: str
    urgency: Urgency
    days_left: int | None
    act_by: date | None
    received: date
    sent_at: datetime
    pending: int
    which_plan: list[str]
    flagged: bool
    needs_attention: bool
    closed: bool
    confidence: str | None
    clause_changes: int


def view(row: Row, today: date) -> ChangeView:
    impact = Impact.model_validate(row["impact"])
    received = row["notice_at"].date()
    level, days = urgency(row["act_by"], row["key_date"], received, today)
    diff: dict[str, Any] = (row["terms"] or {}).get("diff") or {}
    match = row["match"]
    return ChangeView(
        id=row["id"], message_id=row["message_id"], label=row["label"], subject=row["subject"],
        provider=row["provider"] or row["origin_name"], plan_id=row["plan_id"], plan_name=row["plan_name"],
        headline=impact.headline, urgency=level, days_left=days, act_by=row["act_by"], received=received,
        sent_at=row["sent_at"], pending=row["pending"],
        which_plan=match.get("candidates", []) if match.get("status") == "ambiguous" else [],
        flagged=bool(row["flags"]), closed=row["closed"], confidence=row["confidence"],
        needs_attention=level != "past" and impact.affects_user and not row["closed"],
        clause_changes=sum(c.get("substantive") is not False for c in diff.get("changes", [])),
    )  # fmt: skip


_ORDER = {"high": 0, "medium": 1, "low": 2, "past": 3}


def inbox(store: Store, today: date) -> list[ChangeView]:
    """What needs a decision first, most urgent on top; then everything else, newest first."""
    seen = [view(r, today) for r in store.changes()]
    return sorted(
        seen,
        key=lambda c: (
            not c.needs_attention,
            _ORDER[c.urgency] if c.needs_attention else 0,
            c.act_by or date.max if c.needs_attention else date.max,
            -c.sent_at.timestamp(),
        ),
    )
