"""Terms pages as numbered sections."""

from __future__ import annotations

import hashlib
import re

from bs4 import BeautifulSoup, Tag
from pydantic import BaseModel

_NUMBER = re.compile(
    r"^\s*(?:(?:section|clause|article)\s+)?(\d{1,2}(?:\.\d{1,2})*|[A-Z])[.):]?\s+(?=\S)", re.I
)
_NUMBERED_LINE = re.compile(r"^\s*(\d{1,2})[.)]\s+([A-Z][^.!?]{2,70})$")
_NOISE = (
    "script",
    "style",
    "nav",
    "footer",
    "header",
    "noscript",
    "template",
    "form",
    "svg",
    "iframe",
)
_HEADINGS = ("h2", "h3", "h4")


class Section(BaseModel):
    title: str
    text: str
    number: str | None = None


class TermsDocument(BaseModel):
    title: str
    url: str = ""
    sections: list[Section]

    @property
    def sha256(self) -> str:
        """Identifies the wording. Layout, styling and section numbers do not count."""
        plain = "\n".join(f"{s.title}\n{s.text}" for s in self.sections)
        return hashlib.sha256(re.sub(r"\s+", " ", plain).encode()).hexdigest()


def _heading(raw: str) -> tuple[str | None, str]:
    text = re.sub(r"\s+", " ", raw).strip()
    m = _NUMBER.match(text)
    if m and (m[1][0].isdigit() or text[len(m[1]) : len(m[1]) + 1] in ".):"):
        return m[1], text[m.end() :].strip()
    return None, text


def parse_html(markup: str, url: str = "") -> TermsDocument:
    """Split a terms page into sections by its headings, or by numbered lines when it has none."""
    soup = BeautifulSoup(markup, "html.parser")
    for tag in soup(_NOISE):
        tag.decompose()
    h1 = soup.find("h1") or soup.find("title")
    title = h1.get_text(" ", strip=True) if h1 else "Terms"
    body = soup.body or soup
    if not body.find(_HEADINGS):
        if isinstance(h1, Tag):
            h1.decompose()
        return parse_text(body.get_text("\n", strip=True), title, url)

    sections: list[Section] = []
    texts: list[list[str]] = []
    for node in body.find_all([*_HEADINGS, "p", "li", "td", "th", "dd", "dt", "blockquote", "pre"]):
        text = re.sub(r"\s+", " ", node.get_text(" ")).strip()
        if node.name in _HEADINGS:
            number, name = _heading(text)
            sections.append(Section(title=name, text="", number=number))
            texts.append([])
        elif sections and text and not node.find(["p", "li", "td", "blockquote", "pre"]):
            texts[-1].append(text)
    for section, parts in zip(sections, texts, strict=True):
        section.text = "\n".join(parts)
    return TermsDocument(title=title, url=url, sections=[s for s in sections if s.text or s.title])


def parse_text(text: str, title: str = "Terms", url: str = "") -> TermsDocument:
    """Plain text: a short line like ``4. Cancelling`` starts a section."""
    sections: list[Section] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        if m := _NUMBERED_LINE.match(line):
            sections.append(Section(title=m[2].strip(), text="", number=m[1]))
        elif sections:
            sections[-1].text = f"{sections[-1].text}\n{line.strip()}".strip()
        else:
            sections.append(Section(title=title, text=line.strip()))
    return TermsDocument(title=title, url=url, sections=sections)
