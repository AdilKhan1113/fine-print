"""What the assistant may propose. Four kinds, and none of them can reach another person."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

ActionKind = Literal["reminder", "draft_cancel", "draft_keep_price", "review_plan"]
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class Reminder(BaseModel):
    """A calendar entry the user downloads, or has added to a calendar this app made."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["reminder"] = "reminder"
    title: Short
    day: date
    notes: str = Field(default="", max_length=2000)


class Draft(BaseModel):
    """An email the user can read, change and send themselves. This app cannot send it."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["draft_cancel", "draft_keep_price"]
    to: str = Field(default="", max_length=200, pattern=r"^(?:[^@\s,;<>]+@[^@\s,;<>]+)?$")
    subject: Short
    body: str = Field(min_length=1, max_length=5000)


class ReviewPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["review_plan"] = "review_plan"
    plan_id: str
    note: str = Field(default="", max_length=500)


Payload = Annotated[Reminder | Draft | ReviewPlan, Field(discriminator="kind")]


class Proposal(BaseModel):
    payload: Payload
    why: str
