"""Wire the parts together from the settings."""

from __future__ import annotations

from dataclasses import dataclass

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool

from fineprint.agent.graph import Deps
from fineprint.agent.perform import Connections, Performer
from fineprint.agent.runner import Assistant
from fineprint.db.store import Store
from fineprint.llm.base import Model
from fineprint.llm.factory import build_model
from fineprint.rag.embed import Embedder, build_embedder
from fineprint.settings import Settings
from fineprint.terms.fetch import DemoFetcher, Fetcher, FetchError, HttpFetcher


class RoutingFetcher:
    """Demo terms come from disk. Everything else is fetched, once, from the sender's own site."""

    def __init__(self, demo: Fetcher, web: Fetcher) -> None:
        self._demo = demo
        self._web = web

    def fetch(self, url: str, sender_domain: str) -> str:
        if not sender_domain.endswith(".example"):  # reserved for documentation, never a real site
            return self._web.fetch(url, sender_domain)
        return self._demo.fetch(url, sender_domain)


class NoWeb:
    def fetch(self, url: str, sender_domain: str) -> str:
        raise FetchError("fetching terms is switched off in Settings")


def build_fetcher(settings: Settings, allow_web: bool) -> Fetcher:
    demo = DemoFetcher(settings.data_dir / "demo" / "terms")
    return RoutingFetcher(demo, HttpFetcher() if allow_web else NoWeb())


@dataclass
class App:
    settings: Settings
    store: Store
    embedder: Embedder
    checkpoints: ConnectionPool[psycopg.Connection[DictRow]]
    assistant: Assistant

    @property
    def model(self) -> Model:
        return self.assistant.deps.model

    def close(self) -> None:
        self.checkpoints.close()
        self.store.close()


def build_app(
    settings: Settings, *, schema: str = "fineprint", model: Model | None = None,
    embedder: Embedder | None = None, google: Connections | None = None,
) -> App:  # fmt: skip
    store = Store(settings.database_url, schema)
    pool: ConnectionPool[psycopg.Connection[DictRow]] = ConnectionPool(
        settings.database_url,
        min_size=1,
        max_size=4,
        open=True,
        kwargs={
            "row_factory": dict_row,
            "autocommit": True,
            "prepare_threshold": 0,
            "options": f"-c search_path={schema},public",
        },
    )
    saver = PostgresSaver(pool)
    saver.setup()
    if model is None:
        chosen = store.preference("model", settings.model)
        model = build_model(settings.model_copy(update={"model": chosen}))
    embedder = embedder or build_embedder(settings.embedding, settings.models_dir)
    deps = Deps(
        store=store,
        model=model,
        fetcher=build_fetcher(settings, bool(store.preference("fetch_terms", True))),
        performer=Performer(store, settings.var_dir / schema, settings.zone, settings.now, google),
        now=settings.now,
        zone=settings.zone,
        max_calls=settings.max_tool_calls,
        max_tokens=settings.max_tokens_per_message,
        max_seconds=settings.message_timeout_seconds,
    )
    return App(settings, store, embedder, pool, Assistant(deps, saver, embedder))
