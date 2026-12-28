from __future__ import annotations

import email
import email.policy
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given
from hypothesis import strategies as st
from icalendar import Calendar
from pydantic import TypeAdapter, ValidationError

from fineprint.actions.calendar import to_ics
from fineprint.actions.drafts import Voice, cancel, keep_price, reply_address, to_eml
from fineprint.actions.models import Draft, Payload, Reminder
from fineprint.agent.assess import assess, urgency
from fineprint.agent.propose import propose, remind_on
from fineprint.classify.models import Label
from fineprint.extract.models import Extraction
from fineprint.extract.service import extract, prepare
from fineprint.ingest.models import Message
from fineprint.llm.base import Meter
from fineprint.money.amounts import Money
from fineprint.plans.registry import Plan
from tests.fakes import GoldModel

DUBAI = ZoneInfo("Asia/Dubai")
TODAY = date(2027, 2, 19)
NOW = datetime(2027, 2, 19, 4, tzinfo=UTC)
HALYRA = "<halyra-price-2027@halyra.example>"
PLAN = Plan(id="p", provider="Halyra", domain="halyra.example", name="Fibre Home 250", hint="4417",
            price=Money.of(199, "AED"), period="monthly")  # fmt: skip


@pytest.fixture
def read(demo_messages: dict[str, Message], gold: dict[str, dict[str, Any]]) -> Any:
    model = GoldModel(demo_messages, gold)

    def run(message_id: str) -> tuple[Message, Extraction]:
        m = demo_messages[message_id]
        return m, extract(prepare(m, DUBAI), Label(gold[message_id]["label"]), model, Meter())[0]

    return run


@given(
    st.text(min_size=1, max_size=80).filter(lambda s: s.strip()),
    st.dates(date(2020, 1, 1), date(2040, 1, 1)),
    st.text(st.characters(exclude_categories=["Cs", "Cc"]), max_size=300),
)
def test_any_reminder_is_a_valid_calendar_file(title: str, day: date, notes: str) -> None:
    reminder = Reminder(title=title, day=day, notes=notes)
    calendar = Calendar.from_ical(to_ics(reminder, "42-reminder", NOW, DUBAI))
    [event] = calendar.walk("VEVENT")
    start = event.decoded("dtstart")
    assert start.astimezone(DUBAI) == datetime(day.year, day.month, day.day, 9, tzinfo=DUBAI)
    assert event.decoded("dtend") > start and event["uid"] == "42-reminder@fineprint.local"
    assert len(event.walk("VALARM")) == 1 and calendar["version"] == "2.0"


def test_reminder_dates() -> None:
    assert remind_on(date(2027, 2, 28), TODAY, 3) == date(2027, 2, 25)
    assert remind_on(date(2027, 2, 21), TODAY, 3) == date(2027, 2, 20)
    assert remind_on(TODAY, TODAY, 3) == TODAY
    assert remind_on(TODAY - timedelta(days=1), TODAY, 3) is None


def test_keep_price_draft_uses_only_facts_from_the_email(read: Any) -> None:
    message, ex = read(HALYRA)
    draft = keep_price(message, ex, "Fibre Home 250", "4417", Voice(name="Sam"))
    assert draft.to == "service@halyra.example"
    for fact in (
        "Fibre Home 250",
        "account ending 4417",
        "from 199 AED to 229 AED",
        "1 March 2027",
        "keep my current price of 199 AED",
    ):
        assert fact in draft.body
    assert draft.body.endswith("Kind regards,\nSam\n")
    assert "legal" not in draft.body.lower() and "lawyer" not in draft.body.lower()


def test_drafts_never_invent_an_account_number(read: Any) -> None:
    message, ex = read(HALYRA)
    bare = Extraction(label=ex.label, notice_date=ex.notice_date)
    for draft in (
        keep_price(message, bare, None, None, Voice()),
        cancel(message, bare, None, None, Voice()),
    ):
        assert "account ending" not in draft.body and "my plan" in draft.body


