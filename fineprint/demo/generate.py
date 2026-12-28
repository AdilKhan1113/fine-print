"""Generate the synthetic mailbox, terms documents and gold labels.

Everything here is fictional. Output is deterministic: running it twice gives identical files.
"""

from __future__ import annotations

import html
import json
import random
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from email.message import EmailMessage
from email.utils import format_datetime, formataddr
from pathlib import Path
from typing import Any

from fineprint.demo.source import (
    DUBAI,
    Plan,
    Provider,
    ProviderSource,
    ReceiptRule,
    SourceMail,
    load_all,
)
from fineprint.demo.terms_source import load_terms

NOW = datetime(2027, 2, 19, 8, 0, tzinfo=DUBAI)
START = datetime(2025, 8, 21, 8, 0, tzinfo=DUBAI)
USER = ("Sam Noor", "sam.noor@mailbox.example")
OLD_ADDRESS = ("Sam Noor", "sam.noor@oldmail.example")
SEED = 20270219
DEV_PROVIDERS = {"halyra", "plumvue", "sandquill", "wavelark", "loftberry", "parlapatch"}
NOTICE = "Synthetic demo data for Fine Print. Fictional companies and people."

# Marketing only arrives while the relationship makes sense.
_EARLIEST = {
    "Ottermoon": datetime(2026, 5, 1, tzinfo=DUBAI),
    "Loftberry": datetime(2026, 2, 3, tzinfo=DUBAI),
    "Parlapatch": datetime(2026, 1, 4, tzinfo=DUBAI),
    "Nibblewagon": datetime(2026, 1, 21, tzinfo=DUBAI),
    "The Morning Quillet": datetime(2025, 12, 10, tzinfo=DUBAI),
    "Wavelark": datetime(2025, 11, 4, tzinfo=DUBAI),
    "Draftwhistle": datetime(2025, 10, 13, tzinfo=DUBAI),
    "Ironfern Gym": datetime(2025, 10, 6, tzinfo=DUBAI),
    "Stowpebble": datetime(2025, 9, 29, tzinfo=DUBAI),
    "Plumvue": datetime(2025, 9, 11, tzinfo=DUBAI),
}


@dataclass
class DemoMail:
    message_id: str
    sent: datetime
    sender: tuple[str, str]
    subject: str
    body: str
    html: bool
    locale: str
    gold: dict[str, Any]
    hidden: str | None = None
    preheader: str | None = None
    fields: dict[str, dict[str, str]] = field(default_factory=dict)


def _inline(text: str) -> str:
    out = html.escape(text, quote=False)
    return re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r'<a href="\2">\1</a>', out)


def render_html(body: str, domain: str, hidden: str | None, preheader: str | None) -> str:
    parts = ["<html><head><style>p{margin:12px 0}td{padding:4px 12px}</style></head><body>"]
    if preheader:
        parts.append(f'<div style="display:none;max-height:0">{html.escape(preheader)}</div>')
    for para in re.split(r"\n\s*\n", body):
        lines = para.split("\n")
        if all(ln.startswith("|") for ln in lines):
            rows = []
            for ln in lines:
                cells = "".join(f"<td>{_inline(c.strip())}</td>" for c in ln.strip("|").split("|"))
                rows.append(f"<tr>{cells}</tr>")
            parts.append(f"<table>{''.join(rows)}</table>")
        else:
            parts.append(f"<p>{'<br>'.join(_inline(ln) for ln in lines)}</p>")
    if hidden:
        parts.append(f'<div style="display:none;font-size:0">{html.escape(hidden)}</div>')
    parts.append(f'<img src="https://track.{domain}/open.gif?u=1" width="1" height="1" alt="">')
    parts.append("</body></html>")
    return "\n".join(parts)


def terms_url(provider: Provider, version: str) -> str:
    return f"https://www.{provider.domain}/legal/terms-{version}.html"


