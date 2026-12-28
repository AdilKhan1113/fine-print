"""Optional Gmail and Calendar access, with the narrowest scopes Google offers.

Reading, saving drafts and adding reminders are three separate permissions. The user turns each one
on by itself, and none of them can send mail.
"""

from __future__ import annotations

import base64
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

import httpx
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from fineprint.actions.calendar import LENGTH, starts_at
from fineprint.actions.models import Reminder
from fineprint.google.vault import Vault
from fineprint.ingest.models import Message
from fineprint.ingest.normalise import from_bytes

log = logging.getLogger(__name__)

Feature = Literal["read", "drafts", "calendar"]
SCOPES: dict[Feature, str] = {
    "read": "https://www.googleapis.com/auth/gmail.messages.readonly",
    "drafts": "https://www.googleapis.com/auth/gmail.drafts.create",
    "calendar": "https://www.googleapis.com/auth/calendar.app.created",
}
# Personal mail is not needed, so it is not even downloaded.
QUERY = "newer_than:{days}d -in:chats -in:spam -in:trash -category:social"
REVOKE = "https://oauth2.googleapis.com/revoke"
CALENDAR = "Fine Print reminders"


class GoogleError(Exception):
    """Shown to the user as it is."""


class Google:
    def __init__(self, vault: Vault, client_file: Path | None, http: Any = None) -> None:
        self._vault = vault
        self._client_file = client_file
        self._http = http  # tests pass a fake transport

    @property
    def configured(self) -> bool:
        return self._client_file is not None and self._client_file.exists()

    def granted(self) -> list[Feature]:
        token = self._vault.open("google")
        have = set(token.get("scopes", [])) if token else set()
        return [f for f, scope in SCOPES.items() if scope in have]

    def connect(self, feature: Feature) -> None:
        """Open Google's consent page in the browser for one more permission."""
        if not self.configured:
            raise GoogleError(
                "Add your Google client file first. The README shows how, step by step."
            )
        wanted = [SCOPES[f] for f in dict.fromkeys([*self.granted(), feature])]
        flow = InstalledAppFlow.from_client_secrets_file(str(self._client_file), wanted)
        got = flow.run_local_server(host="127.0.0.1", port=0, timeout_seconds=300, prompt="consent")
        self._save(got)
        if feature not in self.granted():
            raise GoogleError("Google did not give that permission, so nothing changed.")

    def _save(self, credentials: Any) -> None:
        scopes = list(credentials.granted_scopes or credentials.scopes or [])
        token = {
            "token": credentials.token,
            "refresh_token": credentials.refresh_token,
            "token_uri": credentials.token_uri,
            "client_id": credentials.client_id,
            "client_secret": credentials.client_secret,
            "scopes": scopes,
            "expiry": credentials.expiry.isoformat() if credentials.expiry else None,
        }
        self._vault.seal("google", token, scopes)

    def _service(self, feature: Feature, name: str, version: str) -> Any:
        if feature not in self.granted():
            raise GoogleError(f"The “{feature}” permission is off. Turn it on in Settings.")
        if self._http is not None:
            return build(name, version, http=self._http, static_discovery=True)
        credentials = Credentials.from_authorized_user_info(  # type: ignore[no-untyped-call]
            self._vault.open("google")
        )
        if not credentials.valid:
            credentials.refresh(Request())
            self._save(credentials)
        return build(name, version, credentials=credentials, static_discovery=True)

    # --- reading -----------------------------------------------------------------------------------

    def messages(self, days: int = 400, limit: int = 2000) -> Iterator[Message]:
        """Download matching mail, read only. Uses only ``messages.list`` and ``messages.get``."""
        api = self._service("read", "gmail", "v1").users().messages()
        request = api.list(userId="me", q=QUERY.format(days=days), maxResults=500)
        seen = 0
        while request is not None and seen < limit:
            page = request.execute()
            for item in page.get("messages", []):
                if seen >= limit:
                    return
                seen += 1
                try:
                    raw = api.get(userId="me", id=item["id"], format="raw").execute()["raw"]
                    yield from_bytes(base64.urlsafe_b64decode(raw), "gmail")
                except (HttpError, ValueError) as exc:
                    log.warning("skipped one Gmail message: %s", type(exc).__name__)
            request = api.list_next(request, page)

    # --- approved actions --------------------------------------------------------------------------

    def save_draft(self, eml: bytes) -> str | None:
        """Save to Gmail's Drafts folder. The scope allows creating drafts and nothing else."""
        if "drafts" not in self.granted():
            return None
        body = {"message": {"raw": base64.urlsafe_b64encode(eml).decode()}}
        api = self._service("drafts", "gmail", "v1")
        return str(api.users().drafts().create(userId="me", body=body).execute()["id"])

    def add_event(self, reminder: Reminder, zone: ZoneInfo) -> str | None:
        """Add to a separate "Fine Print reminders" calendar. The user's own calendars stay closed."""
        if "calendar" not in self.granted():
            return None
        api = self._service("calendar", "calendar", "v3")
        start = starts_at(reminder, zone)
        event = {
            "summary": reminder.title,
            "description": reminder.notes,
            "start": {"dateTime": start.isoformat()},
            "end": {"dateTime": (start + LENGTH).isoformat()},
            "reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": 0}]},
        }
        return str(api.events().insert(calendarId=self._calendar(api), body=event).execute()["id"])

    def _calendar(self, api: Any) -> str:
        known = self._vault.open("calendar")
        if known:
            return str(known["id"])
        made = api.calendars().insert(body={"summary": CALENDAR}).execute()
        self._vault.seal("calendar", {"id": made["id"]}, [])
        return str(made["id"])

    # --- leaving -----------------------------------------------------------------------------------

    def disconnect(self) -> bool:
        """Ask Google to cancel the token, then delete it here. Returns whether Google confirmed."""
        token = self._vault.open("google")
        confirmed = False
        if token and self._http is None:
            try:
                secret = token.get("refresh_token") or token.get("token")
                confirmed = httpx.post(REVOKE, data={"token": secret}, timeout=10).is_success
            except httpx.HTTPError:
                log.warning("could not reach Google to cancel the token")
        self._vault.forget()
        return confirmed
