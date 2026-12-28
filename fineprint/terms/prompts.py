from __future__ import annotations

from fineprint.llm.prompting import DATA_RULE
from fineprint.terms.diff import ClauseChange

JUDGE_SYSTEM = f"""You compare sentences from two versions of a company's terms and tell a customer which differences matter.

For each numbered change decide:
- effect: "same" if a customer has exactly the same rights, costs, limits and duties in both versions, only worded differently. "different" if anything a customer must pay, do, accept or may do has changed, however small. A sentence that was added or removed is "different" when it states a right, cost, limit or duty.
- category: price_fees (what is charged), auto_renewal (renewing by itself, renewal length), cancellation_refunds (how to cancel, refunds), notice_periods (how many days of warning, or how long someone has to act), data_privacy (use or sharing of personal data), disputes (complaints, courts, arbitration), service_changes (what is included, limits, features), other.
- summary: one short plain sentence telling the customer what is different now. Use only facts from the two sentences.

Answer for every number. {DATA_RULE}"""


def judge_user(title: str, data: str) -> str:
    return f"Document: {title}\n\n{data}\n\nJudge every change."


def show_change(number: int, change: ClauseChange) -> str:
    lines = [f"Change {number}. Section: {change.section}"]
    lines.append(f"Before: {change.before or '(this sentence did not exist)'}")
    lines.append(f"After: {change.after or '(this sentence was removed)'}")
    return "\n".join(lines)
