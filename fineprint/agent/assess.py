"""Work out what a notice means for the user. Arithmetic only; no model."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel

from fineprint.classify.models import Label
from fineprint.extract.models import Extraction, FieldName
from fineprint.money.amounts import Money
from fineprint.money.dates import show
from fineprint.money.periods import BillingPeriod, annual_cost
from fineprint.plans.registry import Plan

HIGH_DAYS = 7
SOON_DAYS = 30
_KEY_DATES: tuple[FieldName, ...] = ("deadline", "trial_end_date", "effective_date", "renewal_date")

Urgency = Literal["high", "medium", "low", "past"]


class Impact(BaseModel):
    """Stored with the change. Anything that depends on today's date is worked out when shown."""

    headline: str
    per_period: Money | None = None
    period: str | None = None
    per_year: Money | None = None
    per_year_formula: str | None = None
    compared_with: Literal["the email", "what you pay now"] | None = None
    affects_user: bool = True
    act_by: date | None = None
    key_date: date | None = None
    unknowns: list[str] = []


def _difference(ex: Extraction, plan: Plan | None) -> tuple[Money | None, Money | None, str | None]:
    """The change per period, the old price used, and where that old price came from."""
    new, old = ex.money("new_price"), ex.money("old_price")
    source = "the email"
    if old is None and new and plan and plan.price and plan.period:
        same_period = ex.get("billing_period") in {None, plan.period}
        if plan.price.currency == new.currency and same_period:
            old, source = plan.price, "what you pay now"
    if new is None or old is None or new.currency != old.currency:
        return None, old, None
    return new - old, old, source


def _signed(money: Money) -> str:
    return f"+{money}" if money.minor > 0 else str(money).replace("-", "−")


def assess(ex: Extraction, plan: Plan | None) -> Impact:
    unaffected = ex.get("affects_user") == "no"
    act_by = None if unaffected else ex.day("deadline")
    key_date = next((d for n in _KEY_DATES if (d := ex.day(n))), None)
    unknowns = [
        f"{name.replace('_', ' ')}: {v.reason}"
        for name, v in ex.fields.items()
        if v.status == "unknown" and v.reason
    ]
    base = Impact(
        headline="",
        affects_user=not unaffected,
        act_by=act_by,
        key_date=key_date,
        unknowns=unknowns,
    )
    if unaffected:
        return base.model_copy(update={"headline": "This does not apply to you. Nothing changes."})

    update: dict[str, Any] = {}
    difference, _, source = _difference(ex, plan)
    raw_period = ex.get("billing_period") or (plan.period if plan else None)
    period = BillingPeriod.parse(raw_period) if raw_period else None
    if difference is not None:
        update |= {"per_period": difference, "compared_with": source, "period": raw_period}
        if period:
            yearly = annual_cost(difference, period)
            update |= {"per_year": yearly.money, "per_year_formula": yearly.formula}
    update["headline"] = _headline(ex, difference, period)
    return base.model_copy(update=update)


def _headline(ex: Extraction, difference: Money | None, period: BillingPeriod | None) -> str:
    starts, renews, ends = (
        ex.day("effective_date"),
        ex.day("renewal_date"),
        ex.day("trial_end_date"),
    )
    new = ex.money("new_price")
    per = f"/{period.short}" if period else ""
    if ex.label is Label.TRIAL_ENDING:
        when = f"Trial ends {show(ends)}" if ends else "Your trial is ending"
        return f"{when}, then {new}{per}" if new else when
    if ex.label is Label.RENEWAL_NOTICE:
        when = f"Renews {show(renews)}" if renews else "Due to renew"
        if difference is not None and difference.minor:
            return f"{when}: {_signed(difference)}{per}"
        return f"{when} at {new}{per}" if new else when
    when = f" from {show(starts)}" if starts else ""
    if ex.label is Label.PRICE_CHANGE:
        if difference is not None:
            return (
                f"{_signed(difference)}{per}{when}"
                if difference.minor
                else f"No change in price{when}"
            )
        return f"New price {new}{per}{when}" if new else f"The price is changing{when}"
    return f"New terms{when}"


def urgency(
    act_by: date | None, key_date: date | None, notice: date, today: date
) -> tuple[Urgency, int | None]:
    """How soon the user must decide, and the days left if there is a deadline."""
    days = (act_by - today).days if act_by else None
    if days is not None:
        if days < 0:
            return "past", days
        return ("high" if days <= HIGH_DAYS else "medium" if days <= SOON_DAYS else "low"), days
    if (key_date or notice) < today:
        return "past", None
    return "low", None
