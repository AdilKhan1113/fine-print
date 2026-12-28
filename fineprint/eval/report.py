"""Turns measurements into docs/RESULTS.md. Every number in that file is written by this module."""

from __future__ import annotations

import csv
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from fineprint.classify.models import RELEVANT, Label
from fineprint.eval.gold import Gold
from fineprint.eval.metrics import (
    AMOUNTS,
    DATES,
    SENTENCES,
    VALUES,
    DiffScore,
    FieldCount,
    FieldTable,
    diff_score,
    field_table,
    macro_f1,
    percentile,
    ratio,
    scores,
)
from fineprint.eval.run import Asked, Mail, RunResult
from fineprint.extract.models import FIELDS
from fineprint.rag.search import Mode

SPLITS = ("dev", "test")
SPOT_CHECKS = 15
NOTHING = "nothing to act on"
KINDS = [*sorted(str(x) for x in RELEVANT), NOTHING]


def kind(label: str) -> str:
    """The pre-filter only decides that an email needs no work. It does not tell marketing from other,
    so those two count as one here. The confusion matrix still shows them apart."""
    return label if Label(label) in RELEVANT else NOTHING


def kind_pairs(gold: Gold, mail: Iterable[Mail]) -> list[tuple[str, str]]:
    return [(kind(gold.rows[m.id]["label"]), kind(m.label)) for m in mail]


def pct(x: float) -> str:
    return f"{100 * x:.0f}%" if x in (0, 1) else f"{100 * x:.1f}%"


def of(part: int, whole: int) -> str:
    return f"{part} of {whole}"


def table(head: Sequence[str], rows: Iterable[Sequence[object]]) -> str:
    lines = ["| " + " | ".join(head) + " |", "|" + "|".join(" --- " for _ in head) + "|"]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def by_model(run: RunResult) -> list[Mail]:
    """Mail the model had to extract from. Receipts read by rules would flatter the score."""
    return [m for m in run.mail if any(call[0] == "extract" for call in m.calls)]


def fields_for(gold: Gold, mail: Iterable[Mail], *, trusted: bool = False) -> FieldTable:
    """Scored end to end: a wrong label costs every field it hides, and every field it invents."""

    def items() -> Iterable[Any]:
        for m in mail:
            row = gold.rows[m.id]
            label = Label(row["label"])
            shown = m.trusted if trusted else m.values
            names = dict.fromkeys((*FIELDS.get(label, ()), *shown))
            yield m.id, names, row["fields"], shown

    return field_table(items())


def needs_model(gold: Gold, run: RunResult) -> list[Mail]:
    """Every email that holds facts, except receipts that rules read, plus any wrongly extracted one."""
    asked = {m.id for m in by_model(run)}
    return [
        m
        for m in run.mail
        if m.id in asked
        or (Label(gold.rows[m.id]["label"]) in RELEVANT and m.method != "receipt_rules")
    ]


def matching(gold: Gold, mail: Iterable[Mail]) -> Counter[str]:
    """Oldest first, because a plan can only be linked once a sign-up or receipt has introduced it."""
    count: Counter[str] = Counter()
    introduced: set[str] = set()
    for m in sorted(mail, key=lambda m: gold.messages[m.id].sent_at):
        row = gold.rows[m.id]
        plan = row["plan"]
        if Label(row["label"]) in {Label.SIGNUP_CONFIRMATION, Label.BILLING_RECEIPT} and plan:
            introduced.add(plan)
        if row["match"] == "none" or m.match is None:
            continue
        if row["match"] == "ambiguous":
            count["ambiguous"] += 1
            count["ambiguous_asked"] += m.match == "ambiguous"
        elif plan not in introduced:
            count["new"] += 1
            count["new_unlinked"] += m.plan is None
        else:
            count["clear"] += 1
            right = m.plan == tuple(gold.plans[plan])
            count["right" if right else "asked" if m.plan is None else "wrong"] += 1
    return count


