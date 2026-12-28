from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from fineprint.db.store import Store
from fineprint.ingest.models import Message
from fineprint.llm.base import Meter, ModelError
from fineprint.terms import fetch
from fineprint.terms.diff import Category, ClauseChange, TermsDiff, align, compare, figures, prove
from fineprint.terms.document import Section, TermsDocument, parse_html, parse_text
from fineprint.terms.fetch import DemoFetcher, FetchError, HttpFetcher, check_url
from fineprint.terms.highlights import highlights
from fineprint.terms.judge import judge
from fineprint.terms.service import FIRST_VERSION, review_terms
from tests.conftest import DEMO
from tests.fakes import ScriptedModel

TERMS = DEMO / "terms"
CHANGES = json.loads((DEMO / "gold_terms.json").read_text(encoding="utf-8"))["changes"]
PAIRS = sorted({(c["provider"], c["old_version"], c["new_version"]) for c in CHANGES})


def load(provider: str, version: str) -> TermsDocument:
    return parse_html((TERMS / provider / f"terms-{version}.html").read_text(encoding="utf-8"))


def doc(*sections: tuple[str, str]) -> TermsDocument:
    return TermsDocument(title="Terms", sections=[Section(title=t, text=x) for t, x in sections])


def test_html_sections_lose_navigation_numbers_and_styling() -> None:
    got = load("halyra", "2027-03-01")
    assert got.title == "Halyra General Terms and Conditions"
    assert [s.title for s in got.sections][:3] == [
        "About these terms",
        "Your service",
        "Prices and payment",
    ]
    assert got.sections[0].number == "1"
    assert "Home" not in " ".join(s.text for s in got.sections)


def test_plain_and_headingless_terms_are_split_by_numbered_lines() -> None:
    text = "Intro words.\n1. Paying\nYou pay monthly.\n2) Leaving\nGive notice.\nThen go."
    got = parse_text(text)
    assert [(s.title, s.text) for s in got.sections][1:] == [
        ("Paying", "You pay monthly."), ("Leaving", "Give notice.\nThen go."),
    ]  # fmt: skip
    same = parse_html("<h1>T</h1><div>1. Paying</div><div>You pay monthly.</div>")
    assert same.sections[0].title == "Paying"


def test_the_fingerprint_ignores_layout() -> None:
    a = parse_html("<h1>T</h1><h2>1. Fees</h2><p>You pay  5 AED.</p>")
    b = parse_html("<h1>T</h1><h3>4) Fees</h3><div><p>You pay 5 AED.</p></div>")
    assert a.sha256 == b.sha256


@pytest.mark.parametrize(("provider", "old", "new"), PAIRS)
def test_every_labelled_change_is_found_and_nothing_else(provider: str, old: str, new: str) -> None:
    diff = compare(load(provider, old), load(provider, new))
    left = list(diff.changes)
    for c in CHANGES:
        if (c["provider"], c["old_version"], c["new_version"]) != (provider, old, new):
            continue
        if c["kind"] == "title_changed":
            assert (c["old"], c["new"]) in diff.renamed
        elif c["kind"] == "moved":
            assert c["section"] in diff.moved
        else:
            side = "after" if c["new"] else "before"
            wanted = c["new"] or c["old"]
            hit = next(x for x in left if (s := getattr(x, side)) and (wanted in s or s in wanted))
            left.remove(hit)
    assert left == []


def test_sections_are_matched_by_content_when_renamed_and_reordered() -> None:
    old = doc(
        ("Fees", "We charge 5 AED for paper bills."),
        ("Leaving", "You can leave at any time by email."),
    )
    new = doc(
        ("Ending things", "You can leave at any time by email."),
        ("Fees", "We charge 9 AED for paper bills."),
    )
    pairs = [(p.old and p.old.title, p.new and p.new.title) for p in align(old, new)]
    assert pairs == [("Leaving", "Ending things"), ("Fees", "Fees")]
    diff = compare(old, new)
    assert diff.renamed == [("Leaving", "Ending things")] and len(diff.changes) == 1
    assert diff.changes[0].proof == "a number changed from 5 to 9"


def test_a_sentence_that_only_moved_is_not_a_change() -> None:
    line = "You must return the router within 14 days."
    old = doc(
        ("Equipment", f"The router is ours. {line}"),
        ("Ending", "Tell us by email when you want to end it."),
    )
    new = doc(
        ("Equipment", "The router is ours."),
        ("Ending", f"Tell us by email when you want to end it. {line}"),
    )
    assert compare(old, new).changes == []


@pytest.mark.parametrize(
    ("before", "after", "proven"),
    [
        ("Give one month's notice.", "Give two months' notice.", True),
        ("Give 1 month notice.", "Give one month notice.", False),
        ("We refund you.", "We do not refund you.", True),
        ("Lost items are kept for 30 days.", "We keep lost items for 30 days.", False),
        ("The fee is 10%.", "The fee is 15%.", True),
        ("You may cancel.", "You may cancel for a fee of 20 AED.", True),
        ("Pay 1,000 AED.", "Pay 1000 AED.", False),
    ],
)
def test_code_proves_what_it_can(before: str, after: str, proven: bool) -> None:
    assert (prove(before, after) is not None) is proven


def test_figures_read_words_and_digits_alike() -> None:
    assert figures("two months and 14 days, up to 5%") == ["14", "2", "5%"]


def one(before: str | None, after: str | None) -> TermsDiff:
    kind: Any = "changed" if before and after else "added" if after else "removed"
    return TermsDiff(
        changes=[ClauseChange(kind=kind, section="S", before=before, after=after, proof=prove(before or "", after or "") if before and after else None)]
    )  # fmt: skip


