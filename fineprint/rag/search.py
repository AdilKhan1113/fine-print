"""Find passages by meaning and by words, then merge the two rankings."""

from __future__ import annotations

import re
from typing import Any, Literal

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever

from fineprint.db.store import Row, Store
from fineprint.rag.embed import Embedder

Mode = Literal["hybrid", "vector", "keyword"]
RRF_K = 60  # the usual constant from the reciprocal rank fusion paper
POOL = 30
_PAST = re.compile(
    r"\b(?:before|previous(?:ly)?|old|older|earlier|used to|history|last year|originally|changed?)\b",
    re.I,
)


def fuse(rankings: list[list[int]]) -> list[int]:
    """Reciprocal rank fusion: a passage near the top of either list does well."""
    score: dict[int, float] = {}
    for ranking in rankings:
        for place, item in enumerate(ranking, 1):
            score[item] = score.get(item, 0.0) + 1 / (RRF_K + place)
    return sorted(score, key=lambda i: (-score[i], i))


class HybridRetriever(BaseRetriever):
    """Vector and keyword search over emails and terms. Old terms appear only if asked about."""

    store: Any
    embedder: Any
    mode: Mode = "hybrid"
    k: int = 5

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        return [_document(r) for r in search(self.store, self.embedder, query, self.k, self.mode)]


def _vector(store: Store, embedder: Embedder, query: str, old: bool) -> list[int]:
    [vector] = embedder.embed([query])
    found = store.rows(
        "SELECT id FROM chunks WHERE current OR %s ORDER BY embedding <=> %s, id LIMIT %s",
        old,
        vector,
        POOL,
    )
    return [r["id"] for r in found]


def _keyword(store: Store, query: str, old: bool) -> list[int]:
    """Any word may match; passages with more and rarer matches come first."""
    found = store.rows(
        """WITH q AS (SELECT replace(plainto_tsquery('english', %s)::text, '&', '|')::tsquery AS q)
           SELECT id FROM chunks, q WHERE words @@ q AND (current OR %s)
           ORDER BY ts_rank_cd(words, q, 1) DESC, id LIMIT %s""",
        query, old, POOL,
    )  # fmt: skip
    return [r["id"] for r in found]


def search(
    store: Store, embedder: Embedder, query: str, k: int = 5, mode: Mode = "hybrid"
) -> list[Row]:
    old = bool(_PAST.search(query))
    rankings = []
    if mode != "keyword":
        rankings.append(_vector(store, embedder, query, old))
    if mode != "vector":
        rankings.append(_keyword(store, query, old))
    best = fuse(rankings)[:k]
    rows = store.rows(
        """SELECT c.id, c.source_kind, c.message_id, c.snapshot_id, c.title, c.provider, c.day, c.current, c.body,
                  t.url FROM chunks c LEFT JOIN terms_snapshots t ON t.id = c.snapshot_id WHERE c.id = ANY(%s)""",
        best,
    )
    by_id = {r["id"]: r for r in rows}
    return [by_id[i] for i in best]


def _document(row: Row) -> Document:
    return Document(
        page_content=row["body"], metadata={k: v for k, v in row.items() if k != "body"}
    )
