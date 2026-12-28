"""The verifier: no value survives unless code can read it in the email."""

from __future__ import annotations

import re
from datetime import date
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from fineprint.classify.models import Label
from fineprint.extract.models import FIELDS, FieldName, Value
from fineprint.extract.service import extract, prepare
from fineprint.extract.verify import Claim, Context, verify
from fineprint.ingest.models import Message
from fineprint.lines import split_lines
from fineprint.llm.base import Meter, ModelError
from fineprint.money.amounts import find_amounts
from fineprint.money.dates import find_dates
from tests.fakes import GoldModel, ScriptedModel

DUBAI = ZoneInfo("Asia/Dubai")
EMAIL = (
    "Your Gold plan (account ending 4417) changes on 1 March 2027. "
    "The price goes from 199 AED to 229 AED a month. "
    "You can cancel free of charge until 28 February 2027. "
    "If you do nothing, your plan continues. "
    "Our office is closed on 5 May 2027. "
    "You can leave within 30 days of this email."
)


def context(text: str = EMAIL, notice: date = date(2027, 2, 12), order: Any = "dmy") -> Context:
    return Context(
        {ln.number: ln for ln in split_lines(text)}, notice, order, "the sender writes day first"
    )


def check(
    name: FieldName, value: str, line: int, ctx: Context | None = None, **more: Claim
) -> Value:
    claims: dict[FieldName, list[Claim]] = {name: [Claim(value, line)]}
    claims |= {k: [c] for k, c in more.items()}  # type: ignore[misc]
    return verify(claims, ctx or context())[name]


@pytest.mark.parametrize(
    ("name", "value", "line", "want"),
    [
        ("plan_name", "Gold", 1, "Gold"),
        ("account_hint", "4417", 1, "4417"),
        ("effective_date", "2027-03-01", 1, "2027-03-01"),
        ("effective_date", "1 March", 1, "2027-03-01"),
        ("new_price", "229 AED", 2, "229.00 AED"),
        ("new_price", "229", 2, "229.00 AED"),
        ("billing_period", "a month", 2, "monthly"),
        ("deadline", "whatever the model says", 3, "2027-02-28"),
        ("deadline", "", 6, "2027-03-14"),
    ],
)
def test_correct_claims_survive_with_exact_spans(
    name: FieldName, value: str, line: int, want: str
) -> None:
    got = check(name, value, line)
    assert got.status == "verified" and got.value == want
    assert got.quote and got.start is not None and got.quote_start is not None
    assert EMAIL[got.quote_start : got.quote_end] == got.quote
    assert got.quote_start <= got.start < (got.end or 0) <= (got.quote_end or 0)


@pytest.mark.parametrize(
    ("name", "value", "line", "why"),
    [
        ("new_price", "249 AED", 2, "not in the line"),
        ("new_price", "999 AED", 1, "not in the line"),
        ("new_price", "229 USD", 2, "not in the line"),
        ("effective_date", "2027-03-02", 1, "not in the line"),
        ("effective_date", "2027-02-28", 3, "cancellation deadline"),
        ("deadline", "2027-05-05", 5, "does not say what you can do"),
        ("account_hint", "4418", 1, "not in the line"),
        ("plan_name", "Platinum", 1, "not in the email"),
        ("plan_name", "Gold", 99, "does not exist"),
        ("affects_user", "no", 4, "does not say that you are unaffected"),
    ],
)
def test_wrong_claims_become_unknown_with_a_reason(
    name: FieldName, value: str, line: int, why: str
) -> None:
    got = check(name, value, line)
    assert got.status == "unknown" and got.value is None and got.quote is None
    assert why in (got.reason or "")


def test_old_and_new_price_cannot_be_swapped() -> None:
    got = verify(
        {"old_price": [Claim("229 AED", 2)], "new_price": [Claim("199 AED", 2)]}, context()
    )
    assert {v.status for v in got.values()} == {"unknown"}


