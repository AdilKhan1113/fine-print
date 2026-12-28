from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from fineprint.money.amounts import Money, find_amounts, parse_number
from fineprint.money.dates import (
    add_business_days,
    add_months,
    find_dates,
    infer_order,
    show,
)
from fineprint.money.deadlines import Deadline, DeadlineContext, NoDeadline, read_deadline
from fineprint.money.periods import BillingPeriod, annual_cost, find_periods

REF = date(2027, 2, 12)
dates = st.dates(date(2020, 1, 1), date(2035, 12, 31))
periods = st.sampled_from(
    [BillingPeriod.parse(p) for p in ("weekly", "monthly", "quarterly", "yearly")]
)


def aed(x: str) -> Money:
    return Money.of(x, "AED")


# --- amounts -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("AED 1,200.00", [aed("1200")]),
        ("12.75 AED", [aed("12.75")]),
        ("Dhs. 50", [aed("50")]),
        ("50 د.إ", [aed("50")]),
        ("$10 or €9,99", [Money.of(10, "USD"), Money.of("9.99", "EUR")]),
        ("1.200,50 EUR", [Money.of("1200.50", "EUR")]),
        ("KWD 1.250", [Money.of("1.250", "KWD")]),
        ("from 199 to 229 AED", [aed("199"), aed("229")]),
        ("AED 1,200 for 12 months", [aed("1200")]),
        ("Fibre Home 250 costs 199 AED", [aed("199")]),
        ("call 800 0100", []),
        ("20 GB for 3 people", []),
        ("Rs 500", [Money.of(500, "INR")]),
    ],
)
def test_find_amounts(text: str, expected: list[Money]) -> None:
    assert [f.money for f in find_amounts(text)] == expected


def test_inferred_currency_is_marked() -> None:
    first, second = find_amounts("from 199 to 229 AED")
    assert first.currency_inferred and not second.currency_inferred


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("1,200", "1200"),
        ("1.200,50", "1200.50"),
        ("9,99", "9.99"),
        ("1 200", "1200"),
        ("0.5", "0.5"),
    ],
)
def test_parse_number(text: str, value: str) -> None:
    assert parse_number(text) == Decimal(value)


def test_money_refuses_bad_maths() -> None:
    with pytest.raises(ValueError):
        aed("1") + Money.of(1, "USD")
    with pytest.raises(ValueError):
        Money.of("1.005", "AED")


@given(st.integers(0, 10**9), st.sampled_from(["AED", "USD", "JPY", "KWD"]))
def test_money_text_round_trip(minor: int, currency: str) -> None:
    money = Money(minor, currency)
    assert [f.money for f in find_amounts(str(money))] == [money]


# --- yearly cost ---------------------------------------------------------------------------------


@given(st.integers(0, 10**7), st.integers(0, 50), periods)
def test_annual_cost_is_linear_in_price(minor: int, k: int, period: BillingPeriod) -> None:
    price = Money(minor, "AED")
    assert annual_cost(price * k, period).money == annual_cost(price, period).money * k


@given(st.integers(0, 10**6), st.integers(0, 10**6), periods)
def test_annual_cost_adds_up(a: int, b: int, period: BillingPeriod) -> None:
    x, y = Money(a, "AED"), Money(b, "AED")
    assert (
        annual_cost(x + y, period).money
        == annual_cost(x, period).money + annual_cost(y, period).money
    )


@given(st.integers(0, 10**6), st.integers(1, 400))
def test_custom_periods_round_to_the_nearest_minor_unit(minor: int, days: int) -> None:
    exact = Decimal(minor) * 365 / days
    got = annual_cost(Money(minor, "AED"), BillingPeriod(days, "day")).money.minor
    assert abs(Decimal(got) - exact) <= Decimal("0.5")


def test_formula_is_shown() -> None:
    assert (
        annual_cost(aed("229"), BillingPeriod.parse("monthly")).formula
        == "229 AED × 12 = 2,748 AED"
    )
    assert (
        annual_cost(aed("45"), BillingPeriod.parse("quarterly")).formula == "45 AED × 4 = 180 AED"
    )
    assert annual_cost(aed("28"), BillingPeriod(28, "day")).formula == "28 AED × 365 ÷ 28 = 365 AED"


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("29 AED a month", "monthly"), ("/month", "monthly"), ("every three months", "quarterly"),
        ("per quarter", "quarterly"), ("for another 12 months", "yearly"), ("annually", "yearly"),
        ("every 28 days", "every 28 days"), ("each week", "weekly"), ("every 12 months", "yearly"),
    ],
)  # fmt: skip
def test_find_periods(text: str, name: str) -> None:
    assert [p.name for p, _, _ in find_periods(text)] == [name]
    assert BillingPeriod.parse(name).name == name


