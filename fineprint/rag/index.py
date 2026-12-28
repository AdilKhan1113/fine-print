"""Put emails and terms into the search index."""

from __future__ import annotations

from langchain_text_splitters import RecursiveCharacterTextSplitter

from fineprint.classify.models import RELEVANT, Label
from fineprint.db.store import Store
from fineprint.rag.embed import Embedder

SPLITTER = RecursiveCharacterTextSplitter(
    chunk_size=900, chunk_overlap=0, separators=["\n\n", "\n", ". ", " "]
)
# Receipts repeat every month and would crowd out everything else. "My plans" answers for them.
INDEXED = RELEVANT - {Label.BILLING_RECEIPT}


def _add(
    store: Store, embedder: Embedder, parts: list[tuple[str, str]], *, kind: str, provider: str,
    day: object, message_id: str | None = None, snapshot_id: int | None = None,
) -> None:  # fmt: skip
    vectors = embedder.embed([f"{provider}. {title}. {body}" for title, body in parts])
    with store.connect() as conn:
        for (title, body), vector in zip(parts, vectors, strict=True):
            conn.execute(
                """INSERT INTO chunks (source_kind, message_id, snapshot_id, title, provider, day, body, embedding)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                (kind, message_id, snapshot_id, title, provider, day, body, vector),
            )


def index_message(store: Store, embedder: Embedder, message_id: str) -> None:
    row = store.row("SELECT label, flags FROM messages WHERE id = %s", message_id)
    if row is None or row["label"] is None or Label(row["label"]) not in INDEXED:
        return
    store.run("DELETE FROM chunks WHERE message_id = %s AND source_kind = 'message'", message_id)
    message = store.message(message_id)
    # Text written for an AI is withheld here too, so it cannot reach the "Ask" prompt later.
    body = message.body
    for flag in sorted(row["flags"], key=lambda f: f["start"] or 0, reverse=True):
        if flag["start"] is not None:
            body = body[: flag["start"]] + body[flag["end"] :]
    parts = [(message.subject, p) for p in SPLITTER.split_text(body)]
    _add(store, embedder, parts, kind="message", provider=message.origin_name,
         day=message.notice_at.date(), message_id=message_id)  # fmt: skip


def index_snapshot(store: Store, embedder: Embedder, snapshot_id: int) -> None:
    """Index new terms and mark every older version of the same document as superseded."""
    if store.row("SELECT 1 FROM chunks WHERE snapshot_id = %s", snapshot_id):
        return
    snap = store.row(
        """SELECT t.*, m.origin_name FROM terms_snapshots t JOIN messages m ON m.id = t.message_id
           WHERE t.id = %s""",
        snapshot_id,
    )
    if snap is None:
        return
    parts = [
        (f"{snap['title']}: {s['title']}", piece)
        for s in snap["sections"]
        for piece in SPLITTER.split_text(s["text"])
    ]
    _add(store, embedder, parts, kind="terms", provider=snap["origin_name"],
         day=snap["fetched_at"].date(), snapshot_id=snapshot_id)  # fmt: skip
    store.run(
        """UPDATE chunks SET current = false WHERE snapshot_id IN (
             SELECT id FROM terms_snapshots WHERE domain = %s AND title = %s AND fetched_at < %s)""",
        snap["domain"], snap["title"], snap["fetched_at"],
    )  # fmt: skip
