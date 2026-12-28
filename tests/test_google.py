"""The Gmail and Calendar connector against a fake Google. No network, no real account."""

from __future__ import annotations

import base64
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import httplib2
import keyring
import keyring.errors
import pytest

from fineprint.actions.models import Reminder
from fineprint.db.store import Store
from fineprint.google.connect import CALENDAR, SCOPES, Google, GoogleError
from fineprint.google.vault import Vault, VaultError

pytestmark = pytest.mark.db
RAW = b"From: Halyra <billing@halyra.example>\r\nSubject: Hi\r\nMessage-ID: <g1@x>\r\nDate: Mon, 1 Feb 2027 10:00:00 +0400\r\n\r\nHello.\r\n"


class FakeGoogle:
    """Records every request, and answers like the Gmail and Calendar APIs."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, Any]] = []

    def request(
        self, uri: str, method: str = "GET", body: Any = None, headers: Any = None, **_: Any
    ) -> Any:
        path = urlsplit(uri).path
        self.calls.append(
            (method, path, json.loads(body) if body else parse_qs(urlsplit(uri).query))
        )
        answers: dict[tuple[str, str], Any] = {
            ("GET", "/gmail/v1/users/me/messages"): {"messages": [{"id": "1"}, {"id": "2"}]},
            ("GET", "/gmail/v1/users/me/messages/1"): {
                "raw": base64.urlsafe_b64encode(RAW).decode()
            },
            ("GET", "/gmail/v1/users/me/messages/2"): None,
            ("POST", "/gmail/v1/users/me/drafts"): {"id": "draft-1"},
            ("POST", "/calendar/v3/calendars"): {"id": "cal-1"},
            ("POST", "/calendar/v3/calendars/cal-1/events"): {"id": "event-1"},
        }
        got = answers[(method, path)]
        status = 200 if got is not None else 404
        return httplib2.Response(
            {"status": status, "content-type": "application/json"}
        ), json.dumps(got or {}).encode()

    def close(self) -> None: ...


@pytest.fixture
def ring(monkeypatch: pytest.MonkeyPatch) -> dict[tuple[str, str], str]:
    kept: dict[tuple[str, str], str] = {}

    def forget(service: str, user: str) -> None:
        if kept.pop((service, user), None) is None:
            raise keyring.errors.PasswordDeleteError

    monkeypatch.setattr(keyring, "get_password", lambda s, u: kept.get((s, u)))
    monkeypatch.setattr(keyring, "set_password", lambda s, u, p: kept.__setitem__((s, u), p))
    monkeypatch.setattr(keyring, "delete_password", forget)
    return kept


def connected(store: Store, *features: Any) -> tuple[Google, FakeGoogle, Vault]:
    vault, fake = Vault(store), FakeGoogle()
    scopes = [SCOPES[f] for f in features]
    vault.seal("google", {"token": "secret-token", "refresh_token": "r", "scopes": scopes}, scopes)
    return Google(vault, None, http=fake), fake, vault


def test_scopes_are_the_narrowest_and_cannot_send() -> None:
    assert set(SCOPES.values()) == {
        "https://www.googleapis.com/auth/gmail.messages.readonly",
        "https://www.googleapis.com/auth/gmail.drafts.create",
        "https://www.googleapis.com/auth/calendar.app.created",
    }


def test_tokens_are_sealed_with_a_key_kept_elsewhere(store: Store, ring: dict[Any, str]) -> None:
    _, _, vault = connected(store, "read")
    row = store.row("SELECT sealed FROM tokens WHERE name = 'google'")
    assert row and b"secret-token" not in bytes(row["sealed"])
    assert len(ring) == 1 and vault.open("google")["token"] == "secret-token"  # type: ignore[index]
    ring.clear()
    assert vault.open("google") is None


def test_no_keyring_is_explained_not_worked_around(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: Any) -> None:
        raise keyring.errors.NoKeyringError

    monkeypatch.setattr(keyring, "get_password", broken)
    with pytest.raises(VaultError, match="no unlocked keyring"):
        Vault(store).seal("google", {"token": "x"}, [])
    assert store.rows("SELECT 1 FROM tokens") == []


def test_a_key_file_is_opt_in_and_private(store: Store, tmp_path: Path) -> None:
    path = tmp_path / "keys" / "token.key"
    vault = Vault(store, path)
    vault.seal("google", {"token": "x"}, [])
    assert path.stat().st_mode & 0o077 == 0 and vault.open("google") == {"token": "x"}
    vault.forget()
    assert not path.exists() and store.rows("SELECT 1 FROM tokens") == []


def test_reading_uses_list_and_get_only_and_survives_a_bad_message(store: Store, ring: Any) -> None:
    google, fake, _ = connected(store, "read")
    [message] = list(google.messages(days=30))
    assert message.source == "gmail" and message.origin_domain == "halyra.example"
    assert {(m, p.rsplit("/", 1)[0]) for m, p, _ in fake.calls} == {
        ("GET", "/gmail/v1/users/me"),
        ("GET", "/gmail/v1/users/me/messages"),
    }
    assert "newer_than:30d" in fake.calls[0][2]["q"][0]


def test_each_permission_is_separate(store: Store, ring: Any) -> None:
    google, fake, _ = connected(store, "read")
    assert google.save_draft(b"x") is None
    assert (
        google.add_event(Reminder(title="x", day=date(2027, 2, 25)), ZoneInfo("Asia/Dubai")) is None
    )
    assert fake.calls == []
    only_drafts, _, _ = connected(store, "drafts")
    with pytest.raises(GoogleError, match="permission is off"):
        list(only_drafts.messages())


def test_a_draft_is_created_and_nothing_else(store: Store, ring: Any) -> None:
    google, fake, _ = connected(store, "drafts")
    assert google.save_draft(b"Subject: Hi\n\nBody") == "draft-1"
    [(method, path, body)] = fake.calls
    assert (method, path) == ("POST", "/gmail/v1/users/me/drafts")
    assert base64.urlsafe_b64decode(body["message"]["raw"]) == b"Subject: Hi\n\nBody"


def test_reminders_go_to_a_calendar_of_our_own(store: Store, ring: Any) -> None:
    google, fake, _ = connected(store, "calendar")
    reminder = Reminder(title="Decide", day=date(2027, 2, 25))
    assert google.add_event(reminder, ZoneInfo("Asia/Dubai")) == "event-1"
    assert google.add_event(reminder, ZoneInfo("Asia/Dubai")) == "event-1"
    made = [c for c in fake.calls if c[1] == "/calendar/v3/calendars"]
    assert len(made) == 1 and made[0][2] == {"summary": CALENDAR}
    assert fake.calls[1][2]["start"] == {"dateTime": "2027-02-25T09:00:00+04:00"}


def test_connecting_asks_for_one_more_permission_at_a_time(
    store: Store, ring: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[list[str]] = []
    client = tmp_path / "client.json"
    google = Google(Vault(store), client)
    with pytest.raises(GoogleError, match="client file"):
        google.connect("read")
    client.write_text("{}")

    def flow(_: str, scopes: list[str]) -> Any:
        asked.append(scopes)
        got = SimpleNamespace(token="t", refresh_token="r", token_uri="u", client_id="c", client_secret="s",
                              granted_scopes=[s for s in scopes if "calendar" not in s], scopes=scopes, expiry=None)  # fmt: skip
        return SimpleNamespace(run_local_server=lambda **k: got)

    monkeypatch.setattr("fineprint.google.connect.InstalledAppFlow.from_client_secrets_file", flow)
    google.connect("read")
    google.connect("drafts")
    assert asked == [[SCOPES["read"]], [SCOPES["read"], SCOPES["drafts"]]]
    assert google.granted() == ["read", "drafts"]
    with pytest.raises(GoogleError, match="did not give"):
        google.connect("calendar")


def test_disconnect_forgets_tokens_and_key(store: Store, ring: dict[Any, str]) -> None:
    google, _, vault = connected(store, "read", "drafts")
    google.disconnect()
    assert ring == {} and vault.open("google") is None and google.granted() == []
    assert store.rows("SELECT 1 FROM tokens") == []
