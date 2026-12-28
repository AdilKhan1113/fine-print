"""Raw email bytes to :class:`Message`."""

from __future__ import annotations

import hashlib
import mailbox
import re
from collections.abc import Iterator
from datetime import UTC, datetime
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

from fineprint.ingest.html_text import html_to_text, tidy
from fineprint.ingest.models import Attachment, Link, Message, Origin, Source
from fineprint.safety.redact import mask_accounts

_FORWARD = re.compile(
    r"^(?:-{2,}\s*Forwarded message\s*-{2,}|Begin forwarded message:|-{3,}\s*Original Message\s*-{3,})"
    r"\s*\n(?P<head>(?:[ \t]*\w[\w ]*:.*\n?)+)",
    re.M | re.I,
)
_URL = re.compile(r"https?://[^\s<>\"')\]]+")


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        when = parsedate_to_datetime(value)
    except (ValueError, TypeError):
        return None
    return (when if when.tzinfo else when.replace(tzinfo=UTC)).astimezone(UTC)


def _forward_date(value: str, fallback: datetime) -> datetime | None:
    cleaned = re.sub(r"\s+at\s+|,\s*", " ", value).strip()
    for fmt in (
        "%d %b %Y %H:%M", "%a %d %b %Y %H:%M", "%a %b %d %Y %I:%M %p", "%a %b %d %Y %H:%M",
        "%d %B %Y %H:%M", "%d %B %Y %H:%M:%S", "%B %d %Y %I:%M %p",
    ):  # fmt: skip
        try:
            # Forwarded headers rarely carry a zone. Assume the reader's.
            return datetime.strptime(cleaned, fmt).replace(tzinfo=fallback.tzinfo).astimezone(UTC)
        except ValueError:
            continue
    return _parse_date(value)


def find_origin(body: str, sent_local: datetime) -> Origin | None:
    """Read the innermost forwarded header, which names the company that wrote the notice."""
    matches = list(_FORWARD.finditer(body))
    if not matches:
        return None
    head: dict[str, str] = {}
    for line in matches[-1].group("head").splitlines():
        key, _, value = line.partition(":")
        head[key.strip().lower()] = value.strip()
    name, addr = parseaddr(head.get("from", ""))
    if "@" not in addr:
        return None
    when = _forward_date(head.get("date") or head.get("sent") or "", sent_local)
    return Origin(name=name or addr, email=addr.lower(), sent_at=when)


def _text(part: EmailMessage) -> str:
    try:
        return str(part.get_content())
    except (LookupError, UnicodeDecodeError):  # unknown or wrong charset
        payload = part.get_payload(decode=True)
        return payload.decode("utf-8", "replace") if isinstance(payload, bytes) else ""


def normalise(msg: EmailMessage, source: Source) -> Message:
    name, addr = parseaddr(str(msg.get("From", "")))
    date_header = str(msg.get("Date", ""))
    sent = _parse_date(date_header) or datetime.fromtimestamp(0, UTC)
    subject = tidy(str(msg.get("Subject", "")))

    links: list[Link] = []
    hidden = ""
    html = msg.get_body(preferencelist=("html",))
    plain = msg.get_body(preferencelist=("plain",))
    body = tidy(_text(plain)) if isinstance(plain, EmailMessage) else ""
    if isinstance(html, EmailMessage):
        converted = html_to_text(_text(html))
        links, hidden = converted.links, converted.hidden
        # Prefer HTML: it is what the person saw. Some senders put a stub in the plain part.
        body = converted.text or body
    if not links:
        links = [Link(text=u, url=u) for u in dict.fromkeys(_URL.findall(body))]
    body = re.sub(r"^>(>*From )", r"\1", body, flags=re.M)

    attachments = [
        Attachment(
            name=part.get_filename() or "attachment",
            content_type=part.get_content_type(),
            size=len(part.get_payload(decode=True) or b""),
        )
        for part in msg.iter_attachments()
        if isinstance(part, EmailMessage)
    ]
    message_id = str(msg.get("Message-ID", "")).strip()
    if not message_id:
        digest = hashlib.sha256(f"{addr}|{date_header}|{subject}|{body}".encode()).hexdigest()
        message_id = f"<sha256-{digest[:32]}@local>"
    references = re.findall(
        r"<[^<>\s]+>", f"{msg.get('References', '')} {msg.get('In-Reply-To', '')}"
    )
    try:
        local = parsedate_to_datetime(date_header)
        local = local if local.tzinfo else local.replace(tzinfo=UTC)
    except (ValueError, TypeError):
        local = sent
    return Message(
        id=message_id,
        thread_id=references[0] if references else message_id,
        sender_name=name or addr,
        sender_email=addr.lower(),
        sent_at=sent,
        subject=mask_accounts(subject),
        body=mask_accounts(body),
        links=links,
        attachments=attachments,
        locale=str(msg.get("Content-Language", "")).split(",")[0].strip() or None,
        hidden_text=mask_accounts(hidden),
        forwarded_from=find_origin(body, local),
        source=source,
    )


def from_bytes(raw: bytes, source: Source) -> Message:
    parsed = message_from_bytes(raw, policy=policy.default)
    return normalise(parsed, source)


def read_file(path: Path, source: Source = "file") -> Iterator[Message]:
    """Read an ``.mbox`` or ``.eml`` file."""
    if path.suffix.lower() == ".eml":
        yield from_bytes(path.read_bytes(), source)
        return
    box = mailbox.mbox(path, create=False)
    try:
        for key in box.keys():  # noqa: SIM118 - mailbox iteration parses eagerly
            yield from_bytes(box.get_bytes(key), source)
    finally:
        box.close()


def dedupe(messages: Iterator[Message]) -> tuple[list[Message], int]:
    """Keep the first copy of each Message-ID. Returns the messages and how many were dropped."""
    seen: dict[str, Message] = {}
    dropped = 0
    for m in messages:
        if m.id in seen:
            dropped += 1
        else:
            seen[m.id] = m
    return list(seen.values()), dropped
