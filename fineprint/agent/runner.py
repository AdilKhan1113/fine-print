"""Drives the graph: works through new mail, and passes the user's answers to paused runs."""

from __future__ import annotations

import logging
import threading
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command

from fineprint.agent.graph import Deps, Graph, build_graph
from fineprint.agent.state import Decision, State
from fineprint.extract.verify import Claim, Claims
from fineprint.llm.base import ModelUnavailable
from fineprint.plans.registry import NOT_LISTED
from fineprint.rag.index import index_message, index_snapshot

log = logging.getLogger(__name__)


GIVE_UP_AFTER = 3


class NothingToAnswer(LookupError):
    """The change has no open question: it was already answered, or never existed."""


class Assistant:
    def __init__(
        self, deps: Deps, checkpointer: BaseCheckpointSaver[Any], embedder: Any = None
    ) -> None:
        self.deps = deps
        self.graph: Graph = build_graph(deps, checkpointer)
        self._embedder = embedder
        self._work = threading.Lock()
        self._stop = threading.Event()
        self.problem: str | None = None
        self._answers: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    @staticmethod
    def _config(message_id: str) -> RunnableConfig:
        return {"configurable": {"thread_id": message_id}, "recursion_limit": 60}

    def state(self, message_id: str) -> State:
        """Everything each step produced for one message."""
        return cast(State, self.graph.get_state(self._config(message_id)).values)

    @staticmethod
    def claims(state: State) -> Claims:
        """What the model said, before the verifier."""
        return {n: [Claim(v, at) for v, at in found] for n, found in state["claims"].items()}

    def process(self, message_id: str) -> None:
        """Run one message until it finishes or needs the user."""
        self.graph.invoke({"message_id": message_id}, self._config(message_id))
        values = self.state(message_id)
        self.deps.store.finish_message(message_id, self.deps.meter(values), self.deps.now())
        self._index(message_id, values)

    def _index(self, message_id: str, values: State) -> None:
        if self._embedder is None:
            return
        index_message(self.deps.store, self._embedder, message_id)
        snapshot = (values.get("terms") or {}).get("snapshot_id")
        if snapshot is not None:
            index_snapshot(self.deps.store, self._embedder, snapshot)

    def process_new(self, progress: Callable[[int, int], None] | None = None) -> Counter[str]:
        """Work through unprocessed mail, oldest first. One bad message never stops the rest.

        When the model cannot be reached, mail stays unprocessed for next time. After three such
        messages in a row there is no point in trying the others now.
        """
        done: Counter[str] = Counter()
        with self._work:
            self._stop.clear()
            self.problem = None
            unreachable = 0
            todo = self.deps.store.unprocessed()
            for n, message_id in enumerate(todo, 1):
                if self._stop.is_set():
                    break
                try:
                    self.process(message_id)
                    done["processed"] += 1
                    unreachable = 0
                except ModelUnavailable as exc:
                    self.problem = str(exc)
                    unreachable += 1
                    if unreachable == GIVE_UP_AFTER:
                        done["failed"] += len(todo) - n + 1
                        log.warning("stopped: %s", exc)
                        break
                    done["failed"] += 1
                except Exception:
                    log.exception("could not process a message")
                    done["failed"] += 1
                if progress:
                    progress(n, len(todo))
        return done

    def stop(self) -> None:
        """Finish the current message, then stop. The rest stays unprocessed."""
        self._stop.set()

    def answer(self, change_id: int, decision: Decision) -> None:
        """Resume the paused run behind a change with the user's answer."""
        change = self.deps.store.change(change_id)
        if change is None:
            raise NothingToAnswer(f"no change {change_id}")
        config = self._config(change["message_id"])
        with self._answering(change["message_id"]):
            waiting = self.graph.get_state(config).interrupts
            if not waiting:
                raise NothingToAnswer("this was already answered")
            open_items = waiting[0].value
            if decision.action_id is not None and decision.action_id not in open_items["actions"]:
                raise NothingToAnswer("this action was already decided")
            choices = [*open_items["which_plan"], NOT_LISTED] if open_items["which_plan"] else []
            if decision.plan_id is not None and decision.plan_id not in choices:
                raise NothingToAnswer("that plan is not one of the choices")
            self.graph.invoke(Command(resume=decision.model_dump()), config)

    @contextmanager
    def _answering(self, message_id: str) -> Iterator[None]:
        """Two quick clicks on the same change are handled one after the other."""
        with self._guard:
            lock = self._answers.setdefault(message_id, threading.Lock())
        with lock:
            yield
