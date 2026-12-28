from __future__ import annotations

import json
import os
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from fineprint.db.store import Store
from fineprint.ingest.models import Message
from fineprint.ingest.normalise import dedupe, read_file

DEMO = Path(__file__).parent.parent / "data" / "demo"


@pytest.fixture(scope="session")
def demo_messages() -> dict[str, Message]:
    return {m.id: m for m in dedupe(read_file(DEMO / "mailbox.mbox", "demo"))[0]}


@pytest.fixture(scope="session")
def gold() -> dict[str, dict[str, Any]]:
    lines = (DEMO / "gold_messages.jsonl").read_text(encoding="utf-8").splitlines()[1:]
    return {row["message_id"]: row for row in map(json.loads, lines)}


@pytest.fixture
def store() -> Iterator[Store]:
    """An empty database schema that disappears after the test."""
    url = os.environ.get("FINEPRINT_TEST_DATABASE_URL")
    if not url:
        pytest.skip("set FINEPRINT_TEST_DATABASE_URL to run database tests")
    db = Store(url, f"test_{uuid.uuid4().hex[:12]}")
    name = db.schema
    yield db
    db.schema = name
    db.drop_schema()
    db.pool.close()