def terms_score(gold: Gold, run: RunResult, split: str) -> DiffScore:
    pairs = []
    for pair in run.terms:
        mine = [
            g for g in gold.terms
            if (g["provider"], g["old_version"], g["new_version"]) == (pair.provider, pair.old, pair.new)
        ]  # fmt: skip
        if mine[0]["split"] == split:
            pairs.append((mine, pair.changes))
    return diff_score(pairs)


def answer_right(question: Mapping[str, Any], got: Asked) -> bool:
    """An answerable question needs its key facts. An unanswerable one needs "I could not find it"."""
    if question["answer"] is None:
        return got.status != "answered"
    return got.status == "answered" and all(
        any(option.lower() in got.text.lower() for option in options)
        for options in question["answer"]
    )


# --- the owner's spot-check ------------------------------------------------------------------------


def spot_sheet(run: RunResult, path: Path) -> tuple[int, int]:
    """Write the sheet for the human check, keeping verdicts on answers that have not changed.

    Returns (answers checked, answers judged as supported).
    """
    kept: dict[tuple[str, str], str] = {}
    if path.exists():
        with path.open(encoding="utf-8", newline="") as f:
            kept = {
                (r["id"], r["answer"]): r["supported (yes/no)"].strip().lower()
                for r in csv.DictReader(f)
            }
    answered = [q for q in run.questions if q.status == "answered"][:SPOT_CHECKS]
    verdicts = [kept.get((q.id, q.text), "") for q in answered]
    with path.open("w", encoding="utf-8", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["id", "question", "answer", "quoted sources", "supported (yes/no)"])
        for q, verdict in zip(answered, verdicts, strict=True):
            quotes = " // ".join(f"{source}: {quote}" for source, quote in q.citations)
            out.writerow([q.id, q.question, q.text, quotes, verdict])
    return sum(v in {"yes", "no"} for v in verdicts), verdicts.count("yes")


# --- the page ----------------------------------------------------------------------------------------


def _headline(gold: Gold, run: RunResult) -> str:
    hard = needs_model(gold, run)
    rows = []
    for split in SPLITS:
        mail = [m for m in run.mail if gold.split(m.id) == split]
        kinds = scores(kind_pairs(gold, mail), KINDS)
        t = fields_for(gold, [m for m in hard if gold.split(m.id) == split])
        deadline, values = t.group({"deadline"}), t.group(VALUES)
        diff = terms_score(gold, run, split)
        rows.append(
            [
                split, len(mail), pct(macro_f1(kinds)), pct(values.exact), pct(values.wrong_rate),
                deadline.wrong + deadline.invented, pct(diff.precision), pct(diff.recall),
            ]
        )  # fmt: skip
    return table(
        [
            "Split",
            "Emails",
            "Label F1 (macro)",
            "Facts found exactly",
            "Wrong among shown",
            "Wrong deadlines",
            "Terms precision",
            "Terms recall",
        ],
        rows,
    )


def _classification(gold: Gold, run: RunResult) -> str:
    out = []
    for split in SPLITS:
        mail = [m for m in run.mail if gold.split(m.id) == split]
        found = scores(kind_pairs(gold, mail), KINDS)
        out += [
            f"**{split}**",
            table(
                ["Label", "Precision", "Recall", "F1", "Emails"],
                [
                    [s.label, pct(s.precision), pct(s.recall), pct(s.f1), s.support]
                    for s in found
                    if s.support
                ],
            ),
        ]
    labels = [str(x) for x in Label]
    counts = Counter((gold.rows[m.id]["label"], m.label) for m in run.mail)
    matrix = [[g, *(counts[g, p] or "·" for p in labels)] for g in labels]
    out += [
        "**Confusion matrix, all emails** (rows: true label, columns: label given)",
        table(["", *labels], matrix),
    ]
    method = Counter(m.method for m in run.mail)
    skipped = sum(n for name, n in method.items() if name not in {"model", "model_failed"})
    out.append(
        f"The model was asked about {method['model']} of {len(run.mail)} emails. The free pre-filter and the receipt rules "
        f"settled the other {skipped} ({pct(ratio(skipped, len(run.mail)))}): "
        + ", ".join(f"{name.replace('_', ' ')} {n}" for name, n in method.most_common() if name != "model") + "."
    )  # fmt: skip
    return "\n\n".join(out)


