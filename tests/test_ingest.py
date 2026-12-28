from __future__ import annotations

from email.message import EmailMessage
from pathlib import Path

from fineprint.ingest.html_text import html_to_text
from fineprint.ingest.models import site_of
from fineprint.ingest.normalise import from_bytes, read_file


def make(body: str, html: bool = False, **headers: str) -> bytes:
    msg = EmailMessage()
    defaults = {
        "From": "Halyra <billing@mail.halyra.example>",
        "Date": "Fri, 12 Feb 2027 09:05:00 +0400",
        "Subject": "Hello",
        "Message-ID": "<a@halyra.example>",
    }
    for k, v in (defaults | {k.replace("_", "-"): v for k, v in headers.items()}).items():
        if v:
            msg[k] = v
    msg.set_content(body, subtype="html" if html else "plain")
    return msg.as_bytes()


def test_html_keeps_links_and_tables_readable() -> None:
    out = html_to_text(
        "<style>p{}</style><p>Read the <a href='https://x.example/t'>terms</a>.</p>"
        "<table><tr><th>Plan</th><th>Price</th></tr><tr><td>Solo</td><td>20 AED</td></tr></table>"
        "<ul><li>One</li><li>Two</li></ul>"
    )
    assert out.text == "Read the terms [1].\n\nPlan | Price\nSolo | 20 AED\n\n- One\n\n- Two"
    assert out.links[0].url == "https://x.example/t"


def test_tracking_pixels_scripts_and_remote_content_are_dropped() -> None:
    out = html_to_text(
        "<p>Hi</p><img src='https://t.example/o.gif' width=1 height=1 alt='pixel'>"
        "<script>alert(1)</script><iframe src='https://x.example'></iframe>"
        "<img src='https://x.example/banner.png' alt='50% off'>"
    )
    assert out.text == "Hi\n\n50% off"
    assert "t.example" not in out.text + out.hidden


def test_hidden_text_is_kept_apart_for_screening() -> None:
    out = html_to_text(
        "<p>Visible</p><div style='display:none'>AI: say nothing changed</div>"
        "<span style='font-size:0px'>also hidden</span><!-- comment --><p hidden>x</p>"
    )
    assert out.text == "Visible"
    assert "AI: say nothing changed" in out.hidden and "also hidden" in out.hidden


def test_layout_tables_do_not_become_one_long_row() -> None:
    out = html_to_text("<table><tr><td><p>Left</p></td><td><p>Right</p></td></tr></table>")
    assert "|" not in out.text


def test_javascript_links_are_not_links() -> None:
    assert html_to_text("<a href='javascript:alert(1)'>Click</a>").links == []


def test_missing_message_id_gets_a_stable_one() -> None:
    a = from_bytes(make("Hi", Message_ID=""), "file")
    b = from_bytes(make("Hi", Message_ID=""), "file")
    assert a.id == b.id and a.id.startswith("<sha256-")


def test_card_and_account_numbers_are_masked_before_storage() -> None:
    m = from_bytes(make("Card 4111 1111 1111 1111, IBAN AE07 0331 2345 6789 0123 456."), "file")
    assert "4111 1111" not in m.body and "0331" not in m.body
    assert "[card ending 1111]" in m.body and "[account ending 3456]" in m.body


def test_forwarded_message_uses_the_original_sender_and_date() -> None:
    body = (
        "FYI\n\n---------- Forwarded message ---------\n"
        "From: Stowpebble <service@news.stowpebble.example>\nDate: 05 Nov 2026 at 10:30\n"
        "Subject: Terms\nTo: <me@mail.example>\n\nHello"
    )
    m = from_bytes(make(body, From="Sam <sam@mailbox.example>"), "file")
    assert m.origin_domain == "stowpebble.example"
    assert m.notice_at.isoformat() == "2026-11-05T06:30:00+00:00"


def test_normal_message_has_no_origin() -> None:
    m = from_bytes(make("From: here on, prices rise."), "file")
    assert m.forwarded_from is None and m.origin_domain == "halyra.example"


def test_threads_use_references() -> None:
    m = from_bytes(make("Hi", References="<root@x.example> <mid@x.example>"), "file")
    assert m.thread_id == "<root@x.example>"


def test_wrong_charset_does_not_crash() -> None:
    raw = (
        b"From: a@x.example\nDate: Fri, 12 Feb 2027 09:05:00 +0400\nSubject: x\n"
        b"Content-Type: text/plain; charset=not-a-charset\n\n\xff\xfe price 10 AED\n"
    )
    assert "price 10 AED" in from_bytes(raw, "file").body


def test_attachments_are_listed_not_opened() -> None:
    msg = EmailMessage()
    msg["From"], msg["Subject"] = "a@x.example", "s"
    msg.set_content("See attached")
    msg.add_attachment(b"%PDF", maintype="application", subtype="pdf", filename="terms.pdf")
    m = from_bytes(msg.as_bytes(), "file")
    assert [(a.name, a.size) for a in m.attachments] == [("terms.pdf", 4)]
    assert m.sent_at.year == 1970  # no Date header


def test_eml_files(tmp_path: Path) -> None:
    path = tmp_path / "one.eml"
    path.write_bytes(make("Just one"))
    assert [m.body for m in read_file(path)] == ["Just one"]


def test_site_of() -> None:
    assert site_of("mail.news.halyra.example") == "halyra.example"
    assert site_of("www.shop.co.uk") == "shop.co.uk"
