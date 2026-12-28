from __future__ import annotations

import logging

from fineprint.safety.redact import RedactingFilter, install_log_redaction, mask_accounts, redact


def test_only_real_card_numbers_are_masked() -> None:
    assert mask_accounts("4111111111111111") == "[card ending 1111]"
    assert mask_accounts("Order 1234567890123456") == "Order 1234567890123456"


def test_redact_removes_contact_details() -> None:
    text = redact("Sam at sam@mailbox.example, +971 50 123 4567, 12 Palm Tree Road, Villa 9")
    assert "sam@" not in text and "123" not in text and "Palm" not in text and "Villa 9" not in text


def test_redact_keeps_prices_and_dates() -> None:
    assert redact("229 AED from 1 March 2027") == "229 AED from 1 March 2027"


def test_log_filter_covers_arguments(caplog) -> None:
    record = logging.LogRecord("x", 20, "f", 1, "mail from %s", ("a@b.example",), None)
    RedactingFilter().filter(record)
    assert record.getMessage() == "mail from [email]"
    install_log_redaction()
    install_log_redaction()
    for handler in logging.getLogger().handlers:
        assert sum(isinstance(f, RedactingFilter) for f in handler.filters) == 1
