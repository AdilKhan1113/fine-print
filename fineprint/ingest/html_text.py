"""Turn HTML email into plain text without executing, fetching or rendering anything.

Links become ``text [n]`` with the address kept in a side list, so the text stays short and no link
is clickable. Data tables become ``a | b`` rows. Text the sender hid from the reader is collected
separately: it is a favourite place for prompt injection.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from bs4 import BeautifulSoup, Tag
from bs4.element import Comment, NavigableString

from fineprint.ingest.models import Link

_SKIP = {"script", "style", "head", "title", "meta", "link", "noscript", "template", "svg", "object",
         "iframe", "form", "button", "input"}  # fmt: skip
_BLOCK = {"p", "div", "section", "article", "header", "footer", "h1", "h2", "h3", "h4", "h5", "h6",
          "ul", "ol", "blockquote", "center", "table", "tbody", "thead", "pre", "hr"}  # fmt: skip
_HIDDEN_STYLE = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?![.\d])|opacity\s*:\s*0(?![.\d])"
    r"|mso-hide\s*:\s*all",
    re.I,
)


@dataclass
class HtmlText:
    text: str
    links: list[Link]
    hidden: str


@dataclass
class _Walker:
    links: list[Link] = field(default_factory=list)
    hidden: list[str] = field(default_factory=list)

    def children(self, node: Tag) -> str:
        return "".join(self.walk(c) for c in node.children)

    def walk(self, node: object) -> str:
        if isinstance(node, Comment):
            self.hidden.append(str(node))
            return ""
        if isinstance(node, NavigableString):
            return re.sub(r"\s+", " ", str(node))
        if not isinstance(node, Tag) or node.name in _SKIP:
            return ""
        if self._is_hidden(node):
            self.hidden.append(node.get_text(" ", strip=True))
            return ""
        match node.name:
            case "br":
                return "\n"
            case "img":
                return self._image(node)
            case "a":
                return self._link(node)
            case "li":
                return f"\n- {self.children(node).strip()}\n"
            case "tr":
                return self._row(node)
            case name if name in _BLOCK:
                return f"\n\n{self.children(node)}\n\n"
            case _:
                return self.children(node)

    @staticmethod
    def _is_hidden(node: Tag) -> bool:
        style = str(node.get("style") or "")
        return node.has_attr("hidden") or bool(_HIDDEN_STYLE.search(style))

    @staticmethod
    def _image(node: Tag) -> str:
        # Tracking pixels are dropped. Alt text is kept because banners often carry the message.
        if str(node.get("width")) in {"0", "1"} or str(node.get("height")) in {"0", "1"}:
            return ""
        return str(node.get("alt") or "").strip()

    def _link(self, node: Tag) -> str:
        text = self.children(node).strip()
        url = str(node.get("href") or "").strip()
        if not text or not re.match(r"https?://", url, re.I):
            return text
        self.links.append(Link(text=text, url=url))
        return f"{text} [{len(self.links)}]"

    def _row(self, node: Tag) -> str:
        cells = [c for c in node.children if isinstance(c, Tag) and c.name in {"td", "th"}]
        layout = any(c.find(["table", "p", "div", "ul", "ol"]) for c in cells)
        texts = [self.children(c).strip() for c in cells]
        texts = [t for t in texts if t]
        return "\n" + ("\n\n" if layout else " | ").join(texts)


def tidy(text: str) -> str:
    """Normalise whitespace so offsets are stable."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    text = re.sub("[\u200b-\u200d\u2060\ufeff\u00ad\u034f]", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def html_to_text(source: str) -> HtmlText:
    soup = BeautifulSoup(source, "html.parser")
    walker = _Walker()
    text = tidy("".join(walker.walk(c) for c in soup.children))
    return HtmlText(text, walker.links, tidy("\n".join(walker.hidden)))