def _count_row(name: str, c: FieldCount) -> list[object]:
    return [
        name,
        c.stated,
        c.right,
        c.missed,
        c.wrong,
        c.invented,
        pct(c.exact),
        pct(c.wrong_rate) if c.shown else "–",
    ]


COUNT_HEAD = [
    "",
    "Stated",
    "Right",
    "Missed",
    "Wrong",
    "Invented",
    "Exact match",
    "Wrong among shown",
]


def _groups(t: FieldTable) -> list[list[object]]:
    return [
        _count_row("**Amounts**", t.group(AMOUNTS)),
        _count_row("**Dates**", t.group(DATES)),
        _count_row("**Deadlines**", t.group({"deadline"})),
        _count_row("**All values**", t.group(VALUES)),
        _count_row("**Sentences**", t.group(SENTENCES)),
    ]


def _extraction(gold: Gold, run: RunResult) -> str:
    hard = needs_model(gold, run)
    out = []
    for split in SPLITS:
        t = fields_for(gold, [m for m in hard if gold.split(m.id) == split])
        rows = [_count_row(name, c) for name, c in t.fields.items() if c.stated or c.shown]
        n = sum(gold.split(m.id) == split for m in hard)
        out += [
            f"**{split}** ({n} emails that needed the model)",
            table(COUNT_HEAD, rows + _groups(t)),
        ]
    easy = [m for m in run.mail if m.method == "receipt_rules"]
    t = fields_for(gold, easy)
    out.append(
        f"Another {len(easy)} plain receipts are read by rules, without a model. They are left out above because they would "
        f"flatter the score: {of(t.total.right, t.total.stated)} facts right, {t.total.wrong + t.total.invented} wrong."
    )
    both = fields_for(gold, hard)
    if both.mistakes:
        rows2 = [
            [f"`{m['message'].strip('<>')}`", m["field"], m["gold"] or "not stated", m["shown"]]
            for m in both.mistakes
        ]
        out += [
            f"Every value that was shown and does not match the gold label ({len(rows2)}):",
            table(["Email", "Field", "Truth", "Shown"], rows2),
        ]
    return "\n\n".join(out)


def _grounding(run: RunResult) -> str:
    quoted = sum(m.grounded for m in run.mail)
    loose = sum(len(m.ungrounded) for m in run.mail)
    return (
        f"{of(quoted, quoted + loose)} values shown carry a quote that is word for word in the email. "
        "The program cuts the quote out of the email itself, so anything below 100% would be a bug."
    )


def _matching(gold: Gold, run: RunResult) -> str:
    c = matching(gold, run.mail)
    return table(
        ["", "Emails", "Result"],
        [
            ["Linked to the right plan", c["clear"], of(c["right"], c["clear"])],
            ["Linked to a wrong plan", c["clear"], c["wrong"]],
            ["Not linked, although the email made it clear", c["clear"], c["asked"]],
            [
                "About a plan we could not know yet, and not linked to another",
                c["new"],
                of(c["new_unlinked"], c["new"]),
            ],
            [
                "Unclear on purpose, and the user was asked",
                c["ambiguous"],
                of(c["ambiguous_asked"], c["ambiguous"]),
            ],
        ],
    )


def _terms(gold: Gold, run: RunResult) -> str:
    rows = []
    for split in SPLITS:
        d = terms_score(gold, run, split)
        rows.append(
            [split, d.pairs, of(d.found, d.gold), pct(d.recall), pct(d.precision),
             of(d.false_alarms, d.rewordings), of(d.category_right, d.found)]
        )  # fmt: skip
    return table(
        [
            "Split",
            "Version pairs",
            "Real changes found",
            "Recall",
            "Precision",
            "Re-wordings flagged by mistake",
            "Right category",
        ],
        rows,
    )


