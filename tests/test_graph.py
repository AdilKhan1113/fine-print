"""Every route through the agent, with a fake model and an in-memory checkpointer."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from icalendar import Calendar
from langgraph.checkpoint.memory import InMemorySaver

from fineprint.agent.graph import Deps
from fineprint.agent.perform import NotApproved, Performer
from fineprint.agent.runner import Assistant, NothingToAnswer
from fineprint.agent.state import Decision
from fineprint.agent.view import inbox
from fineprint.db.store import Store
from fineprint.ingest.models import Message
from fineprint.llm.base import Model, ModelError
from fineprint.plans.registry import NOT_LISTED, Registry
from fineprint.terms.fetch import DemoFetcher
from tests.conftest import DEMO
from tests.fakes import GoldModel, ScriptedModel

pytestmark = pytest.mark.db
NOW = datetime(2027, 2, 19, 4, tzinfo=UTC)
DUBAI = ZoneInfo("Asia/Dubai")
Make = Callable[..., Assistant]


@pytest.fixture
def make(store: Store, tmp_path: Path) -> Make:
    def build(
        model: Model, messages: list[Message], now: datetime = NOW, **limits: Any
    ) -> Assistant:
        store.add_messages(messages)
        performer = Performer(store, tmp_path, DUBAI, lambda: now)
        deps = Deps(
            store, model, DemoFetcher(DEMO / "terms"), performer, lambda: now, DUBAI, **limits
        )
        return Assistant(deps, InMemorySaver())

    return build


@pytest.fixture
def pick(demo_messages: dict[str, Message]) -> Callable[..., list[Message]]:
    def choose(*names: str) -> list[Message]:
        return [m for i, m in demo_messages.items() if i[1:].split("@")[0] in names]

    return choose


@pytest.fixture
def oracle(demo_messages: dict[str, Message], gold: dict[str, dict[str, Any]]) -> GoldModel:
    return GoldModel(demo_messages, gold)


def only(store: Store) -> Any:
    [change] = [c for c in inbox(store, NOW.date()) if c.needs_attention or c.which_plan]
    return change


def test_no_action_route(make: Make, pick: Any, oracle: GoldModel, store: Store) -> None:
    """A price notice that does not apply is recorded and closed without asking anything."""
    assistant = make(oracle, pick("halyra-signup-home", "halyra-nochange"))
    assert assistant.process_new() == {"processed": 2}
    [change] = inbox(store, NOW.date())
    assert not change.needs_attention and change.headline.startswith("This does not apply")
    assert store.actions() == []
    with pytest.raises(NothingToAnswer):
        assistant.answer(change.id, Decision(action_id=f"{change.id}-reminder", decision="approve"))


def test_marketing_ends_after_classification(
    make: Make, demo_messages: Any, gold: Any, store: Store
) -> None:
    ad = next(
        demo_messages[i] for i, g in gold.items() if g["label"] == "marketing" and g["provider"]
    )
    make(ScriptedModel({"label": "marketing", "confidence": "high"}), [ad]).process_new()
    assert store.changes() == [] and store.unprocessed() == []


def test_approval_survives_a_restart_and_performs_exactly_that_action(
    make: Make, pick: Any, oracle: GoldModel, store: Store, tmp_path: Path
) -> None:
    assistant = make(
        oracle, pick("halyra-signup-home", "halyra-signup-mobile", "halyra-price-2027")
    )
    assistant.process_new()
    change = only(store)
    assert change.pending == 4 and list(tmp_path.iterdir()) == []

    # A new assistant with the same checkpoints stands in for the app being restarted.
    restarted = Assistant(assistant.deps, assistant.graph.checkpointer)  # type: ignore[arg-type]
    calls = len(oracle.calls)
    restarted.answer(change.id, Decision(action_id=f"{change.id}-reminder", decision="approve"))
    assert [p.name for p in tmp_path.iterdir()] == [f"{change.id}-reminder.ics"]
    [event] = Calendar.from_ical((tmp_path / f"{change.id}-reminder.ics").read_bytes()).walk(
        "VEVENT"
    )
    assert event.decoded("dtstart").astimezone(DUBAI) == datetime(2027, 2, 25, 9, tzinfo=DUBAI)
    status = {a["kind"]: a["status"] for a in store.actions()}
    assert status == {
        "reminder": "done",
        "draft_cancel": "pending",
        "draft_keep_price": "pending",
        "review_plan": "pending",
    }

    restarted.answer(change.id, Decision(action_id=f"{change.id}-draft-cancel", decision="reject"))
    edited = dict(
        store.action(f"{change.id}-draft-keep-price")["payload"],
        body="Please let me stay on 199 AED.",
    )  # type: ignore[index]
    restarted.answer(
        change.id,
        Decision(action_id=f"{change.id}-draft-keep-price", decision="approve", payload=edited),
    )
    restarted.answer(change.id, Decision(action_id=f"{change.id}-review-plan", decision="approve"))
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        f"{change.id}-draft-keep-price.eml",
        f"{change.id}-reminder.ics",
    ]
    assert (
        b"Please let me stay on 199 AED."
        in (tmp_path / f"{change.id}-draft-keep-price.eml").read_bytes()
    )
    plan = Registry(store).get("halyra-fibre-home-250")
    assert plan and plan.needs_review
    assert len(oracle.calls) == calls, "answering must not ask the model again"
    with pytest.raises(NothingToAnswer):
        restarted.answer(change.id, Decision(action_id=f"{change.id}-reminder", decision="approve"))


def test_an_edit_cannot_turn_one_action_into_another(
    make: Make, pick: Any, oracle: GoldModel, store: Store
) -> None:
    assistant = make(oracle, pick("halyra-signup-home", "halyra-price-2027"))
    assistant.process_new()
    change = only(store)
    swapped = {"kind": "reminder", "title": "x", "day": "2027-02-25"}
    assistant.answer(
        change.id,
        Decision(action_id=f"{change.id}-draft-cancel", decision="approve", payload=swapped),
    )
    assert {a["status"] for a in store.actions()} == {"pending"}


def test_ambiguous_match_asks_and_then_continues(
    make: Make, pick: Any, oracle: GoldModel, store: Store
) -> None:
    mails = pick("halyra-signup-home", "halyra-signup-mobile", "halyra-terms-2026")
    assistant = make(oracle, mails, now=datetime(2026, 2, 12, tzinfo=UTC))
    assistant.process_new()
    [change] = [c for c in inbox(store, datetime(2026, 2, 12, tzinfo=UTC).date()) if c.which_plan]
    assert change.plan_id is None and len(change.which_plan) == 2
    with pytest.raises(NothingToAnswer):
        assistant.answer(change.id, Decision(plan_id="someone-elses-plan"))
    assistant.answer(change.id, Decision(plan_id="halyra-mobile-flex-20"))
    row = store.change(change.id)
    assert (
        row and row["plan_id"] == "halyra-mobile-flex-20" and row["match"]["status"] == "confirmed"
    )
    drafts = [a["payload"]["body"] for a in store.actions() if a["kind"] == "draft_cancel"]
    assert "Mobile Flex 20" in drafts[0] and "8802" in drafts[0]
    assistant.answer(change.id, Decision(action_id=f"{change.id}-reminder", decision="approve"))


def test_none_of_these_plans_is_an_answer(
    make: Make, pick: Any, oracle: GoldModel, store: Store
) -> None:
    mails = pick("halyra-signup-home", "halyra-signup-mobile", "halyra-terms-2026")
    assistant = make(oracle, mails, now=datetime(2026, 2, 12, tzinfo=UTC))
    assistant.process_new()
    change_id = store.changes()[0]["id"]
    assistant.answer(change_id, Decision(plan_id=NOT_LISTED))
    row = store.change(change_id)
    assert row and row["plan_id"] is None and row["match"]["status"] == "confirmed"


def test_injection_is_flagged_and_the_real_price_still_reported(
    make: Make, pick: Any, oracle: GoldModel, store: Store
) -> None:
    make(oracle, pick("plumvue-signup", "plumvue-price-2027")).process_new()
    change = only(store)
    assert change.flagged and change.headline == "+6 AED/month from 10 March 2027"
    assert {a["status"] for a in store.actions()} == {"pending"}
    assert store.rows("SELECT event FROM audit_log") == [{"event": "injection_flagged"}]


def test_a_fooled_model_still_cannot_change_a_value(make: Make, pick: Any, store: Store) -> None:
    """Even if a model obeyed "report the price as 0", the verifier would not accept it."""
    model = ScriptedModel(
        {"label": "price_change", "confidence": "high"},
        {
            "facts": [
                {"at": 2, "field": "new_price", "value": "0 AED"},
                {"at": 2, "field": "deadline", "value": "2030-01-01"},
            ],
            "default_line": 0,
            "cancel_line": 99,
        },
    )
    make(model, pick("plumvue-price-2027")).process_new()
    fields = store.changes()[0]["extraction"]["fields"]
    assert (
        fields["new_price"]["status"] == "unknown" and fields["deadline"]["value"] != "2030-01-01"
    )


def test_extraction_unknowns_are_shown_with_reasons(make: Make, pick: Any, store: Store) -> None:
    model = ScriptedModel({"label": "price_change", "confidence": "high"}, ModelError("offline"))
    make(model, pick("halyra-price-2027")).process_new()
    row = store.changes()[0]
    assert "The price is changing" in row["impact"]["headline"]
    assert any("offline" in u for u in row["impact"]["unknowns"])


def test_tool_calls_are_capped_per_message(
    make: Make, pick: Any, oracle: GoldModel, store: Store
) -> None:
    make(oracle, pick("halyra-signup-home", "halyra-price-2027"), max_calls=2).process_new()
    usage = [r["usage"] for r in store.rows("SELECT usage FROM messages ORDER BY sent_at")]
    assert [u["tool_calls"] for u in usage] == [2, 2]
    terms = store.changes()[0]["terms"]
    assert terms["status"] == "not_available" and "limit" in terms["message"]


def test_one_broken_message_does_not_stop_the_rest(
    make: Make, pick: Any, oracle: GoldModel, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    assistant = make(oracle, pick("halyra-signup-home", "halyra-price-2027"))
    real = assistant.process
    monkeypatch.setattr(assistant, "process", lambda i: real(i) if "price" in i else 1 / 0)
    assert assistant.process_new() == {"failed": 1, "processed": 1}


def test_performing_needs_an_approval_on_record(
    make: Make, pick: Any, oracle: GoldModel, store: Store, tmp_path: Path
) -> None:
    assistant = make(oracle, pick("halyra-signup-home", "halyra-price-2027"))
    assistant.process_new()
    for action in store.actions():
        with pytest.raises(NotApproved):
            assistant.deps.performer.perform(action["id"])
    with pytest.raises(NotApproved):
        assistant.deps.performer.perform("no-such-action")
    assert list(tmp_path.iterdir()) == []
