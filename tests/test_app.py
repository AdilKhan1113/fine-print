"""How the parts are wired: where terms come from, what happens when things are down, and the CLI."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from fineprint import cli
from fineprint.agent.state import Decision
from fineprint.agent.view import inbox
from fineprint.app import App, build_app, build_fetcher
from fineprint.db.store import Store
from fineprint.ingest.models import Message
from fineprint.llm.base import ModelUnavailable
from fineprint.settings import DEMO_NOW, Settings, get_settings
from fineprint.terms.fetch import FetchError
from tests.conftest import DEMO, database_url
from tests.demo import DemoRun
from tests.fakes import ScriptedModel


def test_demo_terms_come_from_disk_and_real_ones_only_when_allowed() -> None:
    fetcher = build_fetcher(Settings(), allow_web=False)
    page = fetcher.fetch("https://www.halyra.example/legal/terms-2027-03-01.html", "halyra.example")
    assert "60 days" in page
    with pytest.raises(FetchError, match="switched off"):
        fetcher.fetch("https://real.test/terms", "real.test")


@pytest.fixture
def small(demo_messages: dict[str, Message], tmp_path: Path) -> Iterator[App]:
    """Four price emails that need a model, and a model that cannot be reached."""
    settings = Settings(
        database_url=database_url(), demo_now=DEMO_NOW, var_dir=tmp_path, embedding="hash"
    )
    model = ScriptedModel(*[ModelUnavailable("local-model is not answering")] * 20)
    app = build_app(settings, schema=f"test_{uuid.uuid4().hex[:12]}", model=model)
    app.store.add_messages([m for i, m in demo_messages.items() if "-price" in i][:5])
    yield app
    app.store.drop_schema()
    app.close()


@pytest.mark.db
def test_mail_waits_when_the_model_cannot_be_reached(small: App) -> None:
    done = small.assistant.process_new()
    assert done == {"failed": 5} and small.assistant.problem == "local-model is not answering"
    assert len(small.store.unprocessed()) == 5 and inbox(small.store, small.settings.today()) == []
    assert len(small.model.prompts) == 3  # type: ignore[attr-defined]  # gives up after three


@pytest.mark.db
def test_a_problem_at_google_keeps_the_file_and_the_other_suggestions(
    demo_copy: DemoRun, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: Any) -> str:
        raise ConnectionError

    monkeypatch.setattr(
        demo_copy.app.assistant.deps.performer,
        "_google",
        type("G", (), {"save_draft": broken, "add_event": broken})(),
    )
    change = inbox(demo_copy.store, demo_copy.today)[2]
    reminder, cancel = f"{change.id}-reminder", f"{change.id}-draft-cancel"
    demo_copy.app.assistant.answer(change.id, Decision(action_id=reminder, decision="approve"))
    done = demo_copy.store.action(reminder)
    assert (
        done
        and done["status"] == "done"
        and done["result"]["problem"]
        and (demo_copy.out / done["result"]["file"]).exists()
    )
    demo_copy.app.assistant.answer(change.id, Decision(action_id=cancel, decision="reject"))


@pytest.fixture
def command(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, demo: DemoRun) -> Iterator[Any]:
    """The command line against throwaway schemas, with the gold model."""
    names: dict[str, str] = {}

    def isolated(settings: Settings, *, schema: str = "fineprint", use_google: bool = False) -> App:
        name = names.setdefault(schema, f"test_{uuid.uuid4().hex[:12]}")
        return build_app(settings, schema=name, model=demo.app.model, embedder=demo.app.embedder)

    settings = Settings(database_url=database_url(), var_dir=tmp_path)
    monkeypatch.setattr("fineprint.app.build_app", isolated)
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    yield lambda *args: CliRunner().invoke(cli.app, list(args))
    for name in names.values():
        store = Store(settings.database_url, name)
        store.drop_schema()
        store.close()


@pytest.mark.db
def test_process_prints_the_digest_and_delete_clears_the_demo(command: Any) -> None:
    done = command("process", "--demo")
    assert done.exit_code == 0, done.output
    assert (
        "Your subscriptions cost 6,840 AED a year." in done.output
        and "Act by 28 February 2027" in done.output
    )
    refused = command("delete", "--demo")
    assert refused.exit_code == 1
    gone = command("delete", "--demo", "--yes")
    assert gone.exit_code == 0 and "0 records left" in gone.output


def test_serve_only_listens_on_this_computer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "get_settings", lambda: Settings(host="0.0.0.0"))  # noqa: S104
    got = CliRunner().invoke(cli.app, ["serve"])
    assert got.exit_code == 2 and "only listens on this computer" in got.output


def test_generate_is_a_command() -> None:
    assert "generate" in CliRunner().invoke(cli.app, ["--help"]).output
    assert get_settings() is get_settings() and DEMO.exists()
