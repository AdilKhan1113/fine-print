"""Draft emails, written from verified facts only.

These are templates on purpose. A model could write warmer prose, but it could also invent an account
number or a legal threat, and a draft in the user's name is the last place for that.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from email.message import EmailMessage

from fineprint.actions.models import Draft
from fineprint.extract.models import Extraction
from fineprint.ingest.models import Message, site_of
from fineprint.money.dates import show

_ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_NO_REPLY = re.compile(r"^(?:no|do-?not)[-._]?reply", re.I)


@dataclass(frozen=True)
class Voice:
    """How the user likes to sound. Set in Settings."""

    name: str = ""
    greeting: str = "Hello,"
    closing: str = "Kind regards,"

    def wrap(self, *paragraphs: str) -> str:
        body = "\n\n".join(p for p in paragraphs if p)
        return f"{self.greeting}\n\n{body}\n\n{self.closing}\n{self.name}".rstrip() + "\n"


def reply_address(message: Message) -> str:
    """An address on the sender's own site, or nothing. Never a stranger's address from the text."""
    found = [
        a
        for a in _ADDRESS.findall(message.body)
        if site_of(a.rpartition("@")[2]) == message.origin_domain
    ]
    options = [*found, message.origin_email]
    return next((a for a in options if not _NO_REPLY.match(a)), "")


def _account(ex: Extraction, hint: str | None) -> str:
    hint = ex.get("account_hint") or hint
    return f" (account ending {hint})" if hint else ""


def _plan(ex: Extraction, plan_name: str | None) -> str:
    name = ex.get("plan_name") or plan_name
    return f"my {name} plan" if name else "my plan"


def keep_price(
    message: Message, ex: Extraction, plan_name: str | None, hint: str | None, voice: Voice
) -> Draft:
    old, new, starts = ex.money("old_price"), ex.money("new_price"), ex.day("effective_date")
    change = f"to {new}" if new else ""
    if old and new:
        change = f"from {old} to {new}"
    when = f" on {show(starts)}" if starts else ""
    body = voice.wrap(
        f"On {show(ex.notice_date)} you wrote to me about {_plan(ex, plan_name)}{_account(ex, hint)}. "
        f"The price is due to change {change}{when}.",
        f"I would like to stay with you. Could I please keep my current price{f' of {old}' if old else ''}, "
        "or is there another offer you can make me?",
        "Please let me know before the new price starts so I can decide.",
    )
    subject = f"Keeping my current price: {ex.get('plan_name') or plan_name or message.subject}"
    return Draft(
        kind="draft_keep_price", to=reply_address(message), subject=subject[:200], body=body
    )


def cancel(
    message: Message, ex: Extraction, plan_name: str | None, hint: str | None, voice: Voice
) -> Draft:
    deadline = ex.day("deadline")
    by = f" Your message says I can do this until {show(deadline)}." if deadline else ""
    body = voice.wrap(
        f"I am writing about your message of {show(ex.notice_date)}, “{message.subject}”.",
        f"Please cancel {_plan(ex, plan_name)}{_account(ex, hint)}.{by}",
        "Please confirm in writing the date it ends and whether there is anything left to pay or return.",
    )
    subject = f"Request to cancel: {ex.get('plan_name') or plan_name or message.origin_name}"
    return Draft(kind="draft_cancel", to=reply_address(message), subject=subject[:200], body=body)


def to_eml(draft: Draft, uid: str) -> bytes:
    """An unsent message. Mail apps open it as a draft because of ``X-Unsent``."""
    message = EmailMessage()
    if draft.to:
        message["To"] = draft.to
    message["Subject"] = " ".join(draft.subject.split())
    message["X-Unsent"] = "1"
    message["Message-ID"] = f"<{uid}@fineprint.local>"
    message.set_content(draft.body)
    return message.as_bytes()
