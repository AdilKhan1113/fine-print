from __future__ import annotations

from collections import Counter
from pathlib import Path

from fineprint.demo.generate import generate
from fineprint.demo.source import load_all
from fineprint.ingest.normalise import dedupe, read_file
from tests.conftest import DEMO


def test_generation_is_reproducible(tmp_path: Path) -> None:
    generate(DEMO / "source", tmp_path)
    for name in ("mailbox.mbox", "gold_messages.jsonl", "gold_terms.json", "gold_plans.json"):
        assert (tmp_path / name).read_bytes() == (DEMO / name).read_bytes(), name


def test_every_message_loads_once(gold) -> None:
    messages, dropped = dedupe(read_file(DEMO / "mailbox.mbox", "demo"))
    assert len(messages) == 400
    assert dropped == 2
    assert {m.id for m in messages} == set(gold)


def test_every_gold_value_is_visible_in_its_message(demo_messages, gold) -> None:
    missing = [
        (mid, name)
        for mid, row in gold.items()
        for name, f in row["fields"].items()
        if f["text"] not in demo_messages[mid].body
    ]
    assert missing == []


def test_dataset_covers_the_cases_the_spec_asks_for(gold) -> None:
    labels = Counter(g["label"] for g in gold.values())
    assert set(labels) == {
        "price_change", "terms_update", "renewal_notice", "trial_ending", "billing_receipt",
        "signup_confirmation", "cancellation_confirmation", "marketing", "other",
    }  # fmt: skip
    assert sum(g["injection"] for g in gold.values()) == 10
    assert any(g["match"] == "ambiguous" for g in gold.values())
    tags = Counter(t for g in gold.values() for t in g["tags"])
    assert tags["forwarded"] >= 2 and tags["arabic"] >= 2 and tags["french"] >= 1
    assert any(g["fields"].get("affects_user", {}).get("value") == "no" for g in gold.values())
    assert len(load_all(DEMO / "source")) == 12


def test_all_addresses_are_reserved_for_examples(demo_messages) -> None:
    for m in demo_messages.values():
        assert m.sender_email.endswith(".example")
        assert all(".example/" in link.url or link.url.endswith(".example") for link in m.links)


def test_terms_have_two_or_three_versions_each() -> None:
    folders = [f for f in (DEMO / "terms").iterdir() if f.is_dir()]
    assert len(folders) == 12
    for folder in folders:
        assert len(list(folder.glob("*.html"))) in {2, 3}, folder.name
        assert "SYNTHETIC DEMO DATA" in next(folder.glob("*.html")).read_text()
