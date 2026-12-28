"""Record real model answers and play them back.

Tests, CI and the offline demo use recordings made from real runs over the demo mailbox. The key is
a hash of the exact prompt and schema, so editing a prompt invalidates its recordings instead of
silently serving old answers.
"""

from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from fineprint.llm.base import Model, ModelError, ModelUnavailable, T, Usage


class MissingRecording(ModelUnavailable):
    """This exact prompt was never recorded."""


def prompt_key(task: str, system: str, user: str, schema: type[BaseModel]) -> str:
    parts = [task, system, user, json.dumps(schema.model_json_schema(), sort_keys=True)]
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:32]


def _load(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    rows = (json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line)
    return {r["key"]: r for r in rows if "key" in r}


class ReplayModel:
    def __init__(self, path: Path) -> None:
        self._rows = _load(path)
        if not self._rows:
            raise FileNotFoundError(f"no recordings in {path}")
        self._name = str(next(iter(self._rows.values()))["model"])

    @property
    def name(self) -> str:
        return self._name

    def ask(self, task: str, system: str, user: str, schema: type[T]) -> tuple[T, Usage]:
        row = self._rows.get(prompt_key(task, system, user, schema))
        if row is None:
            raise MissingRecording(f"no recorded {task} answer for this input")
        if row.get("error"):
            raise ModelError(row["error"])
        try:
            answer = schema.model_validate(row["answer"])
        except ValidationError as exc:
            raise ModelError("recorded answer does not match the schema") from exc
        return answer, Usage(task, row["model"], row["in"], row["out"], row["seconds"])


class RecordingModel:
    """Answers from the recording when it can, otherwise asks the real model and saves the answer."""

    def __init__(self, inner: Model, path: Path) -> None:
        self._inner = inner
        self._path = path
        self._rows = _load(path)
        self._used: set[str] = set()
        self._lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)

    @property
    def name(self) -> str:
        return self._inner.name

    def ask(self, task: str, system: str, user: str, schema: type[T]) -> tuple[T, Usage]:
        key = prompt_key(task, system, user, schema)
        self._used.add(key)
        if row := self._rows.get(key):
            if row.get("error"):
                raise ModelError(row["error"])
            usage = Usage(task, row["model"], row["in"], row["out"], row["seconds"])
            return schema.model_validate(row["answer"]), usage
        try:
            answer, usage = self._inner.ask(task, system, user, schema)
        except ModelError as exc:  # a real outcome too: without it the demo would end differently
            self._save({"key": key, "task": task, "model": self.name, "error": str(exc)})
            raise
        self._save(
            {
                "key": key,
                "task": task,
                "model": usage.model,
                "in": usage.input_tokens,
                "out": usage.output_tokens,
                "seconds": round(usage.seconds, 2),
                "answer": answer.model_dump(mode="json"),
            }
        )
        return answer, usage

    def prune(self) -> int:
        """Forget answers to prompts that no longer exist. Call it after a complete run only."""
        with self._lock:
            stale = self._rows.keys() - self._used
            self._rows = {k: r for k, r in self._rows.items() if k in self._used}
            text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in self._rows.values())
            self._path.write_text(text, encoding="utf-8")
        return len(stale)

    def _save(self, row: dict[str, Any]) -> None:
        with self._lock:
            self._rows[row["key"]] = row
            with self._path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