def test_unknown_period_is_an_error() -> None:
    with pytest.raises(ValueError):
        BillingPeriod.parse("sometimes")
    with pytest.raises(ValueError):
        BillingPeriod(0, "day")


# --- reading dates -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    ["1 March 2027", "March 1, 2027", "March 1st 2027", "1st of March 2027", "2027-03-01", "1 Mar 2027",
     "Mar. 1, 2027"],
)  # fmt: skip
def test_date_formats(text: str) -> None:
    assert [d.value for d in find_dates(text, None, REF)] == [date(2027, 3, 1)]


@given(dates)
def test_dates_round_trip_through_formats(d: date) -> None:
    for text in (
        show(d), d.isoformat(), f"{d:%d/%m/%Y}", f"{d:%B} {d.day}, {d.year}", f"{d:%d.%m.%Y}",
        f"{d.day} {d:%b} {d.year}",
    ):  # fmt: skip
        assert [f.value for f in find_dates(text, "dmy", d)] == [d], text
    assert find_dates(f"{d:%m/%d/%Y}", "mdy", d)[0].value == d


def test_ambiguous_date_needs_an_order() -> None:
    (found,) = find_dates("03/04/2027", None, REF)
    assert found.value is None and found.ambiguous
    assert found.options == (date(2027, 4, 3), date(2027, 3, 4))
    assert find_dates("03/04/2027", "dmy", REF)[0].value == date(2027, 4, 3)
    assert find_dates("03/04/2027", "mdy", REF)[0].value == date(2027, 3, 4)
    assert not find_dates("20/03/2027", None, REF)[0].ambiguous
    assert not find_dates("04/04/2027", None, REF)[0].ambiguous


def test_missing_year_looks_forward() -> None:
    assert find_dates("January 1st", None, date(2026, 11, 23))[0].value == date(2027, 1, 1)
    assert find_dates("28 February", None, REF)[0].value == date(2027, 2, 28)
    assert find_dates("10 February", None, REF)[0].value == date(2027, 2, 10)
    assert find_dates("28 February", None, REF)[0].year_inferred


def test_things_that_are_not_dates() -> None:
    for text in (
        "31 February 2027",
        "version 1.2.3",
        "call 800 0100",
        "14/15 people",
        "you may 2 times",
    ):
        assert find_dates(text, "dmy", REF) == [], text


@pytest.mark.parametrize(
    ("text", "locale", "domain", "order"),
    [
        ("by 20/03/2027, renews 03/04/2027", "en-US", "", "dmy"),
        ("on 9/25/2026", "en-GB", "", "mdy"),
        ("on 03/04/2027", "en-US", "", "mdy"),
        ("on 03/04/2027", "en-AE", "", "dmy"),
        ("on 03/04/2027", None, "shop.ae", "dmy"),
        ("AED 5 on 03/04/2027", None, "shop.com", "dmy"),
        ("$5 on 03/04/2027", None, "shop.com", None),
        ("20/03/2027 and 03/20/2027", "en-GB", "", None),
    ],
)
def test_infer_order(text: str, locale: str | None, domain: str, order: str | None) -> None:
    got, reason = infer_order(text, locale, domain)
    assert got == order and reason


# --- date arithmetic -----------------------------------------------------------------------------


def test_month_end_rollover() -> None:
    assert add_months(date(2027, 1, 31), 1) == date(2027, 2, 28)
    assert add_months(date(2028, 1, 31), 1) == date(2028, 2, 29)
    assert add_months(date(2027, 3, 31), -1) == date(2027, 2, 28)
    assert add_months(date(2026, 12, 31), 2) == date(2027, 2, 28)


