"""One narrow interface to every model: a prompt goes in, a validated Pydantic object comes out.

No model in this project is ever given tools. The worst a manipulated model can do is return wrong
field values, and those are checked against the email afterwards.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Protocol, TypeVar

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

# US dollars per million tokens (input, output), first-party prices checked December 2026.
PRICES: dict[str, tuple[float, float]] = {
    "claude-opus-5-6": (4.0, 20.0),
    "claude-sonnet-5-6": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}


class ModelError(Exception):
    """The model answered, but not usefully. Callers must treat the result as unknown."""


class ModelUnavailable(Exception):
    """The model could not be reached. Callers must leave the work for later, not call it unknown."""


@dataclass(frozen=True)
class Usage:
    task: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0

    @property
    def cost_usd(self) -> float:
        price_in, price_out = PRICES.get(self.model, (0.0, 0.0))
        return (self.input_tokens * price_in + self.output_tokens * price_out) / 1_000_000


@dataclass
class Meter:
    """Collects usage for one message and stops runaway spending.

    A tool call is anything that leaves this process: asking a model or fetching a terms page.
    """

    max_calls: int = 6
    max_tokens: int = 40_000
    max_seconds: float = 600.0
    calls: list[Usage] = field(default_factory=list)
    fetches: int = 0

    def add(self, usage: Usage) -> None:
        self.calls.append(usage)

    @property
    def tokens(self) -> int:
        return sum(u.input_tokens + u.output_tokens for u in self.calls)

    @property
    def seconds(self) -> float:
        return sum(u.seconds for u in self.calls)

    @property
    def tool_calls(self) -> int:
        return len(self.calls) + self.fetches

    def check(self) -> None:
        if self.tool_calls >= self.max_calls:
            raise ModelError(f"tool call limit reached ({self.max_calls})")
        if self.tokens >= self.max_tokens:
            raise ModelError(f"token budget reached ({self.tokens} of {self.max_tokens})")
        if self.seconds >= self.max_seconds:
            raise ModelError(f"time budget reached ({self.seconds:.0f} s)")


class Model(Protocol):
    """Anything that can answer a prompt with a validated object."""

    @property
    def name(self) -> str: ...

    def ask(self, task: str, system: str, user: str, schema: type[T]) -> tuple[T, Usage]: ...


class ChatModel:
    """A LangChain chat model with schema-constrained output."""

    def __init__(self, chat: BaseChatModel, name: str) -> None:
        self._chat = chat
        self._name = name

    @property
    def name(self) -> str:
        return self._name

    def ask(self, task: str, system: str, user: str, schema: type[T]) -> tuple[T, Usage]:
        runnable = self._chat.with_structured_output(schema, method="json_schema", include_raw=True)
        problem = "no answer"
        tokens_in = tokens_out = 0
        started = time.monotonic()
        for attempt in (1, 2):
            try:
                result: Any = runnable.invoke([SystemMessage(system), HumanMessage(user)])
            except Exception as exc:  # provider errors have no common base class
                raise ModelUnavailable(
                    f"{self._name} is not answering ({type(exc).__name__})"
                ) from exc
            raw = result["raw"]
            meta = raw.usage_metadata or {}
            tokens_in += meta.get("input_tokens", 0)
            tokens_out += meta.get("output_tokens", 0)
            stop = raw.response_metadata.get("stop_reason") or raw.response_metadata.get(
                "done_reason"
            )
            if stop == "refusal":
                raise ModelError(f"{self._name} declined to answer")
            parsed = result["parsed"]
            if isinstance(parsed, schema):
                seconds = time.monotonic() - started
                return parsed, Usage(task, self._name, tokens_in, tokens_out, seconds)
            problem = f"reply did not match the schema (stopped with {stop!r})"
            log.warning("%s attempt %d: %s", task, attempt, problem)
        raise ModelError(problem)
