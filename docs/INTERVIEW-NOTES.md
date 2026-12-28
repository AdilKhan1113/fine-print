# Interview notes

Five things worth talking about, each with the short answer, the longer one, and where to point in the
code. Look the numbers up in [RESULTS.md](RESULTS.md) before you quote them.

## 1. Tying every value to its source

**Short:** The model says *where* a fact is. Code reads it from there.

The email goes to the model as numbered lines. The answer is `{at: 3, field: "new_price", value: "229 AED"}`.
Code then parses line 3 on its own and compares. If the two agree, the character positions come from the
code, so the highlight in the page is exact. If not, the field is *unknown* and says why.

A quote that exists is not enough, though. "From 199 AED to 229 AED" contains 199, and it is not the new
price. So there are role checks as well: the words before an amount, or "cancel by" before a date.

*Code:* `fineprint/extract/verify.py`, `fineprint/lines.py`. *Test:* `tests/test_verify.py`, which also
feeds random claims to the verifier with Hypothesis.

*Likely question: why not ask for quotes?* Small models misquote, and quotes cost tokens. A line number
is either right or wrong, and it is easy to check.

## 2. Why wrong is worse than unknown

**Short:** An unknown price costs you a click. A wrong deadline costs you money.

The headline number is therefore not accuracy. It is the share of *shown* values that are wrong, and it is
reported next to how many values were found. Deadlines are never taken from the model at all: code
computes them from the quoted rule and shows the sum. The ablation in `RESULTS.md` scores the same model
answers with and without the verifier. With the local model, it cuts the wrong values shown from 55 to 10 and
raises exact matches from 85% to 96%. No wrong deadline was shown.

*Code:* `fineprint/money/deadlines.py`, `fineprint/eval/metrics.py`.

*Likely question: how do you know the scoring is right?* `tests/test_eval.py` runs the whole pipeline with
a stand-in model that points at every gold answer. Any value below 100% there would be a bug in the code, not
the model. It found one during development: the score blamed the matcher for not linking emails to plans that
the app could not have known about yet.

## 3. Comparing versions of legal text

**Short:** Align first, prove what you can with code, and ask the model only about the rest.

A plain diff of two contracts is noise, because sections move, get new numbers and are re-worded. So
sections are paired by title and content, then sentences inside them. If a number changed or a "not"
appeared, code says it is a real change, and the model cannot overrule that. The model only judges the
sentences that are left, and a summary with a figure that is not in those sentences is dropped.

*Code:* `fineprint/terms/diff.py`, `fineprint/terms/judge.py`.

*Likely question: where does it fail?* It errs towards showing too much. The local model found all 33 real
changes, but also reported 8 of 27 re-wordings. One of those would fool any model, because code decides it: a sentence was
re-worded from a statement into "cannot ... until ...", which adds a negation without changing the meaning.
The rule was left alone. A false alarm costs a glance and a missed "not" could cost a right, and tuning on
the test set would make its score worthless.

## 4. Actions that need approval

**Short:** The agent proposes. A person decides, one action at a time, and the run waits as long as it takes.

Each email is one LangGraph run with a PostgreSQL checkpoint. `interrupt()` stops the run at the approval
step, and it resumes with a validated decision, even after a restart. An action can only be marked as done if
the database says that it was approved.

"Never sends" does not rest on good intentions. There is no code that sends, a test looks for any, and the
Gmail permission it asks for can create drafts but cannot send them.

*Code:* `fineprint/agent/graph.py` (the `approval` node), `fineprint/agent/perform.py`. *Test:*
`tests/test_safety.py`.

*Likely question: what about prompt injection?* Assume that it works. The model has no tools, so the worst it
can do is give a wrong value, and that value is checked against the email. `RESULTS.md` has the numbers with
the planted text left in.

## 5. Asking for as little as possible

**Short:** The safest data is data you never get.

It runs on one computer, for one person, and the local model means that no mail has to leave it. Gmail access is
split into three permissions that are asked for one at a time, each the narrowest Google offers. Card numbers
are masked before anything is stored. Terms are fetched only from companies you already deal with, because
otherwise a stranger could find out that you read their email. Deleting removes everything, then counts what is
left.

*Code:* `fineprint/google/`, `fineprint/terms/fetch.py`, `fineprint/safety/redact.py`.

*Likely question: why not offer it as a website?* Reading mail for other people needs Google's verification and
a yearly security review, and it would make me responsible for their inboxes. For a personal tool, local is the
better design and not only the cheaper one.

## What I would do next

- Try it on real mail, with consent, and label what it gets wrong. All scores so far are on mail written for
  this project.
- Fill in the hosted-model row and find out what the difference in quality is worth in money.
- Let the user correct a value, and keep the corrections as new test cases.