def test_business_days_respect_the_weekend_setting() -> None:
    friday = date(2027, 2, 19)
    assert add_business_days(friday, 1) == date(2027, 2, 22)
    assert add_business_days(friday, 1, frozenset({4, 5})) == date(2027, 2, 21)
    assert add_business_days(date(2027, 2, 22), -1) == friday
    with pytest.raises(ValueError):
        add_business_days(friday, 1, frozenset(range(7)))


@given(
    dates,
    st.integers(0, 200),
    st.integers(0, 200),
    st.sampled_from(["days", "business days", "weeks", "months"]),
)
def test_deadlines_are_monotonic(start: date, a: int, b: int, unit: str) -> None:
    lo, hi = sorted((a, b))

    def due(n: int, notice: date) -> date:
        got = read_deadline(f"within {n} {unit} of this notice", DeadlineContext(notice, None))
        assert isinstance(got, Deadline)
        return got.day

    assert due(lo, start) <= due(hi, start)
    assert due(lo, start) <= due(lo, start + timedelta(days=1))
    assert due(lo, start) >= start


# --- deadline sentences --------------------------------------------------------------------------

CTX = DeadlineContext(date(2027, 2, 12), "dmy", {"effective_date": date(2027, 3, 1)})
RENEW = DeadlineContext(date(2027, 2, 12), "dmy", {"renewal_date": date(2027, 4, 30)})


@pytest.mark.parametrize(
    ("quote", "ctx", "day"),
    [
        ("you can cancel without a fee until 28 February 2027", CTX, date(2027, 2, 28)),
        ("cancel before 1 March 2027", CTX, date(2027, 2, 28)),
        ("cancel on or before 1 March 2027", CTX, date(2027, 3, 1)),
        ("tell us by Friday, 26 February", CTX, date(2027, 2, 26)),
        ("cancel no later than 24/02/2027", CTX, date(2027, 2, 24)),
        ("within 30 days of this notice", CTX, date(2027, 3, 14)),
        ("You have 14 days from the date of this email to cancel", CTX, date(2027, 2, 26)),
        ("within 10 business days of this email", CTX, date(2027, 2, 26)),
        ("at least 14 days before the renewal date", RENEW, date(2027, 4, 16)),
        ("one month before that date", RENEW, date(2027, 3, 30)),
        ("at least 24 hours before it renews", RENEW, date(2027, 4, 29)),
        ("at least 36 hours before it renews", RENEW, date(2027, 4, 28)),
        ("give us 2 weeks' notice before 30 April 2027", RENEW, date(2027, 4, 16)),
        ("cancel before the new price takes effect", CTX, date(2027, 2, 28)),
        ("cancel before that date", CTX, date(2027, 2, 28)),
        ("within 7 days of the renewal date", RENEW, date(2027, 5, 7)),
    ],
)
def test_read_deadline(quote: str, ctx: DeadlineContext, day: date) -> None:
    got = read_deadline(quote, ctx)
    assert isinstance(got, Deadline), got
    assert got.day == day and got.calculation


@pytest.mark.parametrize(
    ("quote", "ctx", "reason"),
    [
        (
            "cancel by 03/04/2027",
            DeadlineContext(REF, None),
            "could mean 3 April 2027 or 4 March 2027",
        ),
        ("cancel before 03/04/2027", DeadlineContext(REF, None), "could mean"),
        ("14 days before 03/04/2027", DeadlineContext(REF, None), "could mean"),
        ("From 1 March 2027 the price is 229 AED", CTX, "does not state a last day"),
        (
            "at least 14 days before the renewal date",
            DeadlineContext(REF, None),
            "could not be verified",
        ),
        ("cancel before it renews", DeadlineContext(REF, None), "could not be verified"),
        ("you can cancel at any time", CTX, "does not state a last day"),
        (
            "cancel before that date",
            DeadlineContext(REF, None, {"effective_date": REF, "renewal_date": date(2027, 5, 1)}),
            "could not be verified",
        ),
    ],
)
def test_unclear_deadlines_stay_unknown(quote: str, ctx: DeadlineContext, reason: str) -> None:
    got = read_deadline(quote, ctx)
    assert isinstance(got, NoDeadline)
    assert reason in got.reason


def test_relative_deadline_shows_its_working() -> None:
    got = read_deadline("within 30 days of this notice", CTX)
    assert isinstance(got, Deadline)
    assert got.calculation == "12 February 2027 (the date of the notice) + 30 days = 14 March 2027"
