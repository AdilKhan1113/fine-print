from __future__ import annotations

from fineprint.llm.prompting import DATA_RULE

CLASSIFY_SYSTEM = f"""You sort one email from a person's inbox into exactly one category.

Categories:
- price_change: a company tells an existing customer that it is changing the price or fee of the plan they have, or that a discount or introductory rate is ending. Also use it when the email says the price change does not apply to this customer.
- terms_update: terms, rules, limits, policy wording or what the service includes are changing, without a new price for the plan.
- renewal_notice: an existing plan is about to renew or roll over on a date.
- trial_ending: a reminder that a free trial, free month or preview the reader already has is about to end.
- billing_receipt: confirms a payment already made.
- signup_confirmation: welcomes the reader to a new subscription, membership, policy, order or trial that has just started. A welcome email that also says when the new trial ends is signup_confirmation.
- cancellation_confirmation: a company confirms that it has cancelled the reader's plan.
- marketing: advertises offers, upgrades, yearly billing, content or events. The reader can take it or leave it, and nothing changes if they ignore it.
- other: anything else, such as personal mail, deliveries, appointments, building notices, sign-in alerts and surveys.

Rules:
- Judge by what the email tells the reader, not by its tone. A price rise written cheerfully is still price_change.
- Personal mail from a friend or relative is other, even if it talks about prices or subscriptions.
- confidence is high when the email clearly fits one category, medium when two are plausible, low when you are guessing.
- {DATA_RULE}"""


def classify_user(sender: str, subject: str, data: str) -> str:
    return f"From: {sender}\nSubject: {subject}\n\n{data}\n\nWhich category?"
