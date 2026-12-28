"""My plans: built from sign-ups and receipts, corrected by the user."""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel
from rapidfuzz import fuzz

from fineprint.classify.models import Label
from fineprint.db.store import Row, Store
from fineprint.extract.models import Extraction
from fineprint.ingest.models import Message
from fineprint.money.amounts import Money
from fineprint.money.periods import AnnualCost, BillingPeriod, annual_cost


class Plan(BaseModel):
    id: str
    provider: str
    domain: str | None = None
    name: str
    hint: str | None = None
    price: Money | None = None
    period: str | None = None
    renewal_date: date | None = None
    status: Literal["trial", "active", "cancelled"] = "active"
    origin: Literal["detected", "manual"] = "detected"
    confirmed: bool = False
    needs_review: bool = False

    @classmethod
    def from_row(cls, row: Row) -> Plan:
        price = (
            Money(row["price_minor"], row["currency"]) if row["price_minor"] is not None else None
        )
        return cls(price=price, **{k: row[k] for k in cls.model_fields if k != "price"})

    def yearly(self) -> AnnualCost | None:
        if self.price is None or self.period is None:
            return None
        return annual_cost(self.price, BillingPeriod.parse(self.period))


class Match(BaseModel):
    status: Literal["matched", "ambiguous", "none", "confirmed"]
    plan_id: str | None = None
    candidates: list[str] = []
    reason: str = ""


NOT_LISTED = "none"


def plan_label(provider: str, name: str | None) -> str:
    """ "Halyra Fibre Home 250", but not "Plumvue Plumvue Standard"."""
    if not name or name.casefold().startswith(provider.casefold()):
        return name or provider
    return f"{provider} {name}"


