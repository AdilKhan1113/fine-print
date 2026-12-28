"""Suggest actions for one change. Everything here is only a suggestion until the user approves it."""

from __future__ import annotations

from datetime import date, timedelta

from fineprint.actions.drafts import Voice, cancel, keep_price
from fineprint.actions.models import Proposal, Reminder, ReviewPlan
from fineprint.agent.assess import Impact
from fineprint.classify.models import Label
from fineprint.extract.models import Extraction
from fineprint.ingest.models import Message
from fineprint.money.dates import show
from fineprint.plans.registry import Plan, plan_label


def remind_on(deadline: date, today: date, days_before: int) -> date | None:
    """``days_before`` the deadline, or tomorrow if that has gone. None if there is no time left."""
    if deadline < today:
        return None
    day = deadline - timedelta(days=days_before)
    return day if day > today else min(today + timedelta(days=1), deadline)


def propose(
    message: Message,
    ex: Extraction,
    impact: Impact,
    plan: Plan | None,
    today: date,
    days_before: int,
    voice: Voice,
) -> list[Proposal]:
    last = impact.act_by or impact.key_date
    if not impact.affects_user or last is None or last < today:
        return []
    name = plan.name if plan else ex.get("plan_name")
    hint = plan.hint if plan else None
    what = plan_label(message.origin_name, name)
    out: list[Proposal] = []

    if day := remind_on(last, today, days_before):
        by = (
            f"Last day to act: {show(last)}."
            if impact.act_by
            else f"Date in the email: {show(last)}."
        )
        notes = [impact.headline, by]
        if (how := ex.fields.get("how_to_cancel")) and how.status == "verified" and how.quote:
            notes.append(f"From the email: “{how.quote}”")
        notes.append(f"From: {message.origin_name}, “{message.subject}”")
        out.append(
            Proposal(
                payload=Reminder(
                    title=f"Decide about {what}"[:200], day=day, notes="\n".join(notes)[:2000]
                ),
                why=f"{(last - day).days} days before {'the last day to act' if impact.act_by else show(last)}",
            )
        )
    costs_more = impact.per_period is not None and impact.per_period.minor > 0
    if costs_more and ex.label in {Label.PRICE_CHANGE, Label.RENEWAL_NOTICE}:
        out.append(
            Proposal(
                payload=keep_price(message, ex, name, hint, voice),
                why="Asking costs nothing and you can still cancel",
            )
        )
    out.append(
        Proposal(payload=cancel(message, ex, name, hint, voice), why="In case you decide to leave")
    )
    if plan:
        out.append(
            Proposal(
                payload=ReviewPlan(plan_id=plan.id, note=impact.headline[:500]),
                why="Marks it in My plans so you can come back to it",
            )
        )
    return out
