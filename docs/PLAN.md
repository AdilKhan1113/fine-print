# Plan

This is the working plan for the build. The owner's original plan is in [SPEC.md](SPEC.md).

Fine Print reads "we're updating our terms", "your price is changing" and "your membership renews
soon" emails and answers: what changed for me, what can I do and by when, and what else moved in the
small print. Every figure it shows links to the sentence it came from, or is shown as unknown.

## Milestones

| | Scope | Exit check |
|---|---|---|
| M1 | Synthetic mailbox, terms versions, gold labels, `.mbox`/`.eml` import, normalisation | `fineprint import data/demo/mailbox.mbox` loads every message; tests pass |
| M2 | Model layer, pre-filter, classification, extraction, verifier, money and dates | Extraction metrics in `RESULTS.md`; a test proves no unverified value survives |
| M3 | Plans registry, matching, terms snapshots, alignment, clause changes | Diff precision/recall reported; re-wording mostly not flagged |
| M4 | LangGraph graph, approvals, `.ics`, drafts, digest, "Ask" | Graph tests pass; an approved reminder yields a valid `.ics` |
| M5 | Gmail connector, optional calendar, all UI screens | Playwright demo passes |
| M6 | Full evaluation with ablations, docs, `docker compose up` | Deliverables checklist |

**Status:** all six milestones are built and their checks pass, and the owner has done the human spot-check
of 15 answers (`docs/spot-check.csv`). Two things are open: trying the Gmail connection with a real account,
and scoring the hosted model, which needs an API key.

## The one design rule

**The model points; code reads.** A language model is good at finding the sentence that states the
new price. It is unreliable at copying numbers, resolving `03/04/2027`, or working out "30 days from
this notice". So the email is split into numbered lines, and the model returns a value *and the number
of the line it came from*. Code then parses the amount or date out of that line and compares. Disagreement means
`unknown`, with a reason. Deadlines are never taken from the model: code computes them from the
quoted rule and shows the arithmetic.

## Parts of the spec I think are wrong or incomplete, and what I did

1. **"Every field carries character offsets" – not from the model.** Models cannot count characters
   reliably. The model returns a line number; code finds the value in that line and records the offsets. A quote that
   is not in the message fails verification.
2. **"Grounding should be 100%" is weaker than it sounds.** The verifier proves that a value appears
   in its quoted span. It does not prove the span plays the right *role*: "1 March" may be the date
   the price changes, not the last day to cancel. I added role checks (a deadline quote must contain
   deadline wording, "before 1 March" means 28 February) and I report **wrong-value rate**
   separately, because grounding alone would hide this failure.
3. **"Drafts-only or compose scope".** `gmail.compose` can *send*. Google's current discovery
   document lists `gmail.drafts.create`, which creates drafts and cannot send, and
   `gmail.messages.readonly`, which is narrower than `gmail.readonly`. I use those two, so "never
   sends" is enforced by Google as well as by this code.
4. **"At most 6 tool calls per message" assumes a free-roaming agent.** The spec's graph is a fixed
   workflow with branches, which is the right shape here: money and deadlines should not depend on
   which tool a model felt like calling. The budget still applies and is enforced (tool calls, tokens
   and seconds per message), but the model never picks the next step.
5. **"Demo works offline" conflicts with "no recorded brains".** A fresh `docker compose up` has no
   API key and no local model. The demo therefore *replays* responses recorded from a real model run
   over the demo mailbox. The UI says so. If a recording is missing the app reports it; it never
   makes an answer up.
6. **Evaluation on data written by the prompt author is optimistic.** The gold set is split by
   provider into `dev` (used while writing prompts) and `test` (not looked at until the prompts were
   frozen). Results are reported for both. It is still synthetic, and real mail will be messier.
7. **"Human spot-check of 15 answers by the owner"** can only be done by the owner. The code prepares
   the sheet and reads it back; `RESULTS.md` says that it is not done until it is filled in.
8. **One yearly total across currencies would need exchange rates.** Totals are shown per currency.
9. **A demo inbox needs a fixed "today".** Demo mode pins the clock to 19 February 2027 and shows it.

## Risks

| Risk | Mitigation |
|---|---|
| A wrong deadline is shown with confidence | Verifier, role checks, `unknown` over guess, wrong-value rate as headline metric |
| Prompt injection in emails or terms | Content is delimited as data; the model has no tools; a deterministic screen flags attempts; an injection can at worst corrupt a field that is then re-checked against the text |
| Fetching a terms link hits an internal address (SSRF) | HTTPS only, public addresses only, same site as the sender, few redirects, size and time limits |
| Small local model is not good enough | Measure it; the verifier turns many of its mistakes into `unknown`; hosted model is one setting away |
| Library drift | Exact pins, versions and surprises in `DECISIONS.md` |
| Private mail in logs or in the repository | Redaction filter on every logger; card numbers masked at import; `var/` is git-ignored |
| Re-worded clauses reported as changes (alarm fatigue) | Sentence alignment, a guard for changed numbers and negation, and a dedicated false-alarm metric |

## What I am not building

Sending email, cancelling anything, accepting terms, bank feeds, multi-user hosting, legal advice.
