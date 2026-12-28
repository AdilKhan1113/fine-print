"""Fetch, store and compare the terms linked from one message."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from psycopg.types.json import Jsonb
from pydantic import BaseModel
from rapidfuzz import fuzz

from fineprint.db.store import Store
from fineprint.llm.base import Meter, Model, ModelError
from fineprint.terms.diff import TermsDiff, compare
from fineprint.terms.document import Section, TermsDocument, parse_html, parse_text
from fineprint.terms.fetch import Fetcher, FetchError
from fineprint.terms.highlights import Highlight, highlights
from fineprint.terms.judge import judge

FIRST_VERSION = (
    "This is the first version we've seen, so we can't tell you what changed. "
    "Here are the clauses that most affect you."
)


class TermsResult(BaseModel):
    status: Literal["compared", "first_version", "same", "not_available"]
    message: str
    title: str = ""
    url: str = ""
    snapshot_id: int | None = None
    previous_seen: datetime | None = None
    diff: TermsDiff | None = None
    highlights: list[Highlight] = []


def _previous(
    store: Store, domain: str, title: str, before: datetime
) -> tuple[TermsDocument, datetime] | None:
    """The latest earlier snapshot of the *same document*, so a privacy policy is never compared
    with terms of service."""
    rows = store.rows(
        """SELECT title, url, sections, fetched_at FROM terms_snapshots
           WHERE domain = %s AND fetched_at < %s ORDER BY fetched_at DESC""",
        domain, before,
    )  # fmt: skip
    for r in rows:
        if fuzz.token_sort_ratio(r["title"].casefold(), title.casefold()) >= 80:
            sections = [Section.model_validate(s) for s in r["sections"]]
            return TermsDocument(title=r["title"], url=r["url"], sections=sections), r["fetched_at"]
    return None


def review_terms(
    store: Store, fetcher: Fetcher, model: Model, meter: Meter,
    *, url: str, domain: str, message_id: str, at: datetime, explain: bool = True,
) -> TermsResult:  # fmt: skip
    """``explain`` is off for sign-ups, where the snapshot is only stored for later comparison."""
    try:
        meter.check()
        meter.fetches += 1
        raw = fetcher.fetch(url, domain)
    except (FetchError, ModelError) as exc:
        return TermsResult(
            status="not_available", message=f"We could not read the linked terms: {exc}.", url=url
        )
    document = parse_html(raw, url) if "<" in raw[:2000] else parse_text(raw, url=url)
    if not document.sections:
        return TermsResult(
            status="not_available", message="The linked page has no readable terms.", url=url
        )

    earlier = _previous(store, domain, document.title, at)
    row = store.row(
        """INSERT INTO terms_snapshots (domain, url, title, fetched_at, message_id, sha256, sections)
           VALUES (%s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (domain, sha256) DO UPDATE SET url = excluded.url RETURNING id""",
        domain, url, document.title, at, message_id, document.sha256,
        Jsonb([s.model_dump() for s in document.sections]),
    )  # fmt: skip
    snapshot = int(row["id"]) if row else None
    base = TermsResult(
        status="same", message="", title=document.title, url=url, snapshot_id=snapshot
    )
    if earlier is None:
        found = highlights(document) if explain else []
        return base.model_copy(
            update={"status": "first_version", "message": FIRST_VERSION, "highlights": found}
        )
    old, seen = earlier
    if old.sha256 == document.sha256:
        said = "The linked terms are the same as the last version we saw."
        return base.model_copy(update={"message": said, "previous_seen": seen})
    diff = compare(old, document)
    if explain:
        diff = judge(diff, document.title, model, meter)
    real = sum(c.substantive is not False for c in diff.changes)
    said = f"{real} change{'s' if real != 1 else ''} to your rights or costs since the version we saw earlier."
    return base.model_copy(
        update={"status": "compared", "message": said, "diff": diff, "previous_seen": seen}
    )
