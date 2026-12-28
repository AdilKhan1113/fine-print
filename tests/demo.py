"""The whole demo mailbox processed once with the gold model, shared by many tests."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

from fineprint.app import App
from fineprint.db.store import Store

DEMO_NOW = "2027-02-19T08:00+04:00"


@dataclass
class DemoRun:
    app: App
    out: Path

    @property
    def store(self) -> Store:
        return self.app.store

    @property
    def today(self) -> date:
        return self.app.settings.today()
