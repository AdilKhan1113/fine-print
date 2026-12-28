"""A model that answers from the gold labels. It shows what the rest of the pipeline does when the
model is right, and lets CI run the whole demo without a model, a key or a recording."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from fineprint.classify.models import Label
from fineprint.extract.models import FIELDS
from fineprint.extract.prompts import LINE_NAMES
from fineprint.extract.service import prepare
from fineprint.ingest.models import Message
from fineprint.llm.base import ModelError, T, Usage

DEMO = Path(__file__).parent.parent / "data" / "demo"
DUBAI = ZoneInfo("Asia/Dubai")


class GoldModel:
    name = "gold"

    def __init__(self, messages: dict[str, Message], gold: dict[str, dict[str, Any]]) -> None:
        prepared = [
            (mid, prepare(m, DUBAI, withhold=withhold))
            for mid, m in messages.items()
            for withhold in (True, False)
        ]
        self._by_text = {p.data: (mid, p.lines) for mid, p in prepared}
        self._bodies = {mid: m.body for mid, m in messages.items()}
        self._gold = gold
        self._changes = json.loads((DEMO / "gold_terms.json").read_text(encoding="utf-8"))[
            "changes"
        ]
        self.calls: list[str] = []

    def ask(self, task: str, system: str, user: str, schema: type[T]) -> tuple[T, Usage]:
        self.calls.append(task)
        answers = {"classify": self._classify, "extract": self._extract, "terms": self._judge}
        if task not in answers:
            raise ModelError("the gold model does not answer questions")
        return schema.model_validate(answers[task](user)), Usage(task, "gold", 100, 20, 0.1)

    def _find(self, user: str) -> tuple[dict[str, Any], str, list[Any]]:
        data = re.search(r"<untrusted.*</untrusted>", user, re.S)
        mid, lines = self._by_text[data.group()] if data else ("", [])
        return self._gold[mid], self._bodies[mid], lines

    def _classify(self, user: str) -> dict[str, Any]:
        row, _, _ = self._find(user)
        return {"label": row["label"], "confidence": "high"}

    def _extract(self, user: str) -> dict[str, Any]:
        row, body, lines = self._find(user)
        facts: list[dict[str, Any]] = []
        sentences: dict[str, int] = {}
        for name in FIELDS[Label(row["label"])]:
            if f := row["fields"].get(name):
                at = body.index(f["text"])
                line = next((ln for ln in lines if ln.start <= at < ln.end), None)
                if line and name in LINE_NAMES:
                    sentences[LINE_NAMES[name]] = line.number
                elif line:
                    facts.append({"at": line.number, "field": name, "value": f["value"]})
        empty = {ln: 0 for n, ln in LINE_NAMES.items() if n in FIELDS[Label(row["label"])]}
        return {"facts": facts} | empty | sentences

    def _judge(self, user: str) -> dict[str, Any]:
        out = []
        for m in re.finditer(
            r"Change (\d+)\. Section: [^\n]*\nBefore: ([^\n]*)\nAfter: ([^\n]*)", user
        ):
            gold = self._gold_change(m[2], m[3])
            effect = "different" if gold and gold["substantive"] else "same"
            category = (gold and gold["category"]) or "other"
            out.append(
                {
                    "number": int(m[1]),
                    "effect": effect,
                    "category": category,
                    "summary": "This changed.",
                }
            )
        return {"changes": out}

    def _gold_change(self, before: str, after: str) -> dict[str, Any] | None:
        for c in self._changes:
            shown, wanted = (after, c["new"]) if c["new"] else (before, c["old"])
            if wanted and (wanted in shown or shown in wanted):
                return dict(c)
        return None


class ScriptedModel:
    """Returns the given answers in order. For tests of one route through the graph."""

    name = "scripted"

    def __init__(self, *answers: Any) -> None:
        self._answers = list(answers)
        self.prompts: list[str] = []

    def ask(self, task: str, system: str, user: str, schema: type[T]) -> tuple[T, Usage]:
        self.prompts.append(user)
        answer = self._answers.pop(0) if self._answers else ModelError("no more answers")
        if isinstance(answer, Exception):
            raise answer
        return schema.model_validate(answer), Usage(task, "scripted", 100, 20, 0.1)