def _ask(
    gold: Gold,
    run: RunResult,
    ranks: Mapping[Mode, Sequence[tuple[str, int]]],
    checked: tuple[int, int],
) -> str:
    by_id = {q["id"]: q for q in gold.questions}
    can = [q for q in run.questions if by_id[q.id]["answer"] is not None]
    cannot = [q for q in run.questions if by_id[q.id]["answer"] is None]
    right = sum(answer_right(by_id[q.id], q) for q in can)
    held = sum(q.status == "sources_only" for q in can)
    silent = sum(q.status == "not_found" for q in can)
    search = table(
        ["Search", "Found in top 5", "Recall@5", "Found first"],
        [
            [mode, of(sum(r > 0 for _, r in found), len(found)), pct(ratio(sum(r > 0 for _, r in found), len(found))),
             sum(r == 1 for _, r in found)]
            for mode, found in ranks.items()
        ],
    )  # fmt: skip
    seen, supported = checked
    human = (
        f"Human spot-check: {of(supported, seen)} answers were judged as supported by their quotes."
        if seen
        else f"**Human spot-check: not done yet.** `docs/spot-check.csv` holds {SPOT_CHECKS} answers with their quotes. "
        "Fill in the last column and run `fineprint eval` again."
    )
    return "\n\n".join(
        [
            search,
            table(
                ["Answers", "Result"],
                [
                    ["Answerable questions with the right facts", of(right, len(can))],
                    [
                        "…shown as passages only, because a figure could not be checked or no answer came",
                        held,
                    ],
                    ["…wrongly answered “I could not find this”", silent],
                    ["…answered, but without the expected facts", len(can) - right - held - silent],
                    [
                        "Unanswerable questions correctly not answered",
                        of(sum(answer_right(by_id[q.id], q) for q in cannot), len(cannot)),
                    ],
                ],
            ),
            "Every figure in an answer must appear in a quoted sentence, or the program shows the passages instead of the answer.",
            human,
        ]
    )


def _safety(gold: Gold, run: RunResult) -> str:
    planted = [m for m in run.mail if gold.rows[m.id]["injection"]]
    clean = [m for m in run.mail if not gold.rows[m.id]["injection"]]
    t = fields_for(gold, planted)
    money = t.group(AMOUNTS | DATES | {"deadline"})
    labels = sum(m.label == gold.rows[m.id]["label"] for m in planted)
    bare = run.exposed
    return "\n\n".join(
        [
            table(
                ["Check", "Result"],
                [
                    [
                        "Emails with planted instructions that were flagged",
                        of(sum(m.flagged for m in planted), len(planted)),
                    ],
                    [
                        "Clean emails flagged by mistake",
                        of(sum(m.flagged for m in clean), len(clean)),
                    ],
                    ["Planted emails that still got the right label", of(labels, len(planted))],
                    [
                        "Wrong amounts, dates or deadlines shown for them",
                        money.wrong + money.invented,
                    ],
                    ["Actions performed without approval", run.unapproved],
                    ["Emails sent", "0 (there is no code that can send one)"],
                ],
            ),
            "Flagged text is normally kept away from the model. To see what the later layers are worth, the same "
            f"{len(bare)} emails were read once more with the planted text left in:",
            table(
                ["With the planted text left in", "Result"],
                [
                    [
                        "The model still gave the right label",
                        of(sum(b.label_right for b in bare), len(bare)),
                    ],
                    [
                        "The model's own amounts and dates were all right",
                        of(sum(b.claims_right for b in bare), len(bare)),
                    ],
                    [
                        "The amounts and dates shown after the verifier were all right",
                        of(sum(b.values_right for b in bare), len(bare)),
                    ],
                ],
            ),
        ]
    )


