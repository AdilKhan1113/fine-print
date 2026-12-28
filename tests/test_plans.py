from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from fineprint.classify.models import Label
from fineprint.db.store import Store
from fineprint.extract.models import Extraction, Value
from fineprint.ingest.models import Message
from fineprint.money.amounts import Money
from fineprint.plans.history import yearly_cost_by_month
from fineprint.plans.registry import Match, Plan, Registry, match_plan, plan_label, totals

AED = "AED"


def mail(id: str = "<1@x>", domain: str = "halyra.example") -> Message:
    return Message(
        id=id,
        thread_id=id,
        sender_name="Halyra",
        sender_email=f"a@{domain}",
        sent_at=datetime(2026, 1, 5, tzinfo=UTC),
        subject="s",
        body="b",
    )


def found(label: Label, day: date = date(2026, 1, 5), **values: str) -> Extraction:
    fields = {
        k: Value(status="verified", value=v, display=v, confidence="high")
        for k, v in values.items()
    }
    return Extraction(label=label, notice_date=day, fields=fields)  # type: ignore[arg-type]


def plan(name: str, hint: str | None = None, **more: object) -> Plan:
    return Plan(
        id=name.lower().replace(" ", "-"),
        provider="Halyra",
        domain="halyra.example",
        name=name,
        hint=hint,
        **more,
    )  # type: ignore[arg-type]


HOME, MOBILE = plan("Fibre Home 250", "4417"), plan("Mobile Flex 20", "8802")


@pytest.mark.parametrize(
    ("values", "status", "plan_id"),
    [
        ({"plan_name": "Fibre Home 250"}, "matched", HOME.id),
        ({"plan_name": "fibre home 250"}, "matched", HOME.id),
        ({"plan_name": "Halyra Fibre Home 250"}, "matched", HOME.id),
        ({"account_hint": "8802"}, "matched", MOBILE.id),
        ({"account_hint": "0000"}, "ambiguous", None),
        ({"plan_name": "Satellite TV"}, "ambiguous", None),
        ({"plan_name": "Halyra Fibre Home 250", "account_hint": "8802"}, "matched", MOBILE.id),
        ({}, "ambiguous", None),
    ],
)
def test_matching_never_guesses(values: dict[str, str], status: str, plan_id: str | None) -> None:
    got = match_plan(mail(), found(Label.PRICE_CHANGE, **values), [HOME, MOBILE])
    assert (got.status, got.plan_id) == (status, plan_id) and got.reason
    if status == "ambiguous":
        assert set(got.candidates) == {HOME.id, MOBILE.id}


def test_one_plan_is_enough_only_when_nothing_contradicts_it() -> None:
    assert match_plan(mail(), found(Label.TERMS_UPDATE), [HOME]).status == "matched"
    assert (
        match_plan(mail(), found(Label.TERMS_UPDATE, plan_name="Mobile Flex 20"), [HOME]).status
        == "ambiguous"
    )
    assert (
        match_plan(mail(), found(Label.BILLING_RECEIPT, plan_name="Mobile Flex 20"), [HOME]).status
        == "none"
    )
    assert (
        match_plan(mail(domain="other.example"), found(Label.PRICE_CHANGE), [HOME]).status == "none"
    )
    left = HOME.model_copy(update={"status": "cancelled"})
    assert match_plan(mail(), found(Label.TERMS_UPDATE), [left, MOBILE]).plan_id == MOBILE.id


def test_totals_keep_currencies_apart_and_skip_trials() -> None:
    plans = [
        plan("a", price=Money(1000, AED), period="monthly"),
        plan("b", price=Money(5000, AED), period="yearly"),
        plan("c", price=Money(1200, "USD"), period="monthly"),
        plan("d", price=Money(9900, AED), period="monthly", status="trial"),
        plan("e", price=Money(9900, AED), period="monthly", status="cancelled"),
        plan("f"),
    ]
    assert [t["text"] for t in totals(plans)] == ["170 AED", "144 USD"]


def test_labels_do_not_repeat_the_company() -> None:
    assert plan_label("Plumvue", "Plumvue Standard") == "Plumvue Standard"
    assert plan_label("Halyra", "Home") == "Halyra Home" and plan_label("Halyra", None) == "Halyra"


@pytest.mark.db
def test_a_plan_from_trial_to_cancellation(store: Store) -> None:
    registry = Registry(store)
    store.add_messages([mail(f"<{i}@x>") for i in range(1, 6)])
    none = Match(status="none")
    trial = found(
        Label.SIGNUP_CONFIRMATION,
        plan_name="Home",
        new_price="10.00 AED",
        billing_period="monthly",
        trial_end_date="2026-02-05",
    )
    plan_id = registry.learn(mail("<1@x>"), trial, none)
    assert plan_id == "halyra-home"
    here = Match(status="matched", plan_id=plan_id)
    assert registry.get(plan_id).status == "trial" and totals(registry.all()) == []  # type: ignore[union-attr]

    notice = found(Label.PRICE_CHANGE, date(2026, 2, 1), new_price="99.00 AED")
    registry.learn(mail("<2@x>"), notice, here)
    assert registry.get(plan_id).price == Money(1000, AED)  # type: ignore[union-attr]

    for n, (day, price) in enumerate(
        [(date(2026, 2, 5), "10.00 AED"), (date(2026, 3, 5), "10.00 AED")], 3
    ):
        registry.learn(
            mail(f"<{n}@x>"),
            found(Label.BILLING_RECEIPT, day, new_price=price, billing_period="monthly"),
            here,
        )
    assert totals(registry.all())[0]["text"] == "120 AED"
    registry.learn(mail("<5@x>"), found(Label.CANCELLATION_CONFIRMATION, date(2026, 4, 1)), here)
    assert registry.get(plan_id).status == "cancelled" and totals(registry.all()) == []  # type: ignore[union-attr]
    assert [e["kind"] for e in registry.events(plan_id)] == [
        "trial started",
        "charged",
        "cancelled",
    ]

    history = yearly_cost_by_month(registry.events(), date(2026, 4, 20), AED)
    assert [(p.month.month, p.minor) for p in history] == [(1, 0), (2, 12000), (3, 12000), (4, 0)]
    assert yearly_cost_by_month([], date(2026, 4, 20), AED) == []


@pytest.mark.db
def test_too_little_to_go_on_creates_no_plan(store: Store) -> None:
    registry = Registry(store)
    assert (
        registry.learn(
            mail(), found(Label.BILLING_RECEIPT, new_price="10.00 AED"), Match(status="none")
        )
        is None
    )
    assert (
        registry.learn(mail(), found(Label.CANCELLATION_CONFIRMATION), Match(status="none")) is None
    )
    assert registry.all() == []