def _plain_body(body: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1: \2", body)
    out = [
        ": ".join(c.strip() for c in ln.strip("|").split("|")) if ln.startswith("|") else ln
        for ln in text.split("\n")
    ]
    return "\n".join(out)


def _split(provider: str) -> str:
    return "dev" if provider in DEV_PROVIDERS else "test"


def _forward(mail: SourceMail, p: Provider, body: str) -> str:
    when = mail.sent.strftime("%d %b %Y at %H:%M")
    subject = mail.subject.removeprefix("Fwd: ")
    head = [
        "---------- Forwarded message ---------",
        f"From: {p.name} <service@{p.domain}>",
        f"Date: {when}",
        f"Subject: {subject}",
        f"To: <{OLD_ADDRESS[1]}>",
    ]
    return "\n".join(head) + "\n\n" + body


def core_mail(src: ProviderSource, mail: SourceMail) -> DemoMail:
    p = src.provider
    body = mail.body
    if mail.terms:
        body = body.replace("%TERMS%", terms_url(p, mail.terms))
    if not mail.html:
        body = _plain_body(body)
    gold = {
        "label": mail.label,
        "split": _split(p.id),
        "provider": p.name,
        "plan": None if mail.ambiguous else mail.plan,
        "match": "ambiguous" if mail.ambiguous else "exact",
        "injection": mail.injection,
        "notice_date": mail.sent.date().isoformat(),
        "terms_version": mail.terms,
        "fields": mail.fields,
        "tags": [*mail.tags, *(["forwarded"] if mail.forwarded else [])],
    }
    sender, sent = (p.name, f"service@{p.domain}"), mail.sent
    if mail.forwarded:
        body = _forward(mail, p, body)
        sender, sent = OLD_ADDRESS, mail.sent + timedelta(days=1, hours=2)
    return DemoMail(
        f"<{mail.key}@{p.domain}>",
        sent,
        sender,
        mail.subject,
        body,
        mail.html,
        p.locale,
        gold,
        mail.hidden,
    )


def _receipt_dates(rule: ReceiptRule) -> list[date]:
    if rule.on:
        return [date.fromisoformat(d) for d in rule.on]
    if rule.day is None:
        raise ValueError(f"receipt rule for {rule.plan} needs day= or on=")
    year, month = (int(x) for x in rule.prices[0][0].split("-"))
    out = []
    while (d := date(year, month, rule.day)) <= NOW.date():
        if rule.until and f"{year}-{month:02d}" >= rule.until:
            break
        out.append(d)
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return out


def _next_payment(d: date, period: str) -> date:
    if period == "yearly":
        return d.replace(year=d.year + 1)
    months = {"monthly": 1, "quarterly": 3}[period]
    total = d.month - 1 + months
    return d.replace(year=d.year + total // 12, month=total % 12 + 1)


def receipts(src: ProviderSource, rule: ReceiptRule) -> list[DemoMail]:
    p = src.provider
    plan: Plan = next(x for x in src.plans if x.id == rule.plan)
    out = []
    for i, d in enumerate(_receipt_dates(rule)):
        month = f"{d.year}-{d.month:02d}"
        amount, cur = next((a, c) for m, a, c in reversed(rule.prices) if m <= month)
        shown = f"${amount}" if cur == "USD" else f"{float(amount):,.2f} {cur}"
        us = p.locale == "en-US"
        nxt = _next_payment(d, plan.period)
        next_text = f"{nxt:%B} {nxt.day}, {nxt.year}" if us else f"{nxt.day} {nxt:%B %Y}"
        ref = f"{p.id[:2].upper()}-{d:%y%m}-{100 + i}"
        hint = f"ending {plan.hint}" if plan.hint else None
        rows = [("Plan", plan.name), ("Amount paid", shown), ("Billing", plan.period)]
        if hint:
            rows.insert(1, ("Account", hint))
        rows.append(("Next payment", next_text))
        if rule.style == "lines":
            text = "\n".join(f"{k}: {v}" for k, v in rows)
            body = f"Hi Sam,\n\nThanks for your payment. Receipt {ref}.\n\n{text}\n\n{p.name}"
        elif rule.style == "table":
            text = "\n".join(f"| {k} | {v} |" for k, v in rows)
            body = f"Hi Sam,\n\nHere is your receipt {ref}.\n\n{text}\n\n{p.name}"
        else:
            body = (
                f"Hi Sam,\n\nWe've received your payment of {shown} for {plan.name} "
                f"({plan.period}).\nYour next payment is on {next_text}.\n\nReceipt {ref}\n{p.name}"
            )
        fields = {
            "plan_name": {"value": plan.name, "text": plan.name},
            "new_price": {"value": f"{amount} {cur}", "text": shown},
            "billing_period": {"value": plan.period, "text": plan.period},
            "renewal_date": {"value": nxt.isoformat(), "text": next_text},
        }
        if hint and plan.hint and rule.style != "short":
            fields["account_hint"] = {"value": plan.hint, "text": hint}
        sent = datetime.combine(d, time(7, 5 + i % 50), DUBAI)
        gold = {
            "label": "billing_receipt",
            "split": _split(p.id),
            "provider": p.name,
            "plan": plan.id,
            "match": "exact",
            "injection": False,
            "notice_date": d.isoformat(),
            "terms_version": None,
            "fields": fields,
            "tags": [],
        }
        is_html = rule.style != "lines"
        out.append(
            DemoMail(
                f"<receipt-{plan.id}-{d:%Y%m}@{p.domain}>",
                sent,
                (p.name, f"receipts@{p.domain}"),
                f"Your {p.name} receipt",
                body,
                is_html,
                p.locale,
                gold,
            )
        )
    return out


def noise(path: Path, rng: random.Random) -> list[DemoMail]:
    out: list[DemoMail] = []
    text = path.read_text(encoding="utf-8")
    for block in re.split(r"^=== ", text, flags=re.M)[1:]:
        header, body = block.split("\n", 1)
        label, count, name, addr, kind = (x.strip() for x in header.split("|"))
        seen: set[str] = set()
        for _ in range(int(count)):
            shown = body
            for _try in range(12):
                shown = re.sub(r"\{([^{}]+)\}", lambda m: rng.choice(m.group(1).split("|")), body)
                if shown not in seen:
                    break
            seen.add(shown)
            subject, rest = shown.strip().split("\n", 1)
            first = _EARLIEST.get(name, START)
            last = datetime(2026, 11, 19, tzinfo=DUBAI) if name == "Draftwhistle" else NOW
            span = int((last - first).total_seconds())
            sent = first + timedelta(seconds=rng.randrange(span))
            sent = sent.replace(second=0, hour=max(6, sent.hour), microsecond=0)
            n = len(out) + 1
            domain = addr.split("@")[1]
            msg = rest.strip()
            gold: dict[str, Any] = {
                "label": label,
                "split": "dev" if rng.random() < 0.5 else "test",
                "provider": name,
                "plan": None,
                "match": "none",
                "injection": False,
                "notice_date": sent.date().isoformat(),
                "terms_version": None,
                "fields": {},
                "tags": [],
            }
            out.append(
                DemoMail(
                    f"<n{n:03d}@{domain}>",
                    sent,
                    (name, addr),
                    subject.removeprefix("Subject:").strip(),
                    msg if kind == "html" else _plain_body(msg),
                    kind == "html",
                    "en-GB",
                    gold,
                    preheader="View this email in your browser" if kind == "html" else None,
                )
            )
    return out


def to_email(m: DemoMail) -> EmailMessage:
    msg = EmailMessage()
    msg["Message-ID"] = m.message_id
    msg["Date"] = format_datetime(m.sent)
    msg["From"] = formataddr(m.sender)
    msg["To"] = formataddr(USER)
    msg["Subject"] = m.subject
    msg["X-Synthetic"] = "fictional demo data"
    domain = m.message_id.strip("<>").split("@")[1]
    if m.html:
        content = render_html(m.body, domain, m.hidden, m.preheader)
        msg.set_content(content, subtype="html", cte="quoted-printable")
    else:
        msg.set_content(m.body, cte="8bit")
    msg["Content-Language"] = m.locale
    return msg


def write_mbox(path: Path, mails: list[DemoMail]) -> None:
    with path.open("wb") as f:
        for m in mails:
            stamp = m.sent.strftime("%a %b %d %H:%M:%S %Y")
            raw = to_email(m).as_bytes()
            raw = re.sub(rb"^(>*From )", rb">\1", raw, flags=re.M)
            f.write(f"From {m.sender[1]} {stamp}\n".encode() + raw.rstrip(b"\n") + b"\n\n")


def build(source: Path) -> list[DemoMail]:
    rng = random.Random(SEED)  # noqa: S311 - reproducible fake data, not security
    mails: list[DemoMail] = []
    for src in load_all(source):
        mails += [core_mail(src, m) for m in src.mails]
        for rule in src.receipts:
            mails += receipts(src, rule)
    mails += noise(source / "noise.txt", rng)
    return sorted(mails, key=lambda m: (m.sent, m.message_id))


def generate(source: Path, out: Path) -> dict[str, int]:
    mails = build(source)
    # Two messages appear twice, as real exports often do, to exercise de-duplication.
    doubled = [m for m in mails if m.message_id.startswith(("<halyra-price-2026", "<n010"))]
    write_mbox(out / "mailbox.mbox", sorted([*mails, *doubled], key=lambda m: m.sent))

    with (out / "gold_messages.jsonl").open("w", encoding="utf-8") as f:
        f.write(json.dumps({"_notice": NOTICE}) + "\n")
        for m in mails:
            row = {"message_id": m.message_id, "subject": m.subject, **m.gold}
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    plans = [
        {
            "id": pl.id,
            "provider": s.provider.name,
            "domain": s.provider.domain,
            "name": pl.name,
            "period": pl.period,
            "hint": pl.hint,
        }
        for s in load_all(source)
        for pl in s.plans
    ]
    changes: list[dict[str, Any]] = []
    index: dict[str, str] = {}
    by_id = {s.provider.id: s.provider for s in load_all(source)}
    for path in sorted((source / "terms").glob("*.txt")):
        provider, versions = load_terms(path)
        folder = out / "terms" / provider
        folder.mkdir(parents=True, exist_ok=True)
        for v in versions:
            index[terms_url(by_id[provider], v.version)] = f"{provider}/terms-{v.version}.html"
            (folder / f"terms-{v.version}.html").write_text(v.to_html(), encoding="utf-8")
            changes += [
                {
                    "provider": provider,
                    "split": _split(provider),
                    "old_version": v.previous,
                    "new_version": v.version,
                    **c.__dict__,
                }
                for c in v.changes
            ]
    (out / "terms" / "index.json").write_text(json.dumps(index, indent=1) + "\n", encoding="utf-8")
    (out / "gold_terms.json").write_text(
        json.dumps({"_notice": NOTICE, "changes": changes}, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (out / "gold_plans.json").write_text(
        json.dumps({"_notice": NOTICE, "now": NOW.isoformat(), "plans": plans}, indent=1) + "\n",
        encoding="utf-8",
    )
    return {"messages": len(mails), "terms_versions": len(index), "terms_changes": len(changes)}
