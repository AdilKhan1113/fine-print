"""Build dated terms versions and their gold changes from ``data/demo/source/terms``."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class GoldChange:
    kind: str  # added, removed, changed, section_added, title_changed, moved
    substantive: bool
    category: str | None
    section: str
    old: str | None
    new: str | None


@dataclass
class TermsVersion:
    version: str
    title: str
    sections: list[tuple[str, str]]
    previous: str | None = None
    changes: list[GoldChange] = field(default_factory=list)

    def to_html(self) -> str:
        parts = [
            "<!DOCTYPE html>",
            "<!-- SYNTHETIC DEMO DATA: a fictional company. Not real terms. -->",
            f'<html lang="en"><head><meta charset="utf-8"><title>{html.escape(self.title)}</title>',
            "<style>body{font-family:sans-serif}</style></head><body>",
            "<nav><a href='/'>Home</a> <a href='/help'>Help</a></nav>",
            f"<h1>{html.escape(self.title)}</h1>",
            f"<p>Version dated {self.version}</p>",
        ]
        for i, (title, text) in enumerate(self.sections, 1):
            parts.append(f"<h2>{i}. {html.escape(title)}</h2>")
            parts.append(f"<p>{html.escape(text, quote=False)}</p>")
        parts.append("<footer>Fictional company for the Fine Print demo.</footer></body></html>")
        return "\n".join(parts) + "\n"


def _apply(line: str, sections: list[tuple[str, str]]) -> GoldChange:
    def find(name: str) -> int:
        for i, (title, _) in enumerate(sections):
            if title == name:
                return i
        raise ValueError(f"no section {name!r} for patch {line!r}")

    def swap(name: str, old: str, new: str) -> None:
        i = find(name)
        if old not in sections[i][1]:
            raise ValueError(f"text not found for patch {line!r}")
        text = re.sub(r"\s{2,}", " ", sections[i][1].replace(old, new)).strip()
        sections[i] = (sections[i][0], text)

    if m := re.match(r"(?:S (\w+)|R) @ (.+?) :: (.+?) => (.+)", line):
        category, name, old, new = m.groups()
        swap(name, old, new)
        return GoldChange("changed", category is not None, category, name, old, new)
    if m := re.match(r"\+ S (\w+) after (.+?) :: (.+?) :: (.+)", line):
        category, after, title, text = m.groups()
        sections.insert(find(after) + 1, (title, text))
        return GoldChange("section_added", True, category, title, None, text)
    if m := re.match(r"- S (\w+) @ (.+?) :: (.+)", line):
        category, name, old = m.groups()
        swap(name, old, "")
        return GoldChange("removed", True, category, name, old, None)
    if m := re.match(r"A S (\w+) @ (.+?) :: (.+)", line):
        category, name, new = m.groups()
        i = find(name)
        sections[i] = (name, f"{sections[i][1]} {new}")
        return GoldChange("added", True, category, name, None, new)
    if m := re.match(r"T (.+?) => (.+)", line):
        old, new = m.groups()
        i = find(old)
        sections[i] = (new, sections[i][1])
        return GoldChange("title_changed", False, None, new, old, new)
    if m := re.match(r"M (.+?) after (.+)", line):
        name, after = m.groups()
        item = sections.pop(find(name))
        sections.insert(find(after) + 1, item)
        return GoldChange("moved", False, None, name, None, None)
    raise ValueError(f"cannot read terms patch: {line!r}")


def load_terms(path: Path) -> tuple[str, list[TermsVersion]]:
    provider, title = "", ""
    versions: list[TermsVersion] = []
    sections: list[tuple[str, str]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("@terms "):
            provider, title = (p.strip() for p in line[7:].split("|"))
        elif line.startswith("@version "):
            previous = versions[-1].version if versions else None
            sections = list(versions[-1].sections) if versions else []
            versions.append(TermsVersion(line[9:].strip(), title, sections, previous))
        elif line.startswith("## "):
            sections.append((line[3:], ""))
        elif versions[-1].previous is None:
            name, text = sections[-1]
            sections[-1] = (name, f"{text} {line}".strip())
        else:
            versions[-1].changes.append(_apply(line, sections))
    return provider, versions
