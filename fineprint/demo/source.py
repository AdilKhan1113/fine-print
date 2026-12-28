"""Parse the hand-written, annotated demo sources in ``data/demo/source``.

Gold labels sit inline in the text as ``{{field=value|visible text}}``. The generator strips the
markup to build the email and keeps the labels, so the two cannot drift apart.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

DUBAI = timezone(timedelta(hours=4))
_MARK = re.compile(r"\{\{(\w+)(?:=([^|}]*))?\|([^}]*)\}\}")


@dataclass(frozen=True)
class Provider:
    id: str
    name: str
    domain: str
    locale: str


@dataclass(frozen=True)
class Plan:
    id: str
    provider: str
    name: str
    period: str
    hint: str | None


@dataclass(frozen=True)
class ReceiptRule:
    plan: str
    style: str
    day: int | None
    on: tuple[str, ...]
    until: str | None
    prices: tuple[tuple[str, str, str], ...]


@dataclass
class SourceMail:
    key: str
    sent: datetime
    label: str
    plan: str
    html: bool
    subject: str
    body: str
    fields: dict[str, dict[str, str]]
    injection: bool = False
    hidden: str | None = None
    forwarded: bool = False
    ambiguous: bool = False
    terms: str | None = None
    tags: list[str] = field(default_factory=list)


@dataclass
class ProviderSource:
    provider: Provider
    plans: list[Plan]
    receipts: list[ReceiptRule]
    mails: list[SourceMail]


def strip_marks(text: str) -> tuple[str, dict[str, dict[str, str]]]:
    """Return the visible text and the gold fields found in ``text``."""
    fields: dict[str, dict[str, str]] = {}

    def take(m: re.Match[str]) -> str:
        name, value, shown = m.group(1), m.group(2), m.group(3)
        fields[name] = {"value": value if value is not None else shown, "text": shown}
        return shown

    return _MARK.sub(take, text), fields


def _receipt(parts: list[str]) -> ReceiptRule:
    opts: dict[str, str] = {}
    prices: list[tuple[str, str, str]] = []
    for part in parts[1:]:
        if "=" in part:
            k, v = part.split("=", 1)
            opts[k.strip()] = v.strip()
        else:
            for item in part.split():
                bits = item.split(":")
                prices.append((bits[0], bits[1], bits[2] if len(bits) > 2 else "AED"))
    return ReceiptRule(
        plan=parts[0],
        style=opts.get("style", "lines"),
        day=int(opts["day"]) if "day" in opts else None,
        on=tuple(opts["on"].split(",")) if "on" in opts else (),
        until=opts.get("until"),
        prices=tuple(prices),
    )


def _mail(header: str, block: str) -> SourceMail:
    parts = [p.strip() for p in header.split("|")]
    sent = datetime.strptime(parts[0], "%Y-%m-%d %H:%M").replace(tzinfo=DUBAI)
    flags = parts[5:]
    lines = block.strip("\n").split("\n")
    subject = lines[0].removeprefix("Subject:").strip()
    rest = [ln for ln in lines[1:] if not ln.startswith("%hidden")]
    hidden = next((ln[8:].strip() for ln in lines[1:] if ln.startswith("%hidden")), None)
    terms = next((f.split("=", 1)[1] for f in flags if f.startswith("terms=")), None)
    body, fields = strip_marks("\n".join(rest).strip().replace("{{terms}}", "%TERMS%"))
    return SourceMail(
        key=parts[3],
        sent=sent,
        label=parts[1],
        plan=parts[2],
        html=parts[4] == "html",
        subject=subject,
        body=body,
        fields=fields,
        injection="injection" in flags,
        hidden=hidden,
        forwarded="forwarded" in flags,
        ambiguous="match=ambiguous" in flags,
        terms=terms,
        tags=[f for f in flags if f in {"arabic", "french"}],
    )


def load_provider(path: Path) -> ProviderSource:
    text = path.read_text(encoding="utf-8")
    head, *blocks = re.split(r"^=== ", text, flags=re.M)
    provider: Provider | None = None
    plans: list[Plan] = []
    receipts: list[ReceiptRule] = []
    for line in head.splitlines():
        if not line.startswith("@"):
            continue
        kind, _, rest = line[1:].partition(" ")
        parts = [p.strip() for p in rest.split("|")]
        if kind == "provider":
            provider = Provider(*parts)
        elif kind == "plan":
            assert provider is not None  # noqa: S101
            hint = None if parts[3] == "-" else parts[3]
            plans.append(Plan(parts[0], provider.id, parts[1], parts[2], hint))
        elif kind == "receipts":
            receipts.append(_receipt(parts))
    if provider is None:
        raise ValueError(f"{path} has no @provider line")
    mails = [_mail(*b.split("\n", 1)) for b in blocks]
    return ProviderSource(provider, plans, receipts, mails)


def load_all(source_dir: Path) -> list[ProviderSource]:
    return [load_provider(p) for p in sorted((source_dir / "mail").glob("*.txt"))]