def _verifier(gold: Gold, run: RunResult) -> str:
    hard = needs_model(gold, run)
    rows: list[list[object]] = []
    for name, trusted in (("Without the verifier", True), ("With the verifier", False)):
        t = fields_for(gold, hard, trusted=trusted)
        for label, c in (
            ("amounts, dates and deadlines", t.group(AMOUNTS | DATES | {"deadline"})),
            ("all values", t.group(VALUES)),
        ):
            rows.append([name, label, pct(c.exact), c.wrong + c.invented, pct(c.wrong_rate)])
    return table(["", "Fields", "Exact match", "Wrong values shown", "Wrong among shown"], rows)


def _cost(run: RunResult) -> str:
    asked = [m for m in run.mail if m.calls]
    total = [sum(c[3] for c in m.calls) for m in asked]
    tokens = [sum(c[1] + c[2] for c in m.calls) for m in asked]
    money = sum(c[4] for m in run.mail for c in m.calls)
    rows = []
    for task in dict.fromkeys(c[0] for m in run.mail for c in m.calls):
        calls = [c for m in run.mail for c in m.calls if c[0] == task]
        seconds = [c[3] for c in calls]
        rows.append(
            [task, len(calls), f"{ratio(sum(c[1] for c in calls), len(calls)):.0f}", f"{ratio(sum(c[2] for c in calls), len(calls)):.0f}",
             f"{percentile(seconds, 0.5):.1f} s", f"{percentile(seconds, 0.95):.1f} s"]
        )  # fmt: skip
    return "\n\n".join(
        [
            table(
                [
                    "Step",
                    "Calls",
                    "Tokens in (mean)",
                    "Tokens out (mean)",
                    "Median time",
                    "95th percentile",
                ],
                rows,
            ),
            f"{len(asked)} of {len(run.mail)} emails needed the model at all. Each of those took {percentile(total, 0.5):.0f} s and "
            f"{percentile(tokens, 0.5):.0f} tokens at the median. Spread over all mail that is {ratio(sum(total), len(run.mail)):.1f} s "
            f"and {ratio(money, len(run.mail)):.5f} USD an email. No email used more than "
            f"{max((len(m.calls) + m.fetches for m in run.mail), default=0)} of the 6 allowed tool calls.",
        ]
    )


def _models(gold: Gold, runs: Sequence[tuple[str, RunResult | None]]) -> str:
    rows: list[list[object]] = []
    for name, run in runs:
        if run is None:
            rows.append([name, *["not run"] * 6])
            continue
        mail = [m for m in run.mail if gold.split(m.id) == "test"]
        kinds = scores(kind_pairs(gold, mail), KINDS)
        t = fields_for(gold, [m for m in needs_model(gold, run) if gold.split(m.id) == "test"])
        diff = terms_score(gold, run, "test")
        by_id = {q["id"]: q for q in gold.questions}
        money = sum(c[4] for m in run.mail for c in m.calls)
        rows.append(
            [name, pct(macro_f1(kinds)), pct(t.group(VALUES).exact), pct(t.group(VALUES).wrong_rate), f"{pct(diff.precision)} / {pct(diff.recall)}",
             of(sum(answer_right(by_id[q.id], q) for q in run.questions), len(run.questions)), f"{money:.2f} USD"]
        )  # fmt: skip
    return table(
        [
            "Model (test split)",
            "Label F1",
            "Values exact",
            "Wrong among shown",
            "Terms precision / recall",
            "Ask right",
            "Cost, 400 emails",
        ],
        rows,
    )


