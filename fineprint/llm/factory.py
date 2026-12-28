"""Build the model the settings ask for."""

from __future__ import annotations

from fineprint.llm.base import ChatModel, Model
from fineprint.llm.replay import ReplayModel
from fineprint.settings import Settings


def build_model(settings: Settings) -> Model:
    if settings.model == "replay":
        return ReplayModel(settings.recordings / f"{settings.recording}.jsonl")
    if settings.model == "ollama":
        from langchain_ollama import ChatOllama

        chat = ChatOllama(
            model=settings.ollama_model,
            base_url=settings.ollama_url,
            temperature=0,
            seed=7,
            num_ctx=8192,
            num_predict=1500,
            reasoning=False,
            num_thread=settings.ollama_threads,
        )
        return ChatModel(chat, settings.ollama_model)
    from langchain_anthropic import ChatAnthropic

    hosted = ChatAnthropic(
        model=settings.anthropic_model,
        max_tokens=8000,
        reasoning_effort=settings.anthropic_effort,
        timeout=120,
        max_retries=2,
    )
    return ChatModel(hosted, settings.anthropic_model)
