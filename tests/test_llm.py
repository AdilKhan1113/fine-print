"""Recording, replaying, limits, and the difference between "no answer" and "cannot be reached"."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel

from fineprint.llm.base import ChatModel, Meter, ModelError, ModelUnavailable, Usage
from fineprint.llm.factory import build_model
from fineprint.llm.replay import MissingRecording, RecordingModel, ReplayModel, prompt_key
from fineprint.settings import Settings
from tests.fakes import ScriptedModel


class Reply(BaseModel):
    n: int


class Other(BaseModel):
    m: int


def test_an_answer_is_recorded_once_and_replayed_exactly(tmp_path: Path) -> None:
    path = tmp_path / "r.jsonl"
    inner = ScriptedModel({"n": 1}, {"n": 2})
    recorder = RecordingModel(inner, path)
    assert recorder.ask("t", "s", "u", Reply)[0].n == 1
    assert recorder.ask("t", "s", "u", Reply)[0].n == 1
    assert len(inner.prompts) == 1 and len(path.read_text().splitlines()) == 1
    answer, usage = ReplayModel(path).ask("t", "s", "u", Reply)
    assert answer.n == 1 and usage.model == inner.name


def test_any_change_to_the_prompt_or_schema_needs_a_new_recording(tmp_path: Path) -> None:
    path = tmp_path / "r.jsonl"
    RecordingModel(ScriptedModel({"n": 1}), path).ask("t", "s", "u", Reply)
    replay = ReplayModel(path)
    for task, system, user, schema in (
        ("x", "s", "u", Reply),
        ("t", "x", "u", Reply),
        ("t", "s", "x", Reply),
        ("t", "s", "u", Other),
    ):
        with pytest.raises(MissingRecording):
            replay.ask(task, system, user, schema)


def test_replay_needs_a_file_and_rejects_damaged_answers(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        ReplayModel(tmp_path / "none.jsonl")
    key = prompt_key("t", "s", "u", Reply)
    (tmp_path / "bad.jsonl").write_text(
        json.dumps(
            {"key": key, "model": "m", "answer": {"n": "x"}, "in": 1, "out": 1, "seconds": 1}
        )
    )
    with pytest.raises(ModelError, match="does not match"):
        ReplayModel(tmp_path / "bad.jsonl").ask("t", "s", "u", Reply)


@pytest.mark.parametrize(
    ("meter", "why"),
    [
        (Meter(max_calls=2, calls=[Usage("t", "m")], fetches=1), "tool call limit"),
        (Meter(max_tokens=10, calls=[Usage("t", "m", 6, 4)]), "token budget"),
        (Meter(max_seconds=5, calls=[Usage("t", "m", seconds=6)]), "time budget"),
    ],
)
def test_limits_stop_runaway_work(meter: Meter, why: str) -> None:
    with pytest.raises(ModelError, match=why):
        meter.check()
    Meter().check()


def test_cost_uses_the_price_of_the_model_and_local_models_are_free() -> None:
    assert Usage("t", "claude-opus-5-6", 1_000_000, 100_000).cost_usd == pytest.approx(6.0)
    assert Usage("t", "qwen3.5:4b", 1_000_000, 100_000).cost_usd == 0


class Chat:
    """The part of a LangChain chat model that ChatModel uses."""

    def __init__(self, *results: Any) -> None:
        self.results = list(results)

    def with_structured_output(self, schema: Any, **options: Any) -> Any:
        assert options == {"method": "json_schema", "include_raw": True}
        return self

    def invoke(self, messages: Any) -> Any:
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        parsed, stop = result
        raw = SimpleNamespace(
            usage_metadata={"input_tokens": 3, "output_tokens": 2},
            response_metadata={"stop_reason": stop},
        )
        return {"raw": raw, "parsed": parsed}


def ask(*results: Any) -> tuple[Reply, Usage]:
    return ChatModel(Chat(*results), "m").ask("t", "s", "u", Reply)  # type: ignore[arg-type]


def test_a_bad_reply_is_tried_once_more_and_both_are_counted() -> None:
    answer, usage = ask((None, "end_turn"), (Reply(n=4), "end_turn"))
    assert answer.n == 4 and (usage.input_tokens, usage.output_tokens) == (6, 4)
    with pytest.raises(ModelError, match="did not match the schema"):
        ask((None, "end_turn"), (None, "max_tokens"))


def test_a_refusal_is_an_answer_but_a_dead_connection_is_not() -> None:
    with pytest.raises(ModelError, match="declined"):
        ask((None, "refusal"))
    with pytest.raises(ModelUnavailable, match="not answering"):
        ask(ConnectionError("down"))


def test_the_factory_builds_what_the_settings_ask_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    assert build_model(Settings(model="ollama")).name == "qwen3.5:4b"
    assert build_model(Settings(model="anthropic")).name == "claude-opus-5-6"
    demo = Settings().for_demo()
    assert demo.model == "replay" and demo.today().isoformat() == "2027-02-19"
    assert Settings(model="ollama").for_demo().model == "ollama"
