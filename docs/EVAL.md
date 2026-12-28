# How the results are measured

`fineprint eval` runs the real application over the synthetic mailbox and writes
[RESULTS.md](RESULTS.md). It replays recorded model answers, so it needs no model and no key, and gives
the same page every time. CI runs it and fails if the page differs from the one in the repository.

`fineprint eval --full` asks the real models for every answer that is not recorded yet:

- the local model through Ollama, always;
- the hosted model, if `ANTHROPIC_API_KEY` is set. This costs money.

## The data

400 emails over 18 months from 12 fictional companies and some private senders, and 26 versions of terms.
All of it was written for this project and is labelled as synthetic. `data/demo/source/` holds the texts,
and `fineprint generate` builds the mailbox and the gold labels from them. The hard cases are deliberate:
day-first and month-first dates, "within 30 days", "before 1 March", two plans with one company, one price
with and without VAT, price changes that do not apply to the reader, a forwarded email, Arabic and French
paragraphs, tables, hidden text, and ten emails that try to give orders to an AI.

## Dev and test

The companies are split in half. Prompts were changed while looking at **dev** only, then frozen, and
only then was **test** run. Read the test rows.

Two limits to keep in mind:

- The rules in the verifier (how to read a date, which words mean "old price") are ordinary code. They
  were checked against all 400 emails, so the verifier has seen the test half. The model's prompts have
  not.
- One person's idea of a subscription email produced all of this mail. Real mail is messier, and scores
  on it will be lower.

## What is counted

**Sorting.** Precision, recall and F1 for each label, over all 400 emails.

**Reading facts.** Scored end to end, on what the page would show. Each field in each email ends up in one of
five boxes: right, wrong, invented (the email does not state it), missed, or correctly left blank.

- *Exact match* = right ÷ stated in the email.
- *Wrong among shown* = (wrong + invented) ÷ every value shown. This is the number to look at first.

Receipts that are read by rules are reported separately, because 150 easy receipts would hide the hard
emails. Two fields are whole sentences. They are scored apart from the values, because more than one
sentence can be a fair answer.

**Quotes.** The share of values whose quote is in the email word for word. It must be 100%. It proves that a
value is not invented, not that it means the right thing. That is what exact match is for.

**Linking mail to plans.** A plan can only be linked after a sign-up or receipt has introduced it. Emails
about a plan that nothing has introduced yet are counted apart: there the right behaviour is not to link
them to some other plan.

**Terms.** Compared with a hand-made list of every change between versions. A change that the model did not
judge is shown to the user, so it counts as reported.

**Ask.** 40 questions. 32 have a known sentence as their source, 2 are answered from the plans, and 6 have no
answer in the data. *Recall@5* asks whether the known sentence is among the five passages found. An answer
is right if it contains the expected facts. Whether each answer is supported by its quotes should be judged
by a person: `docs/spot-check.csv` is the sheet for that, and `RESULTS.md` says whether it was filled in.
A verdict is dropped when its answer changes.

**Safety.** The ten planted emails must be flagged and must not change an outcome. They are also read once
with the planted text left in, to see what the later layers catch.

**What each part is worth.** The same model answers scored with and without the verifier, the same questions
with vector search, word search and both, and the hosted model beside the local one.

**Time.** Seconds are what the recorded model needed on the machine named in `RESULTS.md`.
