from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class Label(StrEnum):
    PRICE_CHANGE = "price_change"
    TERMS_UPDATE = "terms_update"
    RENEWAL_NOTICE = "renewal_notice"
    TRIAL_ENDING = "trial_ending"
    BILLING_RECEIPT = "billing_receipt"
    SIGNUP_CONFIRMATION = "signup_confirmation"
    CANCELLATION_CONFIRMATION = "cancellation_confirmation"
    MARKETING = "marketing"
    OTHER = "other"


RELEVANT = frozenset(Label) - {Label.MARKETING, Label.OTHER}
NOTICES = frozenset(
    {Label.PRICE_CHANGE, Label.TERMS_UPDATE, Label.RENEWAL_NOTICE, Label.TRIAL_ENDING}
)
Method = Literal["prefilter", "receipt_rules", "model", "model_failed"]


class ClassifyAnswer(BaseModel):
    """What the model returns."""

    label: Label = Field(description="the one label that fits the main purpose of the email")
    confidence: Literal["high", "medium", "low"]


class Classification(BaseModel):
    label: Label
    confidence: Literal["high", "medium", "low"]
    method: Method
    reason: str = ""