def test_two_different_answers_are_an_unknown_not_a_choice() -> None:
    got = verify({"deadline": [Claim("", 3), Claim("", 6)]}, context())["deadline"]
    assert got.status == "unknown" and "28 February 2027 and 14 March 2027" in (got.reason or "")


def test_a_notice_period_alone_is_not_a_deadline() -> None:
    """ "30 days' notice" says how long leaving takes, not the last day to decide."""
    got = check("deadline", "2027-03-14", 1, context("Give us 30 days' notice to leave."))
    assert got.status == "unknown"


def test_an_ambiguous_date_is_resolved_by_locale_and_says_so() -> None:
    got = check("renewal_date", "2027-04-03", 1, context("It renews on 03/04/2027."))
    assert (
        got.value == "2027-04-03"
        and got.confidence == "medium"
        and "4 March 2027" in (got.note or "")
    )
    unsure = check("renewal_date", "2027-04-03", 1, context("It renews on 03/04/2027.", order=None))
    assert unsure.status == "unknown" and "could mean" in (unsure.reason or "")


def test_a_date_far_from_the_email_is_rejected() -> None:
    assert (
        check("effective_date", "2037-03-01", 1, context("It starts 1 March 2037.")).status
        == "unknown"
    )


AMOUNTS = st.integers(1, 5000).map(lambda n: f"{n} AED")
DATES = st.dates(date(2027, 1, 1), date(2028, 12, 31))
SENTENCES = st.one_of(
    AMOUNTS.map(lambda a: f"The price will be {a} a month."),
    st.tuples(AMOUNTS, AMOUNTS).map(lambda p: f"It goes from {p[0]} to {p[1]}."),
    DATES.map(lambda d: f"You can cancel until {d.day} {d:%B %Y}."),
    DATES.map(lambda d: f"This starts on {d.day} {d:%B %Y}."),
    st.sampled_from(
        ["Hello there.", "Give 30 days' notice to cancel.", "Your account ends in 4417.", "Thanks!"]
    ),
)
CLAIMS = st.builds(
    Claim,
    st.one_of(AMOUNTS, DATES.map(str), st.text(max_size=12), st.integers(0, 99999).map(str)),
    st.integers(-1, 9),
)
ALL_FIELDS = sorted({f for names in FIELDS.values() for f in names})


@settings(max_examples=400, deadline=None)
@given(
    st.lists(SENTENCES, min_size=1, max_size=6),
    st.dictionaries(st.sampled_from(ALL_FIELDS), st.lists(CLAIMS, max_size=3)),
)
def test_no_unverified_value_ever_survives(
    sentences: list[str], claims: dict[FieldName, list[Claim]]
) -> None:
    """Whatever the model claims, a verified value can be read again from its own quote."""
    text = " ".join(sentences)
    ctx = context(text)
    for name, value in verify(claims, ctx).items():
        if value.status != "verified":
            assert value.value is None and value.display is None and value.reason
            continue
        quote = text[value.quote_start : value.quote_end]
        assert quote == value.quote and quote in {ln.text for ln in ctx.lines.values()}
        assert value.value is not None
        if name in {"old_price", "new_price"}:
            assert value.value in {
                f"{a.money.amount:.2f} {a.money.currency}" for a in find_amounts(quote)
            }
        elif name in {"effective_date", "renewal_date", "trial_end_date"}:
            assert date.fromisoformat(value.value) in {
                d.value for d in find_dates(quote, "dmy", ctx.notice_date)
            }
        elif name == "deadline":
            assert re.search(r"cancel", quote)
        elif name in {"account_hint", "plan_name"}:
            assert value.value.casefold() in quote.casefold()