def test_a_draft_is_never_addressed_to_a_stranger(read: Any) -> None:
    message, _ = read(HALYRA)
    other = message.model_copy(
        update={
            "body": "Write to scam@evil.example or no-reply@halyra.example",
            "sender_email": "noreply@halyra.example",
        }
    )
    assert reply_address(other) == ""
    helped = other.model_copy(
        update={"body": "Write to scam@evil.example or help@care.halyra.example."}
    )
    assert reply_address(helped) == "help@care.halyra.example"


def test_eml_is_marked_unsent_and_headers_cannot_be_injected() -> None:
    draft = Draft(
        kind="draft_cancel", to="a@b.example", subject="Hi\nBcc: x@evil.example", body="Hello\n"
    )
    got = email.message_from_bytes(to_eml(draft, "1"), policy=email.policy.default)
    assert (
        got["X-Unsent"] == "1"
        and got["To"] == "a@b.example"
        and got["Bcc"] is None
        and got["Date"] is None
    )


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": "send_email", "to": "a@b.example", "subject": "x", "body": "y"},
        {"kind": "draft_cancel", "to": "a@b.example, c@d.example", "subject": "x", "body": "y"},
        {"kind": "draft_cancel", "to": "", "subject": "", "body": "y"},
        {"kind": "reminder", "title": "x", "day": "2027-02-30"},
        {"kind": "review_plan", "plan_id": "p", "url": "https://evil.example"},
    ],
)
def test_malformed_actions_are_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(Payload).validate_python(bad)


def test_price_rise_impact(read: Any) -> None:
    _, ex = read(HALYRA)
    got = assess(ex, PLAN)
    assert got.headline == "+30 AED/month from 1 March 2027"
    assert (
        got.per_year == Money.of(360, "AED")
        and got.per_year_formula
        and got.compared_with == "the email"
    )
    assert got.act_by == date(2027, 2, 28)
    assert urgency(got.act_by, got.key_date, ex.notice_date, TODAY) == ("medium", 9)
    assert urgency(got.act_by, got.key_date, ex.notice_date, date(2027, 2, 21)) == ("high", 7)
    assert urgency(got.act_by, got.key_date, ex.notice_date, date(2027, 3, 1)) == ("past", -1)


def test_missing_old_price_falls_back_to_what_the_user_pays(read: Any) -> None:
    _, ex = read(HALYRA)
    alone = ex.model_copy(
        update={"fields": {k: v for k, v in ex.fields.items() if k != "old_price"}}
    )
    got = assess(alone, PLAN)
    assert got.per_period == Money.of(30, "AED") and got.compared_with == "what you pay now"
    dollars = PLAN.model_copy(update={"price": Money.of(50, "USD")})
    assert assess(alone, dollars).per_period is None
    assert assess(alone, None).headline == "New price 229 AED/month from 1 March 2027"


def test_nothing_is_proposed_when_the_user_is_not_affected_or_it_is_too_late(read: Any) -> None:
    message, ex = read("<halyra-nochange@halyra.example>")
    impact = assess(ex, PLAN)
    assert impact.headline == "This does not apply to you. Nothing changes."
    assert propose(message, ex, impact, PLAN, ex.notice_date, 3, Voice()) == []
    message, ex = read(HALYRA)
    assert propose(message, ex, assess(ex, PLAN), PLAN, date(2027, 3, 1), 3, Voice()) == []


def test_proposals_for_a_price_rise(read: Any) -> None:
    message, ex = read(HALYRA)
    got = {
        p.payload.kind: p.payload
        for p in propose(message, ex, assess(ex, PLAN), PLAN, TODAY, 3, Voice())
    }
    assert set(got) == {"reminder", "draft_keep_price", "draft_cancel", "review_plan"}
    reminder = got["reminder"]
    assert isinstance(reminder, Reminder) and reminder.day == date(2027, 2, 25)
    assert (
        reminder.title == "Decide about Halyra Fibre Home 250"
        and "28 February 2027" in reminder.notes
    )
