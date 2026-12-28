"""The one internal message shape. Demo, file import and Gmail all produce this."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Source = Literal["demo", "file", "gmail"]


class Link(BaseModel):
    model_config = ConfigDict(frozen=True)

    text: str
    url: str


class Attachment(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    content_type: str
    size: int


class Origin(BaseModel):
    """The original sender of a forwarded message."""

    model_config = ConfigDict(frozen=True)

    name: str
    email: str
    sent_at: datetime | None = None


class Message(BaseModel):
    """A normalised email. Every source span is a pair of offsets into ``body``."""

    id: str
    thread_id: str
    sender_name: str
    sender_email: str
    sent_at: datetime
    subject: str
    body: str
    links: list[Link] = Field(default_factory=list)
    attachments: list[Attachment] = Field(default_factory=list)
    locale: str | None = None
    hidden_text: str = ""
    forwarded_from: Origin | None = None
    source: Source = "file"

    @property
    def origin_name(self) -> str:
        return self.forwarded_from.name if self.forwarded_from else self.sender_name

    @property
    def origin_email(self) -> str:
        return self.forwarded_from.email if self.forwarded_from else self.sender_email

    @property
    def origin_domain(self) -> str:
        return site_of(self.origin_email.rpartition("@")[2])

    @property
    def notice_at(self) -> datetime:
        """When the company sent the notice. Relative deadlines count from here."""
        if self.forwarded_from and self.forwarded_from.sent_at:
            return self.forwarded_from.sent_at
        return self.sent_at


_TWO_PART_SUFFIXES = {
    "co.uk", "org.uk", "ac.uk", "gov.uk", "com.au", "net.au", "co.nz", "co.in", "co.za",
    "com.br", "com.sg", "com.sa", "com.eg", "co.ae", "net.ae", "org.ae", "gov.ae", "com.tr",
}  # fmt: skip


def site_of(host: str) -> str:
    """``mail.news.example`` and ``www.news.example`` both belong to ``news.example``."""
    host = host.lower().strip(".")
    parts = host.split(".")
    keep = 3 if ".".join(parts[-2:]) in _TWO_PART_SUFFIXES else 2
    return ".".join(parts[-keep:])
