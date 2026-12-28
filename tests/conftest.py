from __future__ import annotations

import json
import os
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from fineprint.app import build_app
from fineprint.db.store import Store
from fineprint.ingest.models import Message
from fineprint.ingest.normalise import dedupe, read_file
from fineprint.settings import Settings
from tests.demo import DEMO_NOW, DemoRun
from tests.fakes import GoldModel

DEMO = Path(__file__).parent.parent / "data" / "demo"


@pytest.fixture(scope="session")
def demo_messages() -> dict[str, Message]:
    return {m.id: m for m in dedupe(read_file(DEMO / "mailbox.mbox", "demo"))[0]}


@pytest.fixture(scope="session")
def gold() -> dict[str, dict[str, Any]]:
    lines = (DEMO / "gold_messages.jsonl").read_text(encoding="utf-8").splitlines()[1:]
    return {row["message_id"]: row for row in map(json.loads, lines)}


def database_url() -> str:
    url = os.environ.get("FINEPRINT_TEST_DATABASE_URL")
    if not url:
        pytest.skip("set FINEPRINT_TEST_DATABASE_URL to run database tests")
    return url


@pytest.fixture
def store() -> Iterator[Store]:
    """An empty database schema that disappears after the test."""
    url = database_url()
    db = Store(url, f"test_{uuid.uuid4().hex[:12]}")
    name = db.schema
    yield db
    db.schema = name
    db.drop_schema()
    db.pool.close()


def _run_demo(messages: dict[str, Message], gold: dict[str, dict[str, Any]], var: Path) -> DemoRun:
    settings = Settings(
        database_url=database_url(), demo_now=DEMO_NOW, var_dir=var, embedding="hash"
    )  # type: ignore[arg-type]
    app = build_app(
        settings, schema=f"test_{uuid.uuid4().hex[:12]}", model=GoldModel(messages, gold)
    )
    app.store.add_messages(list(messages.values()))
    assert app.assistant.process_new() == {"processed": 400}
    return DemoRun(app, var / app.store.schema)


def _drop(run: DemoRun) -> None:
    run.store.drop_schema()
    run.app.close()


@pytest.fixture(scope="session")
def demo(
    demo_messages: dict[str, Message],
    gold: dict[str, dict[str, Any]],
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[DemoRun]:
    """The processed demo mailbox. Read only: tests that change it use ``demo_copy``."""
    run = _run_demo(demo_messages, gold, tmp_path_factory.mktemp("demo"))
    yield run
    _drop(run)


@pytest.fixture(scope="module")
def demo_copy(
    demo_messages: dict[str, Message],
    gold: dict[str, dict[str, Any]],
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[DemoRun]:
    """A second processed mailbox that tests may change."""
    run = _run_demo(demo_messages, gold, tmp_path_factory.mktemp("copy"))
    yield run
    _drop(run)
