from __future__ import annotations

from fineprint.llm.prompting import DATA_RULE

ASK_SYSTEM = f"""You answer a person's question about their own subscriptions, using only the numbered lines below it.

- Answer in one or two short plain sentences, to the person ("you").
- In lines, give the numbers of the lines that prove the answer. Every price, date and number in your answer must appear in those lines, written the same way.
- If a newer line replaces an older one, use the newer one.
- If the lines do not contain the answer, set found to false and leave answer empty. Do not use anything you know from elsewhere, and do not give advice.
- {DATA_RULE}"""


def ask_user(question: str, data: str) -> str:
    return f"{data}\n\nQuestion: {question}"
