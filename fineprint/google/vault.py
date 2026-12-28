"""Google sign-in tokens, encrypted with a key that lives in the operating system's keyring."""

from __future__ import annotations

import contextlib
import json
from pathlib import Path
from typing import Any

import keyring
import keyring.errors
from cryptography.fernet import Fernet, InvalidToken
from psycopg.types.json import Jsonb

from fineprint.db.store import Store

SERVICE = "fineprint"
USER = "token-key"


class VaultError(Exception):
    """The key is missing. The message is shown to the user."""


class Vault:
    """The database only ever holds sealed tokens. Copying it does not give access to any mailbox."""

    def __init__(self, store: Store, key_file: Path | None = None) -> None:
        self._store = store
        self._key_file = key_file

    def _key(self, create: bool) -> bytes | None:
        if (
            self._key_file
        ):  # only when the user has set FINEPRINT_KEY_FILE, for machines with no keyring
            if not self._key_file.exists() and create:
                self._key_file.parent.mkdir(parents=True, exist_ok=True)
                self._key_file.touch(mode=0o600)
                self._key_file.write_bytes(Fernet.generate_key())
            return self._key_file.read_bytes().strip() if self._key_file.exists() else None
        try:
            found = keyring.get_password(SERVICE, USER)
            if found is None and create:
                found = Fernet.generate_key().decode()
                keyring.set_password(SERVICE, USER, found)
        except keyring.errors.KeyringError as exc:
            raise VaultError(
                "This computer has no unlocked keyring to keep the key in, so Google sign-in is off. "
                "Run Fine Print outside Docker, or see “Gmail” in the README."
            ) from exc
        return found.encode() if found else None

    def seal(self, name: str, token: dict[str, Any], scopes: list[str]) -> None:
        key = self._key(create=True)
        if key is None:
            raise VaultError("The token key could not be created.")
        sealed = Fernet(key).encrypt(json.dumps(token).encode())
        self._store.run(
            """INSERT INTO tokens (name, sealed, scopes) VALUES (%s, %s, %s)
               ON CONFLICT (name) DO UPDATE SET sealed = excluded.sealed, scopes = excluded.scopes""",
            name, sealed, Jsonb(scopes),
        )  # fmt: skip

    def open(self, name: str) -> dict[str, Any] | None:
        row = self._store.row("SELECT sealed FROM tokens WHERE name = %s", name)
        key = self._key(create=False) if row else None
        if row is None or key is None:
            return None
        try:
            token: dict[str, Any] = json.loads(Fernet(key).decrypt(bytes(row["sealed"])))
        except InvalidToken:
            return None
        return token

    def forget(self) -> None:
        """Delete the tokens and the key, so even a backup of the database is useless."""
        self._store.run("DELETE FROM tokens")
        if self._key_file:
            self._key_file.unlink(missing_ok=True)
            return
        with contextlib.suppress(keyring.errors.KeyringError):  # there may be no key, or no keyring
            keyring.delete_password(SERVICE, USER)