def say(effect: str, summary: str = "It changed.") -> dict[str, Any]:
    return {
        "changes": [
            {"number": 1, "effect": effect, "category": "notice_periods", "summary": summary}
        ]
    }


def test_the_model_cannot_wave_through_a_changed_number() -> None:
    got = judge(
        one("Give 30 days' notice.", "Give 60 days' notice."),
        "T",
        ScriptedModel(say("same")),
        Meter(),
    ).changes[0]
    assert got.substantive is True and got.judged_by == "code"


def test_a_summary_with_an_invented_number_is_dropped() -> None:
    diff = one("Give 30 days' notice.", "Give 60 days' notice.")
    bad = judge(
        diff, "T", ScriptedModel(say("different", "Notice is now 90 days.")), Meter()
    ).changes[0]
    good = judge(
        diff, "T", ScriptedModel(say("different", "Notice doubles from 30 to 60 days.")), Meter()
    ).changes[0]
    assert bad.summary is None and bad.after == "Give 60 days' notice."
    assert good.summary == "Notice doubles from 30 to 60 days." and good.category is Category.NOTICE


def test_rewording_is_left_out_and_silence_is_not_a_verdict() -> None:
    diff = one("We keep lost items for 30 days.", "Lost items are kept for 30 days.")
    assert judge(diff, "T", ScriptedModel(say("same")), Meter()).changes[0].substantive is False
    quiet = judge(diff, "T", ScriptedModel(ModelError("offline")), Meter()).changes[0]
    assert quiet.substantive is None and quiet.judged_by == "not_judged"


def test_highlights_quote_the_terms_word_for_word() -> None:
    document = load("sandquill", "2026-09-01")
    text = " ".join(s.text for s in document.sections)
    found = highlights(document)
    assert len(found) >= 4 and len({h.quote for h in found}) == len(found)
    assert all(h.quote in text for h in found)


# --- fetching ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://www.shop.test/terms",
        "https://evil.test/terms",
        "https://shop.test.evil.test/terms",
        "https://user:pw@shop.test/terms",
        "https://shop.test:8443/terms",
        "file:///etc/passwd",
        "https:///terms",
    ],
)
def test_only_the_senders_own_https_site_is_fetched(url: str) -> None:
    with pytest.raises(FetchError):
        check_url(url, "shop.test")


def client(handler: Any) -> HttpFetcher:
    return HttpFetcher(httpx.Client(transport=httpx.MockTransport(handler), trust_env=False))


@pytest.mark.parametrize(
    "address", ["127.0.0.1", "10.0.0.8", "169.254.169.254", "::1", "192.168.1.1", "224.0.0.1"]
)
def test_private_addresses_are_refused(address: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        fetch.socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", (address, 443))]
    )
    calls: list[str] = []
    with pytest.raises(FetchError, match="private network"):
        client(lambda r: calls.append(str(r.url)) or httpx.Response(200)).fetch(
            "https://shop.test/t", "shop.test"
        )
    assert calls == []


@pytest.fixture
def public(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        fetch.socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("93.184.215.14", 443))]
    )


HTML = {"content-type": "text/html; charset=utf-8"}


def test_a_page_is_fetched_politely_and_only_once(public: None) -> None:
    seen: list[httpx.Request] = []

    def reply(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, headers=HTML, text="<h2>Fees</h2><p>None.</p>")

    assert "Fees" in client(reply).fetch("https://www.shop.test/terms", "shop.test")
    assert len(seen) == 1 and seen[0].method == "GET"
    assert "FinePrint" in seen[0].headers["user-agent"] and "cookie" not in seen[0].headers


@pytest.mark.parametrize(
    ("response", "why"),
    [
        (lambda r: httpx.Response(302, headers={"location": "https://evil.test/x"}), "own site"),
        (lambda r: httpx.Response(302, headers={"location": str(r.url)}), "too many times"),
        (lambda r: httpx.Response(404), "error 404"),
        (lambda r: httpx.Response(200, headers={"content-type": "application/pdf"}), "cannot read"),
        (
            lambda r: httpx.Response(200, headers=HTML, content=b"x" * (fetch.MAX_BYTES + 1)),
            "too large",
        ),
    ],
)
def test_bad_replies_are_refused(public: None, response: Any, why: str) -> None:
    with pytest.raises(FetchError, match=why):
        client(response).fetch("https://shop.test/terms", "shop.test")


# --- snapshots --------------------------------------------------------------------------------------


@pytest.mark.db
def test_first_version_then_same_then_changed(
    store: Store, demo_messages: dict[str, Message]
) -> None:
    store.add_messages(list(demo_messages.values())[:3])
    any_id = next(iter(demo_messages))
    fetcher = DemoFetcher(TERMS)

    def look(version: str, month: int) -> Any:
        url = f"https://www.halyra.example/legal/terms-{version}.html"
        return review_terms(
            store, fetcher, ScriptedModel(ModelError("offline")), Meter(), url=url, domain="halyra.example",
            message_id=any_id, at=datetime(2026, month, 1, tzinfo=UTC),
        )  # fmt: skip

    first = look("2025-06-01", 1)
    assert first.status == "first_version" and first.message == FIRST_VERSION and first.highlights
    assert look("2025-06-01", 2).status == "same"
    changed = look("2026-03-15", 3)
    assert changed.status == "compared" and changed.diff and len(changed.diff.changes) == 3
    assert look("1999-01-01", 4).status == "not_available"
