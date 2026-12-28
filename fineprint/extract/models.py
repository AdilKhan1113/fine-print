from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from fineprint.classify.models import Label
from fineprint.money.amounts import Money
from fineprint.money.periods import BillingPeriod

FieldName = Literal[
    "provider", "plan_name", "account_hint", "old_price", "new_price", "billing_period",
    "effective_date", "renewal_date", "trial_end_date", "deadline", "affects_user", "if_nothing",
    "how_to_cancel", "terms_link",
]  # fmt: skip

# Asking only for what this kind of email can contain keeps prompts short and removes a whole class
# of mistakes, such as a "cancel-by date" on a receipt.
FIELDS: dict[Label, tuple[FieldName, ...]] = {
    Label.PRICE_CHANGE: (
        "plan_name", "account_hint", "old_price", "new_price", "billing_period", "effective_date",
        "deadline", "affects_user", "if_nothing", "how_to_cancel",
    ),
    Label.TERMS_UPDATE: (
        "plan_name", "account_hint", "effective_date", "deadline", "affects_user", "if_nothing",
        "how_to_cancel",
    ),
    Label.RENEWAL_NOTICE: (
        "plan_name", "account_hint", "old_price", "new_price", "billing_period", "renewal_date",
        "deadline", "if_nothing", "how_to_cancel",
    ),
    Label.TRIAL_ENDING: (
        "plan_name", "account_hint", "new_price", "billing_period", "trial_end_date", "deadline",
        "if_nothing", "how_to_cancel",
    ),
    Label.SIGNUP_CONFIRMATION: (
        "plan_name", "account_hint", "new_price", "billing_period", "renewal_date", "trial_end_date",
    ),
    Label.BILLING_RECEIPT: (
        "plan_name", "account_hint", "new_price", "billing_period", "renewal_date",
    ),
    Label.CANCELLATION_CONFIRMATION: ("plan_name", "account_hint", "effective_date"),
}  # fmt: skip


class Value(BaseModel):
    """One extracted value and the evidence for it.

    ``verified`` means code read the value out of ``body[start:end]``. ``unknown`` carries a reason
    and never a guess.
    """

    status: Literal["verified", "unknown", "not_stated"]
    value: str | None = None
    display: str | None = None
    start: int | None = None
    end: int | None = None
    quote: str | None = None
    quote_start: int | None = None
    quote_end: int | None = None
    confidence: Literal["high", "medium"] | None = None
    note: str | None = None
    reason: str | None = None

    @classmethod
    def unknown(cls, reason: str) -> Value:
        return cls(status="unknown", reason=reason)

    @classmethod
    def not_stated(cls) -> Value:
        return cls(status="not_stated", reason="the email does not say")


class Extraction(BaseModel):
    label: Label
    notice_date: date
    fields: dict[FieldName, Value] = Field(default_factory=dict)

    def get(self, name: FieldName) -> str | None:
        field = self.fields.get(name)
        return field.value if field and field.status == "verified" else None

    def money(self, name: FieldName) -> Money | None:
        raw = self.get(name)
        if raw is None:
            return None
        amount, currency = raw.split()
        return Money.of(amount, currency)

    def day(self, name: FieldName) -> date | None:
        raw = self.get(name)
        return date.fromisoformat(raw) if raw else None

    def period(self) -> BillingPeriod | None:
        raw = self.get("billing_period")
        return BillingPeriod.parse(raw) if raw else None
