"""Graph state. Plain JSON types only, so a checkpoint is readable and survives code changes."""

from __future__ import annotations

from typing import Any, Literal, TypedDict

from pydantic import BaseModel, model_validator

from fineprint.extract.models import FieldName


class State(TypedDict, total=False):
    message_id: str
    flags: list[dict[str, Any]]
    classification: dict[str, Any]
    claims: dict[FieldName, list[tuple[str, int]]]
    extract_error: str | None
    extraction: dict[str, Any]
    match: dict[str, Any]
    plan_id: str | None
    terms: dict[str, Any] | None
    impact: dict[str, Any]
    change_id: int
    approved_action: str | None
    usage: list[dict[str, Any]]
    fetches: int


class Decision(BaseModel):
    """The only thing that can resume a paused graph: one answer from the user about one item."""

    action_id: str | None = None
    decision: Literal["approve", "reject"] | None = None
    payload: dict[str, Any] | None = None
    plan_id: str | None = None

    @model_validator(mode="after")
    def _one_thing(self) -> Decision:
        about_action = self.action_id is not None and self.decision is not None
        if about_action == (self.plan_id is not None):
            raise ValueError("answer exactly one question: an action, or which plan this is about")
        return self