def test_perfect_pointers_give_every_gold_value(
    demo_messages: dict[str, Message], gold: dict[str, dict[str, Any]]
) -> None:
    """If the model points at the right lines, code reads every labelled value correctly."""
    model = GoldModel(demo_messages, gold)
    wrong = []
    for mid, row in gold.items():
        label = Label(row["label"])
        if label not in FIELDS:
            continue
        got, _ = extract(prepare(demo_messages[mid], DUBAI), label, model, Meter())
        for name, want in row["fields"].items():
            field = got.fields.get(name)  # type: ignore[call-overload]
            if name in {"if_nothing", "how_to_cancel"}:
                ok = (
                    field
                    and field.value
                    and (want["text"] in field.value or field.value in want["text"])
                )
            else:
                ok = field and field.value == want["value"]
            if not ok:
                wrong.append((mid, name, want["value"], field and field.value))
    assert wrong == []


def test_a_silent_model_means_unknown_fields_not_a_crash(demo_messages: dict[str, Message]) -> None:
    prepared = prepare(demo_messages["<halyra-price-2027@halyra.example>"], DUBAI)
    got, claims = extract(
        prepared, Label.PRICE_CHANGE, ScriptedModel(ModelError("offline")), Meter()
    )
    assert claims == {}
    assert {got.fields[n].status for n in FIELDS[Label.PRICE_CHANGE]} == {"unknown"}
    assert got.fields["provider"].value == "Halyra"


def test_limits_stop_the_model_from_being_asked(demo_messages: dict[str, Message]) -> None:
    prepared = prepare(demo_messages["<halyra-price-2027@halyra.example>"], DUBAI)
    for meter in (Meter(max_calls=0), Meter(max_tokens=0), Meter(max_seconds=0)):
        model = ScriptedModel({"facts": []})
        got, _ = extract(prepared, Label.PRICE_CHANGE, model, meter)
        assert model.prompts == [] and got.fields["new_price"].status == "unknown"


OTHER_LINES = (
    "Your bill will look different. The price of Gold goes up to 29 AED a month. You currently pay 25 AED. "
    "Leave by 9 May 2026 to avoid it. It's in Settings > Plan. Reply STOP to 5005 to leave. "
    "Otherwise your plan continues. A coffee is 25 AED here."
)


@pytest.mark.parametrize(
    ("name", "value", "line", "text", "want"),
    [
        # A name means the same wherever it stands, so a wrong line number is put right.
        ("plan_name", "Gold", 1, OTHER_LINES, "Gold"),
        ("plan_name", "Old", 1, OTHER_LINES, None),
        ("plan_name", "Settings > Plan", 5, OTHER_LINES, None),
        ("plan_name", "new version", 1, "The new version applies soon.", None),
        ("plan_name", "Gold Terms", 1, "Our Gold Terms are changing.", None),
        # An amount is only taken from another line if it is the only one and its role is stated.
        (
            "old_price",
            "25 AED",
            2,
            OTHER_LINES.removesuffix(" A coffee is 25 AED here."),
            "25.00 AED",
        ),
        ("old_price", "25 AED", 2, OTHER_LINES, None),
        ("new_price", "25 AED", 1, OTHER_LINES.removesuffix(" A coffee is 25 AED here."), None),
        # Whole sentences must be the right kind of sentence.
        ("how_to_cancel", "", 4, OTHER_LINES, "It's in Settings > Plan."),
        ("how_to_cancel", "", 1, OTHER_LINES, None),
        ("how_to_cancel", "", 1, "You may close your account before 9 May at no cost.", None),
        ("how_to_cancel", "", 1, "Tell us within 10 days of this email.", None),
        ("how_to_cancel", "", 1, "Reply to this email.", "Reply to this email."),
        ("if_nothing", "", 6, OTHER_LINES, None),
        ("if_nothing", "", 7, OTHER_LINES, "Otherwise your plan continues."),
    ],
)
def test_a_wrong_line_number_is_only_put_right_when_there_is_no_doubt(
    name: FieldName, value: str, line: int, text: str, want: str | None
) -> None:
    got = check(name, value, line, context(text, date(2026, 4, 9)))
    assert got.value == want, got.reason
    if want is not None:
        assert got.start is not None and text[got.start : got.end].startswith(want.split(".")[0])
