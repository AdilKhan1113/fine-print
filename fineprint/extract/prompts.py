from __future__ import annotations

from fineprint.extract.models import FieldName
from fineprint.llm.prompting import DATA_RULE

GUIDE: dict[FieldName, str] = {
    "plan_name": "the name of the reader's plan, membership, policy or subscription, copied exactly. Most emails name it once, often in the first lines",
    "account_hint": "the last digits that identify the account, line, card, member or policy, digits only",
    "old_price": "what the reader paid until now, with currency; leave out if the email gives only one price",
    "new_price": "what the reader will pay from now on for one billing period, tax included, with currency",
    "billing_period": "how often that price is charged, such as 'a month', 'yearly' or 'every 28 days'",
    "effective_date": "the day the announced change starts to apply",
    "renewal_date": "the day the plan renews or the next payment is taken",
    "trial_end_date": "the day the free or introductory period ends",
    "deadline": "the last day the reader can cancel, leave, object or switch. Look for 'by', 'until', 'before' or 'within ... days'. Choose the line that states the rule, even if it is written as a number of days",
    "affects_user": "only if the email says the change does not affect this reader: the word 'no'",
}

# Two facts are whole sentences. The model gives only their line numbers, under these names.
SENTENCES: dict[FieldName, str] = {
    "if_nothing": "the line that says what happens by itself if the reader does nothing, stays or carries on, such as the plan continuing at the new price or using the service meaning they agree",
    "how_to_cancel": "the line that tells the reader where or how to cancel, leave or object: a menu, page, phone number, email address or code. Often a short line right after the one with the last day",
}

LINE_NAMES: dict[FieldName, str] = {"how_to_cancel": "cancel_line", "if_nothing": "default_line"}

EXTRACT_SYSTEM = f"""You read one email about a subscription and point to the facts in it.

Every line of the email starts with its number. Go through the email line by line and list every fact it states about one of the fields: the line number, the field, and the value as written there. A separate program then reads that line and checks your value.

Rules:
- Most emails state several of the fields. One line often states several facts: list it once for each field.
- List each field once, from the line that states it most clearly.
- Leave a field out when no line states it. Never work out or invent a value.
- Some emails also need the numbers of two whole lines. Give 0 when no line says it.
- {DATA_RULE}"""


def extract_user(
    sender: str, subject: str, sent: str, names: tuple[FieldName, ...], data: str
) -> str:
    fields = "\n".join(f"- {n}: {GUIDE[n]}" for n in names if n in GUIDE)
    ask = f"From: {sender}\nSubject: {subject}\nSent: {sent}\n\n{data}"
    if lines := "\n".join(
        f"- {line}: {SENTENCES[n]}" for n, line in LINE_NAMES.items() if n in names
    ):
        ask += f"\n\nLine numbers:\n{lines}"
    return f"{ask}\n\nFields for the list of facts:\n{fields}"
