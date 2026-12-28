from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from fineprint.llm.base import Meter, ModelError
from fineprint.llm.replay import MissingRecording
from fineprint.rag.ask import NOT_FOUND, ask
from fineprint.rag.embed import DIMENSIONS, HashEmbedder
from fineprint.rag.search import HybridRetriever, fuse, search
from tests.demo import DemoRun
from tests.fakes import ScriptedModel

GYM = "What is my gym's cancellation fee?"


def test_fusion_rewards_agreement() -> None:
    assert fuse([[1, 2, 3], [3, 4]])[0] == 3
    assert fuse([[1, 2], []]) == [1, 2] and fuse([]) == []


def test_hash_embeddings_are_unit_length_and_repeatable() -> None:
    a, b = HashEmbedder().embed(["gym fee", ""]), HashEmbedder().embed(["gym fee", ""])
    assert a.shape == (2, DIMENSIONS) and np.allclose(a, b)
    assert np.isclose(np.linalg.norm(a[0]), 1.0) and np.allclose(a[1], 0)


def line_of(model: ScriptedModel, text: str) -> int:
    """The number the prompt gave to the line holding ``text``."""
    [line] = [ln for ln in model.prompts[-1].splitlines() if text in ln][:1]
    return int(line.split(":")[0])


@pytest.mark.db
def test_search_finds_the_clause_by_words_and_by_retriever(demo: DemoRun) -> None:
    rows = search(demo.store, demo.app.embedder, "Ironfern cancellation fee minimum term")
    assert any("cancellation fee of 150 AED" in r["body"] for r in rows)
    docs = HybridRetriever(store=demo.store, embedder=demo.app.embedder, k=3).invoke(
        "Ironfern cancellation fee"
    )
    assert len(docs) == 3 and all(d.metadata["provider"] for d in docs)


@pytest.mark.db
def test_old_terms_stay_out_unless_asked_about(demo: DemoRun) -> None:
    query = "Halyra notice to end your contract"
    now = search(demo.store, demo.app.embedder, query, k=10)
    then = search(demo.store, demo.app.embedder, f"{query} before the change", k=10)
    assert all(r["current"] for r in now) and any("60 days" in r["body"] for r in now)
    assert any(not r["current"] for r in then)


@pytest.mark.db
def test_receipts_and_flagged_text_are_not_indexed(demo: DemoRun) -> None:
    labels = demo.store.rows(
        "SELECT DISTINCT m.label FROM chunks c JOIN messages m ON m.id = c.message_id"
    )
    assert "billing_receipt" not in {r["label"] for r in labels} and "marketing" not in {
        r["label"] for r in labels
    }
    hostile = demo.store.row(
        "SELECT count(*) AS n FROM chunks WHERE body ILIKE '%%report no changes%%' OR body ILIKE '%%AI ASSISTANTS%%'"
    )
    assert hostile == {"n": 0}


def say(answer: str, *lines: int, found: bool = True) -> dict[str, Any]:
    return {"found": found, "answer": answer, "lines": list(lines)}


def answer(demo: DemoRun, reply: Any, question: str = GYM) -> Any:
    return ask(demo.store, demo.app.embedder, ScriptedModel(reply), Meter(), question)


@pytest.mark.db
def test_answers_carry_their_source(demo: DemoRun) -> None:
    probe = ScriptedModel(say("", found=False))
    ask(demo.store, demo.app.embedder, probe, Meter(), GYM)
    fee = line_of(probe, "cancellation fee of 150 AED")
    got = answer(demo, say("Leaving before the minimum term ends costs 150 AED.", fee))
    assert got.status == "answered" and "150 AED" in got.citations[0].quote
    assert got.citations[0].provider == "Ironfern Gym" and got.citations[0].kind == "terms"


@pytest.mark.db
def test_a_figure_without_a_source_is_not_shown(demo: DemoRun) -> None:
    for reply in (
        say("It costs 175 AED.", 1),
        say("It costs 150 AED."),
        say("It costs 150 AED.", 9999),
    ):
        got = answer(demo, reply)
        assert got.status == "sources_only" and "AED" not in got.text and got.citations


@pytest.mark.db
def test_not_found_is_said_plainly(demo: DemoRun) -> None:
    got = answer(demo, say("", found=False), "What is my landlord's phone number?")
    assert got.status == "not_found" and got.text == NOT_FOUND


@pytest.mark.db
def test_plan_totals_can_be_asked_about(demo: DemoRun) -> None:
    probe = ScriptedModel(say("", found=False))
    ask(demo.store, demo.app.embedder, probe, Meter(), "What do I spend a year?")
    total = line_of(probe, "All your active plans together cost 6,840 AED a year.")
    got = answer(demo, say("You spend 6,840 AED a year.", total), "What do I spend a year?")
    assert got.status == "answered" and got.citations[0].kind == "plans"


@pytest.mark.db
@pytest.mark.parametrize("problem", [MissingRecording("none"), ModelError("offline")])
def test_without_a_model_the_closest_passages_are_shown(demo: DemoRun, problem: Exception) -> None:
    got = answer(demo, problem)
    assert got.status == "sources_only" and 1 <= len(got.citations) <= 3
    assert any("cancellation fee of 150 AED" in c.quote for c in got.citations)
