"""Keep personal data out of storage and logs."""

from __future__ import annotations

import logging
import re
import traceback

_CARD = re.compile(r"(?<![\d.])\d(?:[ -]?\d){12,18}(?![\d.])")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){3,7}(?:[ ]?[A-Z0-9]{1,3})?\b")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_PHONE = re.compile(r"(?<![\w.])\+?\d{1,3}?[ -]?\(?\d{2,4}\)?(?:[ -]?\d{2,4}){2,3}(?![\w.])")
_ADDRESS = re.compile(
    r"\b(?:\d{1,5}[A-Za-z]?,?\s+(?:[A-Z][\w']+\s+){1,3}"
    r"(?:Street|St|Road|Rd|Avenue|Ave|Lane|Drive|Boulevard)"
    r"|(?:Apartment|Apt|Flat|Villa|Unit|P\.?O\.? Box)\s*#?\d+\w*)\b"
)


def _luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def mask_accounts(text: str) -> str:
    """Mask card numbers and IBANs down to the last four characters. Applied before storage."""

    def card(m: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", m.group())
        return f"[card ending {digits[-4:]}]" if _luhn(digits) else m.group()

    def iban(m: re.Match[str]) -> str:
        return f"[account ending {m.group().replace(' ', '')[-4:]}]"

    return _CARD.sub(card, _IBAN.sub(iban, text))


def redact(text: str) -> str:
    """Remove personal data from anything that goes to a log or a trace."""
    text = mask_accounts(text)
    text = _EMAIL.sub("[email]", text)
    text = _ADDRESS.sub("[address]", text)
    return _PHONE.sub("[phone]", text)


class RedactingFilter(logging.Filter):
    """Rewrites every record, including its arguments, before a handler sees it."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = ()
        if record.exc_info and record.exc_info[0]:
            # Where it broke, without the exception's message: that can quote the mail it broke on.
            kind, _, where = record.exc_info
            record.exc_text = f"{''.join(traceback.format_tb(where))}{kind.__name__}"
        return True


def install_log_redaction() -> None:
    """Attach the filter to every root handler, so third-party loggers are covered too."""
    logging.getLogger("httpx").setLevel(logging.WARNING)  # it logs full addresses otherwise
    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    for handler in root.handlers:
        if not any(isinstance(f, RedactingFilter) for f in handler.filters):
            handler.addFilter(RedactingFilter())
