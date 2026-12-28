"""Request and response shapes for the browser."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from fineprint.agent.view import ChangeView
from fineprint.google.connect import Feature
from fineprint.ingest.models import Link
from fineprint.plans.history import Point
from fineprint.settings import ModelChoice

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Total(BaseModel):
    currency: str
    minor: int
    text: str


class Progress(BaseModel):
    running: bool
    done: int
    total: int
    failed: int
    problem: str | None = None


class Overview(BaseModel):
    today: date
    demo: bool
    model: str
    model_choice: ModelChoice
    messages: int
    attention: int
    totals: list[Total]
    progress: Progress


class ChangeDetail(BaseModel):
    change: ChangeView
    body: str
    links: list[Link]
    forwarded: bool
    flags: list[dict[str, Any]]
    extraction: dict[str, Any]
    impact: dict[str, Any]
    match: dict[str, Any]
    terms: dict[str, Any] | None
    actions: list[dict[str, Any]]
    plan_choices: list[PlanView]
    usage: dict[str, Any] | None


class DecisionIn(Strict):
    decision: Literal["approve", "reject"]
    payload: dict[str, Any] | None = None


class PlanChoice(Strict):
    plan_id: str


class PlanView(BaseModel):
    id: str
    provider: str
    name: str
    hint: str | None
    price: str | None
    amount: str | None
    currency: str | None
    period: str | None
    yearly: str | None
    yearly_formula: str | None
    renewal_date: date | None
    status: str
    origin: str
    confirmed: bool
    needs_review: bool


class PlansOut(BaseModel):
    plans: list[PlanView]
    totals: list[Total]
    history: dict[str, list[Point]]
    events: list[dict[str, Any]]


class PlanIn(Strict):
    provider: Name
    name: Name
    amount: Annotated[str, StringConstraints(pattern=r"^\d{1,9}(?:\.\d{1,3})?$")]
    currency: Annotated[str, StringConstraints(to_upper=True, pattern=r"^[A-Za-z]{3}$")] = "AED"
    period: Annotated[str, StringConstraints(max_length=30)] = "monthly"
    renewal_date: date | None = None
    hint: Annotated[str, StringConstraints(pattern=r"^\d{0,6}$")] = ""
    domain: Annotated[
        str, StringConstraints(max_length=120, pattern=r"^(?:[\w-]+(?:\.[\w-]+)+)?$")
    ] = ""


class PlanPatch(Strict):
    name: Name | None = None
    amount: Annotated[str, StringConstraints(pattern=r"^\d{1,9}(?:\.\d{1,3})?$")] | None = None
    period: Annotated[str, StringConstraints(max_length=30)] | None = None
    renewal_date: date | None = None
    status: Literal["trial", "active", "cancelled"] | None = None
    confirmed: bool | None = None
    needs_review: bool | None = None


class Question(Strict):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]


class VoiceIn(Strict):
    name: Annotated[str, StringConstraints(max_length=80)] = ""
    greeting: Annotated[str, StringConstraints(max_length=80)] = "Hello,"
    closing: Annotated[str, StringConstraints(max_length=80)] = "Kind regards,"


class SettingsPatch(Strict):
    model: ModelChoice | None = None
    reminder_days: Annotated[int, Field(ge=0, le=30)] | None = None
    weekend: Annotated[list[Annotated[int, Field(ge=0, le=6)]], Field(max_length=3)] | None = None
    fetch_terms: bool | None = None
    voice: VoiceIn | None = None


class GoogleView(BaseModel):
    configured: bool
    granted: list[Feature]
    problem: str | None = None


class SettingsView(BaseModel):
    model: ModelChoice
    model_names: dict[str, str]
    anthropic_key: bool
    reminder_days: int
    weekend: list[int]
    fetch_terms: bool
    voice: VoiceIn
    google: GoogleView
    timezone: str


class Passage(BaseModel):
    title: str
    text: str


class SourceView(BaseModel):
    """The full text behind a citation: an email, or one version of a company's terms."""

    kind: Literal["message", "terms"]
    title: str
    provider: str
    day: date
    url: str | None = None
    passages: list[Passage]


class DeleteIn(Strict):
    confirm: Literal["delete everything"]


class Deleted(BaseModel):
    rows_left: int
    files_removed: int
    google_confirmed: bool


class AuditRow(BaseModel):
    at: datetime
    event: str
    detail: dict[str, Any]
