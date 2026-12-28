from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from icalendar import Calendar

from fineprint.api.server import create_api
from fineprint.db.store import CHECKPOINT_TABLES, USER_TABLES
from tests.conftest import DEMO
from tests.demo import DemoRun

pytestmark = pytest.mark.db
HEADERS = {"X-Fine-Print": "1"}


def browser(run: DemoRun, **headers: str) -> TestClient:
    return TestClient(
        create_api(run.app, start_worker=False), base_url="http://127.0.0.1:8000", headers=headers
    )


@pytest.fixture
def web(demo_copy: DemoRun) -> Iterator[TestClient]:
    with browser(demo_copy, **HEADERS) as client:
        yield client


def test_overview_tells_the_demo_story(web: TestClient) -> None:
    got = web.get("/api/overview").json()
    assert got["attention"] == 3 and got["totals"] == [
        {"currency": "AED", "minor": 684000, "text": "6,840 AED"}
    ]
    assert got["today"] == "2027-02-19" and got["demo"] is True and got["messages"] == 400


def test_change_detail_gives_the_page_everything_it_highlights(web: TestClient) -> None:
    top = web.get("/api/changes").json()[0]
    got = web.get(f"/api/changes/{top['id']}").json()
    price = got["extraction"]["fields"]["new_price"]
    assert got["body"][price["start"] : price["end"]] == "229 AED"
    assert got["body"][price["quote_start"] : price["quote_end"]] == price["quote"]
    assert {a["kind"] for a in got["actions"]} == {
        "reminder",
        "draft_keep_price",
        "draft_cancel",
        "review_plan",
    }
    assert got["impact"]["per_year"] == {"minor": 36000, "currency": "AED"}
    assert web.get("/api/changes/99999").status_code == 404


def test_other_websites_cannot_press_buttons(demo_copy: DemoRun) -> None:
    with browser(demo_copy) as plain:
        assert plain.post("/api/delete", json={"confirm": "delete everything"}).status_code == 403
    with browser(demo_copy, **HEADERS, Origin="https://evil.example") as cross:
        assert cross.post("/api/ask", json={"question": "hello there"}).status_code == 403
    with browser(demo_copy, **HEADERS, Origin="http://127.0.0.1:8000") as own:
        assert own.post("/api/ask", json={"question": "hello there"}).status_code == 200
    with TestClient(
        create_api(demo_copy.app, start_worker=False), base_url="http://evil.example"
    ) as rebound:
        assert rebound.get("/api/overview").status_code == 400


def test_responses_are_locked_down(web: TestClient) -> None:
    headers = web.get("/api/overview").headers
    assert "default-src 'self'" in headers["content-security-policy"]
    assert headers["x-frame-options"] == "DENY" and headers["cache-control"] == "no-store"


def test_approve_edit_reject_and_download(web: TestClient) -> None:
    change = web.get("/api/changes").json()[1]["id"]
    base = f"/api/changes/{change}/actions/{change}"
    assert web.get(f"/api/actions/{change}-reminder/file").status_code == 404

    edited = {"kind": "reminder", "title": "Cancel Plumvue?", "day": "2027-03-01", "notes": ""}
    got = web.post(f"{base}-reminder", json={"decision": "approve", "payload": edited})
    assert got.status_code == 200 and got.json()["change"]["pending"] == 3
    file = web.get(f"/api/actions/{change}-reminder/file")
    assert (
        file.headers["content-type"].startswith("text/calendar")
        and "attachment" in file.headers["content-disposition"]
    )
    assert Calendar.from_ical(file.content).walk("VEVENT")[0]["summary"] == "Cancel Plumvue?"

    assert web.post(f"{base}-draft-cancel", json={"decision": "reject"}).status_code == 200
    assert web.get(f"/api/actions/{change}-draft-cancel/file").status_code == 404
    again = web.post(f"{base}-reminder", json={"decision": "approve"})
    assert again.status_code == 409 and "already" in again.json()["detail"]


@pytest.mark.parametrize(
    "body",
    [
        {"decision": "send"},
        {
            "decision": "approve",
            "payload": {
                "kind": "draft_cancel",
                "to": "not an address",
                "subject": "x",
                "body": "y",
            },
        },
        {"decision": "approve", "payload": {"kind": "wire_money"}},
        {"decision": "approve", "extra": 1},
    ],
)
def test_bad_decisions_change_nothing(web: TestClient, body: dict[str, Any]) -> None:
    change = web.get("/api/changes").json()[2]
    assert (
        web.post(
            f"/api/changes/{change['id']}/actions/{change['id']}-draft-cancel", json=body
        ).status_code
        == 422
    )
    assert web.get("/api/changes").json()[2]["pending"] == change["pending"]


def test_plan_question_and_closing_a_change(web: TestClient) -> None:
    asked = next(c for c in web.get("/api/changes").json() if len(c["which_plan"]) == 2)
    detail = web.get(f"/api/changes/{asked['id']}").json()
    assert [p["name"] for p in detail["plan_choices"]] == ["Fibre Home 250", "Mobile Flex 20"]
    assert (
        web.post(f"/api/changes/{asked['id']}/plan", json={"plan_id": "made-up"}).status_code == 409
    )
    got = web.post(
        f"/api/changes/{asked['id']}/plan", json={"plan_id": asked["which_plan"][0]}
    ).json()
    assert got["change"]["plan_name"] == "Fibre Home 250" and got["change"]["which_plan"] == []
    assert web.post(f"/api/changes/{asked['id']}/close").json()["closed"] is True


