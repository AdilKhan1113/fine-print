"""The hand-checked answers for the synthetic mailbox."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fineprint.ingest.models import Message
from fineprint.ingest.normalise import dedupe, read_file


@dataclass(frozen=True)
class Gold:
    folder: Path
    messages: dict[str, Message]
    rows: dict[str, dict[str, Any]]
    plans: dict[str, tuple[str, str]]  # gold plan id -> (sender domain, plan name)
    terms: list[dict[str, Any]]
    questions: list[dict[str, Any]]

    def split(self, message_id: str) -> str:
        return str(self.rows[message_id]["split"])


def _lines(path: Path) -> list[dict[str, Any]]:
    """Every file starts with a notice that the data is synthetic."""
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return [r for r in rows if "_notice" not in r]


def load_gold(folder: Path) -> Gold:
    unique, _ = dedupe(read_file(folder / "mailbox.mbox", "demo"))
    plans = json.loads((folder / "gold_plans.json").read_text(encoding="utf-8"))["plans"]
    terms = json.loads((folder / "gold_terms.json").read_text(encoding="utf-8"))["changes"]
    return Gold(
        folder=folder,
        messages={m.id: m for m in unique},
        rows={r["message_id"]: r for r in _lines(folder / "gold_messages.jsonl")},
        plans={p["id"]: (p["domain"], p["name"]) for p in plans},
        terms=terms,
        questions=_lines(folder / "source" / "questions.jsonl"),
    )
