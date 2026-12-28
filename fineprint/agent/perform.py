"""Carry out one approved action. This is the only module that makes anything the user asked for.

There is no function here, or anywhere in the project, that sends an email.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from pydantic import TypeAdapter

from fineprint.actions.calendar import to_ics
from fineprint.actions.drafts import to_eml
from fineprint.actions.models import Draft, Payload, Reminder, ReviewPlan
from fineprint.db.store import Store

log = logging.getLogger(__name__)

PAYLOAD: TypeAdapter[Reminder | Draft | ReviewPlan] = TypeAdapter(Payload)


class NotApproved(PermissionError):
    pass


class Connections(Protocol):
    """Optional Google extras. Both are used only for an action the user has just approved."""

    def save_draft(self, eml: bytes) -> str | None: ...

    def add_event(self, reminder: Reminder, zone: ZoneInfo) -> str | None: ...


class NoConnections:
    def save_draft(self, eml: bytes) -> str | None:
        return None

    def add_event(self, reminder: Reminder, zone: ZoneInfo) -> str | None:
        return None


class Performer:
    def __init__(
        self,
        store: Store,
        out: Path,
        zone: ZoneInfo,
        now: Callable[[], datetime],
        google: Connections | None = None,
    ) -> None:
        self._store = store
        self._out = out
        self._zone = zone
        self._now = now
        self._google = google or NoConnections()

    def perform(self, action_id: str) -> dict[str, Any]:
        """Refuses anything without an approval recorded in the database."""
        action = self._store.action(action_id)
        if action is None or action["status"] != "approved" or action["decided_at"] is None:
            raise NotApproved(f"action {action_id} has no approval on record")
        payload = PAYLOAD.validate_python(action["payload"])
        try:
            result = self._do(action_id, payload)
        except Exception as exc:
            self._store.finish_action(action_id, False, {"error": type(exc).__name__}, self._now())
            raise
        self._store.finish_action(action_id, True, result, self._now())
        return result

    @staticmethod
    def _try(name: str, call: Callable[[], str | None]) -> dict[str, Any]:
        """The file is always there, so a problem at Google is reported and does not lose the work."""
        try:
            return {name: call()}
        except Exception as exc:
            log.warning("Google did not accept a %s: %s", name, type(exc).__name__)
            return {name: None, "problem": "Google did not accept it. Use the file instead."}

    def _do(self, action_id: str, payload: Reminder | Draft | ReviewPlan) -> dict[str, Any]:
        self._out.mkdir(parents=True, exist_ok=True)
        if isinstance(payload, Reminder):
            path = self._out / f"{action_id}.ics"
            path.write_bytes(to_ics(payload, action_id, self._now(), self._zone))
            return {"file": path.name} | self._try(
                "calendar_event", lambda: self._google.add_event(payload, self._zone)
            )
        if isinstance(payload, Draft):
            path = self._out / f"{action_id}.eml"
            eml = to_eml(payload, action_id)
            path.write_bytes(eml)
            return {"file": path.name} | self._try(
                "gmail_draft", lambda: self._google.save_draft(eml)
            )
        self._store.run("UPDATE plans SET needs_review = true WHERE id = %s", payload.plan_id)
        return {"plan_id": payload.plan_id}
