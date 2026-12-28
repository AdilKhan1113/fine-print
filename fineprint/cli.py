"""Fine Print on the command line."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer

from fineprint.safety.redact import install_log_redaction
from fineprint.settings import ROOT, get_settings

if TYPE_CHECKING:
    from fineprint.app import App

Demo = Annotated[
    bool, typer.Option("--demo", help="Use the synthetic mailbox, kept apart from your own mail")
]

app = typer.Typer(
    no_args_is_help=True,
    add_completion=False,
    help="Reads the emails about new prices and new terms, on this computer.",
)


@app.callback()
def main() -> None:
    install_log_redaction()


@app.command()
def generate() -> None:
    """Rebuild the synthetic demo mailbox and its gold labels from data/demo/source."""
    from fineprint.demo.generate import generate as build

    demo = ROOT / "data" / "demo"
    build(demo / "source", demo)
    typer.echo(f"Demo data written to {demo}")


@app.command()
def models() -> None:
    """Download the small embedding model, so that everything after this works offline."""
    from fineprint.rag.embed import build_embedder

    settings = get_settings()
    build_embedder("minilm", settings.models_dir).embed(["ready"])
    typer.echo(f"Embedding model ready in {settings.models_dir}")


@app.command("import")
def import_mail(
    path: Annotated[
        Path, typer.Argument(exists=True, help="A .mbox file, an .eml file, or a folder of them")
    ],
) -> None:
    """Load mail from a file. Importing the same file twice adds nothing."""
    from fineprint.db.store import Store
    from fineprint.ingest.normalise import dedupe, read_file

    files = (
        sorted(p for p in path.rglob("*") if p.suffix in {".eml", ".mbox"})
        if path.is_dir()
        else [path]
    )
    demo = ROOT / "data" / "demo" in path.resolve().parents
    read = [m for f in files for m in read_file(f, "demo" if demo else "file")]
    unique, repeated = dedupe(iter(read))
    store = Store(get_settings().database_url)
    added = store.add_messages(unique)
    store.close()
    typer.echo(
        f"Read {len(read)} messages from {path}: {added} new, "
        f"{len(unique) - added} already stored, {repeated} repeated in the file."
    )


def _open(demo: bool) -> App:
    from fineprint.app import build_app
    from fineprint.ingest.normalise import dedupe, read_file

    settings = get_settings()
    if not demo:
        return build_app(settings, use_google=True)
    settings = settings.for_demo()
    ready = build_app(settings, schema="fineprint_demo")
    unique, _ = dedupe(read_file(settings.data_dir / "demo" / "mailbox.mbox", "demo"))
    ready.store.add_messages(unique)
    return ready


@app.command()
def process(demo: Demo = False) -> None:
    """Read new mail with the chosen model and list what needs a decision."""
    from fineprint.agent.digest import build_digest
    from fineprint.agent.view import inbox
    from fineprint.plans.registry import Registry, totals

    ready = _open(demo)
    done = ready.assistant.process_new(
        lambda n, of: typer.echo(f"\r{n} of {of}", nl=n == of, err=True)
    )
    today = ready.settings.today()
    digest = build_digest(inbox(ready.store, today), totals(Registry(ready.store).all()), today)
    ready.close()
    typer.echo(digest.as_text())
    if done["failed"]:
        typer.echo(f"{done['failed']} emails could not be read and will be tried again next time.")


@app.command()
def serve(demo: Demo = False) -> None:
    """Open Fine Print in the browser at http://127.0.0.1:8000."""
    import uvicorn

    from fineprint.api.server import create_api

    settings = get_settings()
    if settings.host not in {"127.0.0.1", "localhost", "::1"} and not settings.in_container:
        raise typer.BadParameter("Fine Print only listens on this computer. Remove FINEPRINT_HOST.")
    ready = _open(demo)
    typer.echo(f"Fine Print is at http://127.0.0.1:{settings.port}")
    uvicorn.run(create_api(ready), host=settings.host, port=settings.port, log_level="warning")
    ready.close()


@app.command("eval")
def evaluate(
    full: Annotated[
        bool, typer.Option("--full", help="Ask the real models for every answer not recorded yet")
    ] = False,
) -> None:
    """Score every stage on the synthetic mailbox and write docs/RESULTS.md.

    Without --full, this replays the recorded answers: no model, no key, no cost.
    """
    from fineprint.eval.main import evaluate as measure

    path = measure(
        get_settings(),
        full=full,
        say=lambda text: typer.echo(f"\r\033[K{text}", nl=False, err=True),
    )
    typer.echo(f"\nWrote {path}")


@app.command()
def delete(
    demo: Demo = False,
    yes: Annotated[bool, typer.Option("--yes", help="Do not ask first")] = False,
) -> None:
    """Disconnect Google and delete all mail, plans, drafts and tokens on this computer."""
    if not yes:
        typer.confirm("Delete everything Fine Print has stored? This cannot be undone.", abort=True)
    ready = _open(demo)
    gone = ready.forget_everything()
    ready.close()
    typer.echo(f"Deleted. {gone.rows_left} records left, {gone.files_removed} files removed.")
    if gone.rows_left:
        raise typer.Exit(1)
