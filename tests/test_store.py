from __future__ import annotations

import pytest
from typer.testing import CliRunner

from fineprint.classify.models import Classification, Label
from fineprint.cli import app
from fineprint.db.store import USER_TABLES, Store
from fineprint.ingest.models import Message
from fineprint.settings import get_settings
from tests.conftest import DEMO

pytestmark = pytest.mark.db


def test_every_demo_message_survives_storage(
    store: Store, demo_messages: dict[str, Message]
) -> None:
    messages = list(demo_messages.values())
    assert store.add_messages(messages) == 400
    assert store.add_messages(messages) == 0
    for m in messages[::25]:
        assert store.message(m.id) == m
    order = store.unprocessed()
    assert order == [m.id for m in sorted(messages, key=lambda m: (m.sent_at, m.id))]


def test_import_command(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINEPRINT_DATABASE_URL", store.url)
    monkeypatch.setattr("fineprint.db.store.Store", lambda url: store)
    monkeypatch.setattr(store, "close", lambda: None)
    get_settings.cache_clear()
    first = CliRunner().invoke(app, ["import", str(DEMO / "mailbox.mbox")])
    again = CliRunner().invoke(app, ["import", str(DEMO / "mailbox.mbox")])
    get_settings.cache_clear()
    assert (
        "402 messages" in first.output and "400 new, 0 already stored, 2 repeated" in first.output
    )
    assert "0 new, 400 already stored" in again.output


def test_an_action_runs_only_after_approval_and_only_once(
    store: Store, demo_messages: dict[str, Message]
) -> None:
    m = demo_messages["<halyra-price-2027@halyra.example>"]
    now = m.sent_at
    store.add_messages([m])
    store.save_classification(
        m.id, Classification(label=Label.PRICE_CHANGE, confidence="high", method="model"), []
    )
    change = store.save_change(
        {"message_id": m.id, "plan_id": None, "match": {}, "label": "price_change", "extraction": {},
         "impact": {}, "urgency": "high", "act_by": None, "terms": None, "status": "open"}
    )  # fmt: skip
    store.add_action("a1", change, "reminder", {"title": "x"})
    with pytest.raises(PermissionError):
        store.finish_action("a1", True, {}, now)
    assert store.decide_action("a1", True, {"title": "y"}, now)
    assert not store.decide_action("a1", False, {}, now)
    store.finish_action("a1", True, {"file": "x.ics"}, now)
    with pytest.raises(PermissionError):
        store.finish_action("a1", True, {}, now)
    action = store.action("a1")
    assert action and action["status"] == "done" and action["payload"] == {"title": "y"}
    assert [r["event"] for r in store.rows("SELECT event FROM audit_log ORDER BY id")] == [
        "action_approved",
        "action_done",
    ]


def test_delete_everything_leaves_no_rows(store: Store, demo_messages: dict[str, Message]) -> None:
    store.add_messages(list(demo_messages.values())[:20])
    store.set_preference("reminder_days", 5)
    store.run("INSERT INTO tokens VALUES ('gmail', 'x', '[]')")
    assert len(store.export()["messages"]) == 20
    assert "tokens" not in store.export()
    left = store.delete_everything()
    assert set(USER_TABLES) <= set(left) and not any(left.values())


def test_the_users_schema_cannot_be_dropped(store: Store) -> None:
    store.schema = "fineprint"
    with pytest.raises(PermissionError):
        store.drop_schema()
