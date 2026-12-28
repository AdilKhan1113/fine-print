"""The demo in the README, end to end: import, process, decide, ask."""

from __future__ import annotations

import json

import pytest

from fineprint.agent.digest import build_digest
from fineprint.agent.state import Decision
from fineprint.agent.view import inbox
from fineprint.plans.registry import Registry, totals
from tests.conftest import DEMO
from tests.demo import DemoRun

pytestmark = pytest.mark.db


def test_three_changes_need_attention_and_the_yearly_total_is_right(demo: DemoRun) -> None:
    waiting = [c for c in inbox(demo.store, demo.today) if c.needs_attention]
    assert [(c.provider, c.headline, c.days_left) for c in waiting] == [
        ("Halyra", "+30 AED/month from 1 March 2027", 9),
        ("Plumvue", "+6 AED/month from 10 March 2027", 18),
        ("Sandquill Insurance", "Renews 3 April 2027: +65 AED/year", 29),
    ]
    assert totals(Registry(demo.store).all()) == [
        {"currency": "AED", "minor": 684000, "text": "6,840 AED"}
    ]


def test_the_top_card_shows_two_real_terms_changes_and_hides_the_rewording(demo: DemoRun) -> None:
    top = inbox(demo.store, demo.today)[0]
    row = demo.store.change(top.id)
    assert row and top.clause_changes == 2
    changes = row["terms"]["diff"]["changes"]
    real = {c["category"] for c in changes if c["substantive"]}
    assert (
        real == {"price_fees", "notice_periods"} and sum(not c["substantive"] for c in changes) == 1
    )


def test_every_plan_was_found_with_the_right_details(demo: DemoRun) -> None:
    gold = {
        (p["domain"], p["name"]): p
        for p in json.loads((DEMO / "gold_plans.json").read_text())["plans"]
    }
    found = Registry(demo.store).all()
    assert len(found) == 13
    for p in found:
        want = gold[(p.domain, p.name)]
        assert p.period == want["period"] and p.hint == want["hint"], p.id
    assert sum(p.status == "cancelled" for p in found) == 2


def test_price_history_is_kept(demo: DemoRun) -> None:
    events = [
        (str(e["day"]), e["kind"], e["price_minor"])
        for e in Registry(demo.store).events("halyra-fibre-home-250")
    ]
    assert events == [("2025-08-20", "signed up", 18900), ("2026-03-01", "charged", 19900)]


def test_unseen_terms_say_so(demo: DemoRun) -> None:
    [row] = [r for r in demo.store.changes() if r["message_id"].startswith("<sandquill-terms@")]
    assert row["terms"]["status"] == "first_version"
    assert row["terms"]["message"].startswith(
        "This is the first version we've seen, so we can't tell you what changed."
    )


def test_the_weekly_digest(demo: DemoRun) -> None:
    text = build_digest(
        inbox(demo.store, demo.today), totals(Registry(demo.store).all()), demo.today
    ).as_text()
    assert "Your subscriptions cost 6,840 AED a year." in text
    assert (
        "- Halyra Fibre Home 250: +30 AED/month from 1 March 2027. Act by 28 February 2027 (9 days left)."
        in text
    )
    assert "not legal or financial advice" in text


def test_approving_through_postgres_checkpoints(demo_copy: DemoRun) -> None:
    top = inbox(demo_copy.store, demo_copy.today)[0]
    demo_copy.app.assistant.answer(
        top.id, Decision(action_id=f"{top.id}-reminder", decision="approve")
    )
    assert (
        b"SUMMARY:Decide about Halyra Fibre Home 250"
        in (demo_copy.out / f"{top.id}-reminder.ics").read_bytes()
    )