def slug(*parts: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", " ".join(parts).lower()).strip("-")


class Registry:
    def __init__(self, store: Store) -> None:
        self.store = store

    def all(self) -> list[Plan]:
        return [
            Plan.from_row(r) for r in self.store.rows("SELECT * FROM plans ORDER BY provider, name")
        ]

    def get(self, plan_id: str) -> Plan | None:
        row = self.store.row("SELECT * FROM plans WHERE id = %s", plan_id)
        return Plan.from_row(row) if row else None

    def domains(self) -> frozenset[str]:
        return frozenset(p.domain for p in self.all() if p.domain)

    def save(self, plan: Plan) -> None:
        price = plan.price
        self.store.run(
            """INSERT INTO plans (id, provider, domain, name, hint, price_minor, currency, period, renewal_date,
                                  status, origin, confirmed, needs_review)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (id) DO UPDATE SET provider = excluded.provider, domain = excluded.domain,
                 name = excluded.name, hint = excluded.hint, price_minor = excluded.price_minor,
                 currency = excluded.currency, period = excluded.period, renewal_date = excluded.renewal_date,
                 status = excluded.status, confirmed = excluded.confirmed, needs_review = excluded.needs_review""",
            plan.id, plan.provider, plan.domain, plan.name, plan.hint, price.minor if price else None,
            price.currency if price else None, plan.period, plan.renewal_date, plan.status, plan.origin,
            plan.confirmed, plan.needs_review,
        )  # fmt: skip

    def delete(self, plan_id: str) -> bool:
        return bool(self.store.run("DELETE FROM plans WHERE id = %s", plan_id))

    def record(
        self,
        plan_id: str,
        day: date,
        kind: str,
        message_id: str | None,
        price: Money | None,
        period: str | None,
    ) -> None:
        self.store.run(
            """INSERT INTO plan_events (plan_id, message_id, day, kind, price_minor, currency, period)
               VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
            plan_id, message_id, day, kind, price.minor if price else None,
            price.currency if price else None, period,
        )  # fmt: skip

    def events(self, plan_id: str | None = None) -> list[dict[str, Any]]:
        return self.store.rows(
            """SELECT e.*, p.provider, p.name AS plan_name FROM plan_events e JOIN plans p ON p.id = e.plan_id
               WHERE %s::text IS NULL OR e.plan_id = %s ORDER BY e.day, e.id""",
            plan_id, plan_id,
        )  # fmt: skip

    # --- learning from mail ------------------------------------------------------------------------

    def learn(self, message: Message, ex: Extraction, match: Match) -> str | None:
        """Update the registry from a sign-up, receipt or cancellation. Returns the plan's id.

        A price *notice* never changes the stored price. Only a sign-up or an actual charge does, so
        the yearly total always reflects what is being paid now.
        """
        plan = self.get(match.plan_id) if match.plan_id else None
        if ex.label is Label.CANCELLATION_CONFIRMATION:
            if plan is None:
                return None
            self.save(plan.model_copy(update={"status": "cancelled", "renewal_date": None}))
            self.record(
                plan.id,
                ex.day("effective_date") or ex.notice_date,
                "cancelled",
                message.id,
                None,
                None,
            )
            return plan.id
        if ex.label not in {Label.SIGNUP_CONFIRMATION, Label.BILLING_RECEIPT}:
            return plan.id if plan else None

        price, period = ex.money("new_price"), ex.get("billing_period")
        if plan is None:
            name = ex.get("plan_name")
            if name is None:
                return None  # not enough to go on; the user can add the plan by hand
            plan = Plan(
                id=slug(message.origin_name, name),
                provider=message.origin_name,
                domain=message.origin_domain,
                name=name,
            )
        trial_end = ex.day("trial_end_date")
        on_trial = ex.label is Label.SIGNUP_CONFIRMATION and trial_end is not None
        known = plan.price
        changed = price is not None and (price != known or plan.status != "active")
        updated = plan.model_copy(
            update={
                "hint": plan.hint or ex.get("account_hint"),
                "price": price or plan.price,
                "period": period or plan.period,
                "renewal_date": ex.day("renewal_date") or trial_end or plan.renewal_date,
                "status": "trial" if on_trial else "active",
            }
        )
        self.save(updated)
        if ex.label is Label.SIGNUP_CONFIRMATION:
            kind = "trial started" if on_trial else "signed up"
            self.record(plan.id, ex.notice_date, kind, message.id, price, updated.period)
        elif changed or not self.events(plan.id):
            self.record(plan.id, ex.notice_date, "charged", message.id, price, updated.period)
        return plan.id


def match_plan(message: Message, ex: Extraction, plans: list[Plan]) -> Match:
    """Link an email to a plan by sender, plan name and account hint.

    One clear answer is a match. Two possible answers are a question for the user, never a guess.
    """
    ours = [p for p in plans if p.domain == message.origin_domain]
    if not ours:
        return Match(status="none", reason="no plan from this sender yet")
    name, hint = ex.get("plan_name"), ex.get("account_hint")

    if name:
        exact = [p for p in ours if p.name.casefold() == name.casefold()]
        if len(exact) == 1:
            return Match(
                status="matched", plan_id=exact[0].id, reason=f"sender and plan name “{name}”"
            )
        close = [p for p in ours if fuzz.token_set_ratio(p.name.casefold(), name.casefold()) >= 90]
        if len(close) == 1 and (hint is None or close[0].hint in {None, hint}):
            return Match(
                status="matched",
                plan_id=close[0].id,
                reason=f"sender and similar plan name “{name}”",
            )
        if not close and ex.label in {Label.SIGNUP_CONFIRMATION, Label.BILLING_RECEIPT}:
            return Match(status="none", reason=f"“{name}” is a new plan")
    if hint:
        by_hint = [p for p in ours if p.hint == hint]
        if len(by_hint) == 1:
            return Match(
                status="matched", plan_id=by_hint[0].id, reason=f"sender and account ending {hint}"
            )
    live = [p for p in ours if p.status != "cancelled"] or ours
    if len(live) == 1 and name is None and hint is None:
        return Match(status="matched", plan_id=live[0].id, reason="your only plan with this sender")
    reason = "the email does not say which of your plans it means"
    if name:
        reason = f"“{name}” is not in My plans"
    elif hint:
        reason = f"no plan has an account ending {hint}"
    return Match(status="ambiguous", candidates=[p.id for p in live], reason=reason)


def totals(plans: list[Plan]) -> list[dict[str, Any]]:
    """Yearly cost per currency. Currencies are never mixed, because that would need a rate."""
    out: dict[str, Money] = {}
    for p in plans:
        yearly = p.yearly()
        if p.status != "active" or yearly is None:  # a trial costs nothing until it is charged
            continue
        out[yearly.money.currency] = (
            out.get(yearly.money.currency, Money(0, yearly.money.currency)) + yearly.money
        )
    return [{"currency": c, "minor": m.minor, "text": str(m)} for c, m in sorted(out.items())]
