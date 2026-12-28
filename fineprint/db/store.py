"""PostgreSQL storage. Plans, terms and retrieval keep their own few queries next to their logic."""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path
from typing import Any, LiteralString

import psycopg
from pgvector.psycopg import register_vector
from psycopg import sql
from psycopg.rows import DictRow, dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from fineprint.classify.models import Classification
from fineprint.ingest.models import Message
from fineprint.llm.base import Meter
from fineprint.safety.injection import Flag

Row = dict[str, Any]
SCHEMA = Path(__file__).with_name("schema.sql")
USER_TABLES = (
    "actions", "chunks", "changes", "plan_events", "plans", "terms_snapshots", "messages",
    "tokens", "preferences", "audit_log",
)  # fmt: skip
CHECKPOINT_TABLES = ("checkpoint_writes", "checkpoint_blobs", "checkpoints")


class Store:
    """``schema`` keeps tests and evaluation runs away from the user's own data."""

    def __init__(self, url: str, schema: str = "fineprint") -> None:
        self.url = url
        self.schema = schema
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema)))
            conn.execute(sql.SQL("SET search_path TO {}, public").format(sql.Identifier(schema)))
            conn.execute(sql.SQL(_schema()))
        self.pool: ConnectionPool[psycopg.Connection[DictRow]] = ConnectionPool(
            url,
            min_size=1,
            max_size=8,
            open=True,
            kwargs={
                "row_factory": dict_row,
                "autocommit": True,
                "prepare_threshold": 0,
                "options": f"-c search_path={schema},public",
            },
            configure=register_vector,
        )

    def close(self) -> None:
        self.pool.close()

    @contextmanager
    def connect(self) -> Iterator[psycopg.Connection[DictRow]]:
        with self.pool.connection() as conn, conn.transaction():
            yield conn

    def rows(self, query: LiteralString, *args: object) -> list[Row]:
        with self.connect() as conn:
            return conn.execute(query, args).fetchall()

    def row(self, query: LiteralString, *args: object) -> Row | None:
        with self.connect() as conn:
            return conn.execute(query, args).fetchone()

    def run(self, query: LiteralString, *args: object) -> int:
        with self.connect() as conn:
            return conn.execute(query, args).rowcount

    # --- messages --------------------------------------------------------------------------------

    def add_messages(self, messages: Sequence[Message]) -> int:
        """Insert new messages. Returns how many were new, so importing twice is harmless."""
        added = 0
        with self.connect() as conn:
            for m in messages:
                added += conn.execute(
                    """INSERT INTO messages (id, sent_at, notice_at, origin_name, origin_domain, subject, data)
                       VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING""",
                    (m.id, m.sent_at, m.notice_at, m.origin_name, m.origin_domain, m.subject,
                     Jsonb(m.model_dump(mode="json"))),
                ).rowcount  # fmt: skip
        return added

    def message(self, message_id: str) -> Message:
        row = self.row("SELECT data FROM messages WHERE id = %s", message_id)
        if row is None:
            raise KeyError(message_id)
        return Message.model_validate(row["data"])

    def unprocessed(self) -> list[str]:
        """Oldest first, so plans exist before the notices that change them."""
        found = self.rows("SELECT id FROM messages WHERE processed_at IS NULL ORDER BY sent_at, id")
        return [r["id"] for r in found]

    def save_classification(
        self, message_id: str, c: Classification, flags: Sequence[Flag]
    ) -> None:
        self.run(
            "UPDATE messages SET label = %s, confidence = %s, method = %s, flags = %s WHERE id = %s",
            c.label.value, c.confidence, c.method, Jsonb([asdict(f) for f in flags]), message_id,
        )  # fmt: skip

    def finish_message(self, message_id: str, meter: Meter, now: datetime) -> None:
        usage = {
            "model_calls": len(meter.calls),
            "tool_calls": meter.tool_calls,
            "input_tokens": sum(u.input_tokens for u in meter.calls),
            "output_tokens": sum(u.output_tokens for u in meter.calls),
            "seconds": round(meter.seconds, 2),
            "cost_usd": round(sum(u.cost_usd for u in meter.calls), 6),
        }
        self.run(
            "UPDATE messages SET processed_at = %s, usage = %s WHERE id = %s",
            now, Jsonb(usage), message_id,
        )  # fmt: skip

    # --- changes and actions ---------------------------------------------------------------------

    def save_change(self, change: Mapping[str, Any]) -> int:
        row = self.row(
            """INSERT INTO changes (message_id, plan_id, match, label, extraction, impact, act_by, key_date, terms)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (message_id) DO UPDATE SET plan_id = excluded.plan_id, match = excluded.match,
                 extraction = excluded.extraction, impact = excluded.impact, act_by = excluded.act_by,
                 key_date = excluded.key_date, terms = excluded.terms
               RETURNING id""",
            change["message_id"], change["plan_id"], Jsonb(change["match"]), change["label"],
            Jsonb(change["extraction"]), Jsonb(change["impact"]), change["act_by"], change["key_date"],
            Jsonb(change["terms"]) if change["terms"] else None,
        )  # fmt: skip
        assert row is not None  # noqa: S101 - RETURNING always yields a row
        return int(row["id"])

    def changes(self) -> list[Row]:
        return self.rows(
            """SELECT c.*, m.subject, m.origin_name, m.sent_at, m.notice_at, m.flags, m.confidence,
                      p.name AS plan_name, p.provider,
                      (SELECT count(*) FROM actions a WHERE a.change_id = c.id AND a.status = 'pending') AS pending
               FROM changes c JOIN messages m ON m.id = c.message_id LEFT JOIN plans p ON p.id = c.plan_id
               ORDER BY m.sent_at DESC"""
        )

    def change(self, change_id: int) -> Row | None:
        return next((r for r in self.changes() if r["id"] == change_id), None)

    def add_action(
        self, action_id: str, change_id: int, kind: str, payload: Mapping[str, Any], why: str = ""
    ) -> None:
        self.run(
            """INSERT INTO actions (id, change_id, kind, payload, why) VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT (id) DO UPDATE SET payload = excluded.payload, why = excluded.why
               WHERE actions.status = 'pending'""",
            action_id, change_id, kind, Jsonb(payload), why,
        )  # fmt: skip

    def actions(self, change_id: int | None = None) -> list[Row]:
        return self.rows(
            "SELECT * FROM actions WHERE %s::bigint IS NULL OR change_id = %s ORDER BY change_id, id",
            change_id, change_id,
        )  # fmt: skip

    def action(self, action_id: str) -> Row | None:
        return self.row("SELECT * FROM actions WHERE id = %s", action_id)

    def decide_action(
        self, action_id: str, approved: bool, payload: Mapping[str, Any], now: datetime
    ) -> bool:
        """Record the user's decision. False when it was already decided, so nothing runs twice."""
        with self.connect() as conn:
            done = conn.execute(
                """UPDATE actions SET status = %s, payload = %s, decided_at = %s
                   WHERE id = %s AND status = 'pending'""",
                ("approved" if approved else "rejected", Jsonb(payload), now, action_id),
            ).rowcount
            if done:
                conn.execute(
                    "INSERT INTO audit_log (at, event, detail) VALUES (%s, %s, %s)",
                    (
                        now,
                        "action_approved" if approved else "action_rejected",
                        Jsonb({"action": action_id}),
                    ),
                )
        return bool(done)

    def finish_action(
        self, action_id: str, ok: bool, result: Mapping[str, Any], now: datetime
    ) -> None:
        """Only an approved action can ever be marked as done."""
        changed = self.run(
            "UPDATE actions SET status = %s, result = %s WHERE id = %s AND status = 'approved'",
            "done" if ok else "failed", Jsonb(result), action_id,
        )  # fmt: skip
        if not changed:
            raise PermissionError(f"action {action_id} was not approved")
        self.audit("action_done" if ok else "action_failed", {"action": action_id}, now)

    # --- audit, preferences, tokens ----------------------------------------------------------------

    def audit(self, event: str, detail: Mapping[str, Any], now: datetime) -> None:
        self.run(
            "INSERT INTO audit_log (at, event, detail) VALUES (%s, %s, %s)",
            now,
            event,
            Jsonb(detail),
        )

    def preference(self, name: str, default: Any = None) -> Any:
        row = self.row("SELECT value FROM preferences WHERE name = %s", name)
        return row["value"] if row else default

    def set_preference(self, name: str, value: Any) -> None:
        self.run(
            """INSERT INTO preferences (name, value) VALUES (%s, %s)
               ON CONFLICT (name) DO UPDATE SET value = excluded.value""",
            name, Jsonb(value),
        )  # fmt: skip

    # --- export and delete -------------------------------------------------------------------------

    def export(self) -> dict[str, list[Row]]:
        """Everything about the user except sealed tokens and vectors, which mean nothing outside."""
        out: dict[str, list[Row]] = {}
        with self.connect() as conn:
            for table in USER_TABLES:
                if table in {"tokens", "chunks"}:
                    continue
                rows = conn.execute(
                    sql.SQL("SELECT * FROM {}").format(sql.Identifier(table))
                ).fetchall()
                out[table] = json.loads(json.dumps(rows, default=_plain))
        return out

    def delete_everything(self) -> dict[str, int]:
        """Remove every row, vector, checkpoint and token. Returns the rows left, which must be zero."""
        left: dict[str, int] = {}
        with self.connect() as conn:
            present = {
                r["tablename"]
                for r in conn.execute(
                    "SELECT tablename FROM pg_tables WHERE schemaname = %s", (self.schema,)
                )
            }
            tables = [t for t in (*USER_TABLES, *CHECKPOINT_TABLES) if t in present]
            names = sql.SQL(", ").join(sql.Identifier(t) for t in tables)
            conn.execute(sql.SQL("TRUNCATE {} RESTART IDENTITY CASCADE").format(names))
            for t in tables:
                count = conn.execute(
                    sql.SQL("SELECT count(*) AS n FROM {}").format(sql.Identifier(t))
                )
                row = count.fetchone()
                left[t] = row["n"] if row else 0
        return left

    def drop_schema(self) -> None:
        """For tests and evaluation runs only."""
        if self.schema == "fineprint":
            raise PermissionError("refusing to drop the user's schema")
        with self.connect() as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))


def _schema() -> LiteralString:
    return SCHEMA.read_text(encoding="utf-8")  # our own file, never user input


def _plain(value: object) -> str:
    return value.isoformat() if isinstance(value, date | datetime) else str(value)
