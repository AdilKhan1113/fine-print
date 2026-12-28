from __future__ import annotations

import logging
import os
import subprocess
import sys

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


def test_a_crash_is_logged_without_the_mail_it_crashed_on() -> None:
    try:
        mail = "Dear " + "Sam, your secret is 42"
        raise ValueError(mail)
    except ValueError:
        record = logging.LogRecord("x", 40, "f", 1, "could not process", (), sys.exc_info())
    RedactingFilter().filter(record)
    line = logging.Formatter().format(record)
    assert "test_redaction.py" in line and "ValueError" in line and "Sam" not in line


def test_prompt_tracing_stays_off_even_if_the_machine_turns_it_on() -> None:
    code = "import fineprint; from langsmith.utils import tracing_is_enabled as on; print(on())"
    env = {**os.environ, "LANGSMITH_TRACING": "true", "LANGCHAIN_TRACING_V2": "true"}
    got = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)  # noqa: S603
    assert got.stdout.strip() == "False", got.stderr
