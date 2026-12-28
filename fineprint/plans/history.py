"""What the subscriptions cost per year, month by month."""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel

from fineprint.money.amounts import Money
from fineprint.money.dates import add_months
from fineprint.money.periods import BillingPeriod, annual_cost


class Point(BaseModel):
    month: date
    minor: int
    text: str


def yearly_cost_by_month(events: list[dict[str, Any]], today: date, currency: str) -> list[Point]:
    """The yearly cost of everything active at the end of each month, in one currency."""
    priced = [e for e in events if e["currency"] == currency or e["kind"] == "cancelled"]
    if not priced:
        return []
    out: list[Point] = []
    month = min(e["day"] for e in priced).replace(day=1)
    while month <= today:
        end = add_months(month, 1)
        cost: dict[str, Money] = {}
        for e in priced:
            if e["day"] >= end or e["day"] > today:
                continue
            if (
                e["kind"] in {"cancelled", "trial started"}
                or not e["period"]
                or e["price_minor"] is None
            ):
                cost.pop(e["plan_id"], None)
            else:
                price = Money(e["price_minor"], currency)
                cost[e["plan_id"]] = annual_cost(price, BillingPeriod.parse(e["period"])).money
        total = sum((m.minor for m in cost.values()), 0)
        out.append(Point(month=month, minor=total, text=str(Money(total, currency))))
        month = end
    return out
