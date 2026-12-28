"""The weekly digest. Shown in the app, and saved as an ``.eml`` file or a Gmail draft on request."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from pydantic import BaseModel

from fineprint.agent.view import ChangeView
from fineprint.money.dates import show
from fineprint.plans.registry import plan_label

NOTICE = "This is a summary of emails you received. It is not legal or financial advice."


class Digest(BaseModel):
    title: str
    decide: list[str]
    new: list[str]
    total: str

    def as_text(self) -> str:
        parts = [self.title, "", self.total]
        for heading, lines in (("Decide soon", self.decide), ("New this week", self.new)):
            parts += ["", heading, *(f"- {line}" for line in lines or ["Nothing"])]
        return "\n".join([*parts, "", NOTICE, ""])


def _line(c: ChangeView) -> str:
    name = plan_label(c.provider, c.plan_name)
    end = (
        f" Act by {show(c.act_by)} ({c.days_left} days left)."
        if c.act_by and (c.days_left or 0) >= 0
        else ""
    )
    return f"{name}: {c.headline}.{end}".replace("..", ".")


def build_digest(changes: list[ChangeView], totals: list[dict[str, Any]], today: date) -> Digest:
    week = today - timedelta(days=7)
    cost = " and ".join(t["text"] for t in totals) or "nothing we know of"
    return Digest(
        title=f"Fine Print, week to {show(today)}",
        decide=[_line(c) for c in changes if c.needs_attention],
        new=[_line(c) for c in changes if c.received >= week],
        total=f"Your subscriptions cost {cost} a year.",
    )