def test_plans_can_be_added_edited_and_removed(web: TestClient) -> None:
    new = {"provider": "Corner Bakery", "name": "Bread Club", "amount": "10", "period": "weekly"}
    made = web.post("/api/plans", json=new)
    assert (
        made.status_code == 201 and made.json()["yearly"] == "520 AED" and made.json()["confirmed"]
    )
    assert web.post("/api/plans", json=new).status_code == 409
    got = web.get("/api/plans").json()
    assert got["totals"][0]["text"] == "7,360 AED"
    history = got["history"]["AED"]
    assert history[0]["month"] == "2025-08-01" and history[-1]["minor"] == 736000
    path = f"/api/plans/{made.json()['id']}"
    assert web.patch(path, json={"amount": "12.50"}).json()["yearly"] == "650 AED"
    assert web.patch(path, json={"period": "sometimes"}).status_code == 422
    assert web.patch(path, json={"status": "cancelled"}).json()["status"] == "cancelled"
    assert web.get("/api/plans").json()["totals"][0]["text"] == "6,840 AED"
    assert web.delete(path).status_code == 204 and web.delete(path).status_code == 404
    assert web.post("/api/plans", json=new | {"amount": "-5"}).status_code == 422


def test_settings_round_trip(web: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    got = web.patch(
        "/api/settings", json={"reminder_days": 5, "voice": {"name": "Sam"}, "fetch_terms": False}
    ).json()
    assert (
        got["reminder_days"] == 5 and got["voice"]["name"] == "Sam" and got["fetch_terms"] is False
    )
    assert web.patch("/api/settings", json={"reminder_days": 90}).status_code == 422
    assert (
        "ANTHROPIC_API_KEY"
        in web.patch("/api/settings", json={"model": "anthropic"}).json()["detail"]
    )
    assert got["google"] == {"configured": False, "granted": [], "problem": None}
    assert (
        web.post("/api/google/read").status_code == 409
        and web.post("/api/google/send").status_code == 422
    )


def test_ask_and_digest(web: TestClient) -> None:
    got = web.post("/api/ask", json={"question": "What is my gym's cancellation fee?"}).json()
    assert got["status"] == "sources_only" and got["citations"]
    assert web.get("/api/digest").json()["total"] == "Your subscriptions cost 6,840 AED a year."
    assert "attachment" in web.get("/api/digest.eml").headers["content-disposition"]
    assert b"\nTo:" not in web.get("/api/digest.eml").content


def test_import_refuses_what_it_cannot_read(web: TestClient) -> None:
    assert web.post("/api/import", params={"name": "notes.pdf"}, content=b"x").status_code == 422
    assert web.post("/api/import", params={"name": "a.mbox"}, content=b"").status_code == 422
    again = web.post(
        "/api/import", params={"name": "a.mbox"}, content=(DEMO / "mailbox.mbox").read_bytes()
    )
    assert again.json() == {"read": 402, "added": 0, "repeated": 2}


def test_uploads_have_a_size_limit(demo_copy: DemoRun, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("fineprint.api.server.MAX_UPLOAD", 100)
    with browser(demo_copy, **HEADERS) as web:
        assert (
            web.post("/api/import", params={"name": "a.mbox"}, content=b"x" * 101).status_code
            == 413
        )
        assert web.post("/api/ask", content=b"x" * (1024 * 1024 + 1)).status_code == 413


def test_nothing_can_switch_telemetry_on(
    demo_copy: DemoRun, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FASTAPI_OTEL_AUTO_CONFIGURE", "true")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:9")
    config = create_api(demo_copy.app, start_worker=False)._telemetry
    assert not any(config[k] for k in ("tracing", "metrics", "logs", "auto_configure"))


def test_export_then_delete_everything(web: TestClient, demo_copy: DemoRun) -> None:
    data = web.get("/api/export").json()
    assert len(data["messages"]) == 400 and data["plans"] and data["audit_log"]
    assert web.post("/api/delete", json={"confirm": "yes"}).status_code == 422
    demo_copy.app.settings.model = "ollama"  # so the reset does not need a recording file
    got = web.post("/api/delete", json={"confirm": "delete everything"}).json()
    assert got["rows_left"] == 0 and got["files_removed"] >= 1 and not demo_copy.out.exists()
    for table in (*USER_TABLES, *CHECKPOINT_TABLES):
        left = demo_copy.store.row(f"SELECT count(*) AS n FROM {table}")  # type: ignore[arg-type]  # noqa: S608
        assert left == {"n": 0}, table
    assert web.get("/api/overview").json()["messages"] == 0


def test_new_mail_is_processed_in_the_background(demo_copy: DemoRun, tmp_path: Path) -> None:
    """Runs last in this file: the mailbox is empty after the delete above."""
    with browser(demo_copy, **HEADERS) as web:
        got = web.post(
            "/api/import", params={"name": "a.mbox"}, content=(DEMO / "mailbox.mbox").read_bytes()
        ).json()
        assert got["added"] == 400
        demo_copy.app.assistant.stop()
        web.app.state.worker.wait()  # type: ignore[attr-defined]
        assert web.get("/api/overview").json()["progress"]["running"] is False