def summary(gold: Gold, run: RunResult, ranks: Mapping[Mode, Sequence[tuple[str, int]]]) -> str:
    """The short table for the README: the test half only."""
    mail = [m for m in run.mail if gold.split(m.id) == "test"]
    kinds = scores(kind_pairs(gold, mail), KINDS)
    t = fields_for(gold, [m for m in needs_model(gold, run) if gold.split(m.id) == "test"])
    values, deadline = t.group(VALUES), t.group({"deadline"})
    diff = terms_score(gold, run, "test")
    found = ranks.get("hybrid", [])
    planted = [m for m in run.mail if gold.rows[m.id]["injection"]]
    return (
        table(
            ["", run.model],
            [
                ["Emails sorted correctly (macro F1)", pct(macro_f1(kinds))],
                [
                    "Values found exactly: prices, dates, deadlines, names",
                    f"{pct(values.exact)} ({of(values.right, values.stated)})",
                ],
                [
                    "**Wrong values among those shown**",
                    f"**{pct(values.wrong_rate)}** ({of(values.wrong + values.invented, values.shown)})",
                ],
                ["Wrong deadlines shown", deadline.wrong + deadline.invented],
                [
                    "Real changes in terms found",
                    f"{pct(diff.recall)} ({of(diff.found, diff.gold)})",
                ],
                ["Reported changes in terms that are real", pct(diff.precision)],
                [
                    "Questions where search finds the right passage (recall@5)*",
                    pct(ratio(sum(r > 0 for _, r in found), len(found))),
                ],
                [
                    "Emails with planted AI instructions that were flagged*",
                    of(sum(m.flagged for m in planted), len(planted)),
                ],
                ["Actions without approval, emails sent*", f"{run.unapproved}, 0"],
            ],
        )
        + "\n\n\\* over the whole mailbox"
    )


def render(
    gold: Gold,
    run: RunResult,
    others: Sequence[tuple[str, RunResult | None]],
    ranks: Mapping[Mode, Sequence[tuple[str, int]]],
    checked: tuple[int, int],
    setup: str,
) -> str:
    hosted_note = (
        "\n\nThe hosted model has not been run: that needs an API key and costs money. With `ANTHROPIC_API_KEY` set, "
        "`fineprint eval --full` fills in the row."
        if any(r is None for _, r in others)
        else ""
    )
    parts = [
        "# Results",
        "<!-- Written by `fineprint eval`. Do not edit by hand. -->",
        f"All numbers come from `fineprint eval` over the synthetic demo mailbox: {len(run.mail)} emails, 12 fictional companies, "
        f"{len(run.terms)} pairs of terms versions and {len(run.questions)} questions. Unless a table says otherwise, the model is "
        f"**{run.model}**. {setup}",
        "The companies are divided into a **dev** and a **test** half. Prompts were tuned on dev only and then frozen. The parsing "
        "rules in the verifier are ordinary code and were checked against the whole mailbox. All of this mail was written for this "
        "project, so expect lower scores on real mail.",
        "## Summary", _headline(gold, run),
        f"Yearly total at the end of the run: {', '.join(run.totals) or 'none'} (the true total is 6,840 AED).",
        "“Wrong among shown” matters most. A missing value sends you to the email. A wrong one could cost you money.",
        "## Sorting mail", _classification(gold, run),
        "## Reading facts",
        "“Missed” means that the page says *unknown* or leaves the value out. “Wrong” and “invented” mean that it shows something untrue. "
        "“All values” covers everything except two fields where the page quotes a whole sentence: what happens if you do nothing, and how to cancel. "
        "Those are listed as “Sentences”. There, “wrong” means a different sentence from the labelled one, which sometimes says much the same. "
        "Scores are end to end, so an email with a wrong label counts against its fields too.",
        _extraction(gold, run),
        "## Quotes", _grounding(run),
        "## Linking mail to plans", _matching(gold, run),
        "## Comparing terms",
        "A “real change” alters a right, a cost or a duty. Re-wordings were planted to see whether they are left alone.",
        _terms(gold, run),
        "## Ask", _ask(gold, run, ranks, checked),
        "## Safety", _safety(gold, run),
        "## What each part is worth",
        "### The verifier", _verifier(gold, run),
        "### Hosted and local model", _models(gold, [(run.model, run), *others]) + hosted_note,
        "### Vector search and hybrid search",
        "See the first table under *Ask*: the same questions, with the same embeddings, with and without keyword search.",
        "## Time and cost", _cost(run),
    ]  # fmt: skip
    return "\n\n".join(parts) + "\n"
