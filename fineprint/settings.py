"""Configuration from environment variables (prefix ``FINEPRINT_``) or a local ``.env`` file."""

from __future__ import annotations

from datetime import UTC, date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic_settings import BaseSettings, SettingsConfigDict

ModelChoice = Literal["replay", "ollama", "anthropic"]
ROOT = Path(__file__).resolve().parent.parent
DEMO_NOW = datetime.fromisoformat("2027-02-19T08:00+04:00")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FINEPRINT_", env_file=".env", extra="ignore")

    database_url: str = "postgresql://fineprint:fineprint@127.0.0.1:5433/fineprint"
    host: str = "127.0.0.1"
    port: int = 8000
    in_container: bool = False  # set by the Dockerfile; the published port is still 127.0.0.1 only
    data_dir: Path = ROOT / "data"
    var_dir: Path = ROOT / "var"
    web_dir: Path = ROOT / "web" / "dist"

    # Models
    model: ModelChoice = "ollama"
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3.5:4b"
    ollama_threads: int | None = None  # let Ollama decide
    anthropic_model: str = "claude-opus-5-6"
    anthropic_effort: Literal["low", "medium", "high"] = "low"
    recordings: Path = ROOT / "data" / "recordings"
    recording: str = "qwen3.5-4b"
    embedding: Literal["minilm", "hash"] = "minilm"
    models_dir: Path = ROOT / "models"

    # The demo pins "today" so its deadlines stay in the future.
    demo_now: datetime | None = None
    timezone: str = "Asia/Dubai"

    # Limits for one message
    max_tool_calls: int = 6
    max_tokens_per_message: int = 40_000
    message_timeout_seconds: float = 600.0

    # Gmail and Calendar (optional)
    google_client_file: Path | None = None
    key_file: Path | None = None

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    def now(self) -> datetime:
        return self.demo_now.astimezone(UTC) if self.demo_now else datetime.now(UTC)

    def for_demo(self) -> Settings:
        """The synthetic mailbox, with the date fixed and recorded answers unless a model was chosen."""
        chosen = {} if "model" in self.model_fields_set else {"model": "replay"}
        return self.model_copy(update={"demo_now": self.demo_now or DEMO_NOW, **chosen})

    def today(self) -> date:
        return self.now().astimezone(self.zone).date()


@lru_cache
def get_settings() -> Settings:
    return Settings()
