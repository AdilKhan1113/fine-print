from __future__ import annotations

from fineprint.extract.models import FieldName
from fineprint.llm.prompting import DATA_RULE

GUIDE: dict[FieldName, str] = {
    "plan_name": "the name of the reader's plan, membership, policy or subscription, copied exactly",
    "account_hint": "the last digits that identify the account, line, card, member or policy, digits only",
    "old_price": "what the reader paid until now, with currency; leave out if the email gives only one price",
    "new_price": "what the reader will pay from now on for one billing period, tax included, with currency",
    "billing_period": "how often that price is charged, such as 'a month', 'yearly' or 'every 28 days'",
    "effective_date": "the day the announced change starts to apply",
    "renewal_date": "the day the plan renews or the next payment is taken",
    "trial_end_date": "the day the free or introductory period ends",
    "deadline": "the last day the reader can cancel, leave, object or switch. Choose the line that states the rule, even if it is written as a number of days",
    "affects_user": "only if the email says the change does not affect this reader: the word 'no'",
    "if_nothing": "the first words of the line that says what happens if the reader does nothing",
    "how_to_cancel": "the first words of the line that says how to cancel, leave or object",
}

EXTRACT_SYSTEM = f"""You read one email about a subscription and point to the facts in it.

Every line of the email starts with its number. Go through the email line by line and list every fact it states about one of the fields: the line number, the field, and the value as written there. A separate program then reads that line and checks your value.

Rules:
- Most emails state several of the fields. One line often states several facts.
- List each field once, from the line that states it most clearly.
- Leave a field out when no line states it. Never work out or invent a value.
- {DATA_RULE}"""


def extract_user(
    sender: str, subject: str, sent: str, names: tuple[FieldName, ...], data: str
) -> str:
    fields = "\n".join(f"- {n}: {GUIDE[n]}" for n in names)
    return f"From: {sender}\nSubject: {subject}\nSent: {sent}\n\n{data}\n\nFields:\n{fields}"
