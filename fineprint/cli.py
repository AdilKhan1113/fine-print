"""Command line entry point. Run ``fineprint --help``."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from fineprint.safety.redact import install_log_redaction
from fineprint.settings import ROOT, get_settings

app = typer.Typer(no_args_is_help=True, add_completion=False, help=__doc__)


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
