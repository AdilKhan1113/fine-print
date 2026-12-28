"""``fineprint eval``: run, score, write."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

from fineprint.eval.gold import load_gold
from fineprint.eval.report import render, spot_sheet, summary
from fineprint.eval.run import RunResult, retrieval, run
from fineprint.llm.base import Model
from fineprint.llm.factory import build_model
from fineprint.llm.replay import RecordingModel, ReplayModel
from fineprint.settings import DEMO_NOW, ROOT, Settings

# What was running when the answers were recorded. Times mean nothing without it.
SETUP = {
    "qwen3.5-4b": (
        "It is a 4-billion-parameter model that ran on a 4-core cloud computer without a graphics card (Ollama 0.40.26, "
        "4-bit weights, layer `sha256:00fe7986ff5f`). Other programs were running for part of the time, so these times are on the high side. A graphics card would make it much faster."
    )
}


def _record(settings: Settings, choice: str, path: Path) -> RecordingModel:
    return RecordingModel(build_model(settings.model_copy(update={"model": choice})), path)


def evaluate(
    settings: Settings, *, full: bool, say: Callable[[str], None], docs: Path = ROOT / "docs"
) -> Path:
    settings = settings.model_copy(update={"demo_now": DEMO_NOW, "timezone": "Asia/Dubai"})
    gold = load_gold(settings.data_dir / "demo")

    local_path = settings.recordings / f"{settings.recording}.jsonl"
    local: Model = _record(settings, "ollama", local_path) if full else ReplayModel(local_path)
    result = run(settings, local, gold, lambda text: say(f"{local.name}: {text}"))

    hosted_path = settings.recordings / f"{settings.anthropic_model}.jsonl"
    hosted: Model | None = None
    if full and os.environ.get("ANTHROPIC_API_KEY"):
        hosted = _record(settings, "anthropic", hosted_path)
    elif hosted_path.exists():
        hosted = ReplayModel(hosted_path)
    other: RunResult | None = None
    if hosted is not None:
        name = hosted.name
        other = run(settings, hosted, gold, lambda text: say(f"{name}: {text}"))

    for model in (local, hosted):
        if isinstance(model, RecordingModel):
            model.prune()

    ranks = retrieval(settings, local, gold, lambda text: say(f"search: {text}"))
    checked = spot_sheet(result, docs / "spot-check.csv")
    page = render(
        gold,
        result,
        [(settings.anthropic_model, other)],
        ranks,
        checked,
        SETUP.get(settings.recording, ""),
    )
    out = docs / "RESULTS.md"
    out.write_text(page, encoding="utf-8")
    _into_readme(docs.parent / "README.md", summary(gold, result, ranks))
    return out


def _into_readme(readme: Path, short: str) -> None:
    """Keep the table in the README the same as the measured one."""
    if not readme.exists():
        return
    before, start, rest = readme.read_text(encoding="utf-8").partition("<!-- results:start -->")
    _, end, after = rest.partition("<!-- results:end -->")
    if start and end:
        readme.write_text(f"{before}{start}\n{short}\n{end}{after}", encoding="utf-8")
