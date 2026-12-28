"""Promises about what this app can never do, checked against the code itself."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from fineprint.db.store import CHECKPOINT_TABLES, USER_TABLES
from fineprint.settings import Settings
from tests.demo import DemoRun

ROOT = Path(__file__).parent.parent
SOURCES = sorted((ROOT / "fineprint").rglob("*.py"))
MAIL_LIBRARIES = {"smtplib", "aiosmtplib", "imaplib", "sendgrid", "mailgun", "resend"}


def imports(tree: ast.AST) -> set[str]:
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module.split(".")[0])
    return found


def test_no_code_path_can_send_an_email() -> None:
    assert len(SOURCES) > 40
    for path in SOURCES:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        assert not imports(tree) & MAIL_LIBRARIES, path
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                assert node.attr not in {"send", "sendmail", "send_message", "batchSend"}, (
                    f"{path}:{node.lineno}"
                )
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert (
                    "auth/gmail.send" not in node.value and "auth/gmail.compose" not in node.value
                ), path
                assert "messages/send" not in node.value and "drafts/send" not in node.value, path


def test_only_the_performer_makes_drafts_and_events() -> None:
    makers = {"to_ics", "to_eml", "save_draft", "add_event"}
    for path in SOURCES:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        called = {
            node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
        }
        if path.name != "perform.py":
            assert not called & makers, path


def test_the_app_listens_on_this_machine_only_by_default() -> None:
    assert Settings(_env_file=None).host == "127.0.0.1"  # type: ignore[call-arg]


@pytest.mark.db
def test_nothing_happened_without_an_approval(demo: DemoRun) -> None:
    """After reading 400 emails, ten of them hostile, the app has done nothing but suggest."""
    assert {a["status"] for a in demo.store.actions()} == {"pending"}
    assert not demo.out.exists() or list(demo.out.iterdir()) == []
    assert {r["event"] for r in demo.store.rows("SELECT event FROM audit_log")} == {
        "injection_flagged"
    }


@pytest.mark.db
def test_no_message_went_over_its_limits(demo: DemoRun) -> None:
    worst = demo.store.row("SELECT max((usage->>'tool_calls')::int) AS n FROM messages")
    assert worst and 1 <= worst["n"] <= 6


@pytest.mark.db
def test_delete_removes_every_row_vector_and_checkpoint(demo_copy: DemoRun) -> None:
    def rows() -> dict[str, int]:
        out = {}
        for t in (*USER_TABLES, *CHECKPOINT_TABLES):
            row = demo_copy.store.row(f"SELECT count(*) AS n FROM {t}")  # type: ignore[arg-type]  # noqa: S608
            out[t] = row["n"] if row else 0
        return out

    before = rows()
    assert (
        before["messages"]
        and before["chunks"]
        and before["terms_snapshots"]
        and before["checkpoints"]
    )
    demo_copy.store.delete_everything()
    assert set(rows().values()) == {0}
