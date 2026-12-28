# Architecture

One Python process, one PostgreSQL database and one web page, all on the user's computer.

```mermaid
flowchart LR
  subgraph Sources
    D[Demo mailbox]
    F[.mbox / .eml]
    G[Gmail, read only]
  end
  D & F & G --> I[Ingest<br/>clean text, no remote content,<br/>card numbers masked]
  I --> P[(PostgreSQL + pgvector)]
  P --> A[Agent graph<br/>one run per email]
  A --> P
  M[Model<br/>local, hosted or recorded] <--> A
  T[Terms page<br/>linked by the sender] --> A
  P --> W[Web page on 127.0.0.1]
  W -- approve, edit, reject --> A
  A -- approved only --> O[.ics, .eml,<br/>Gmail draft, calendar entry]
```

| Folder | What it does |
|---|---|
| `ingest` | Reads mail, removes HTML, tracking pixels and card numbers, drops duplicates by Message-ID |
| `classify` | Free pre-filter, then the model picks one of nine labels |
| `extract` | Asks the model where the facts are, then verifies them |
| `money` | Amounts, billing periods, dates, deadlines. Integers and calendar rules, no model |
| `plans` | The user's plans, learned from sign-ups and receipts, and matching mail to them |
| `terms` | Fetches, splits, aligns and compares versions of terms |
| `rag` | Hybrid search and "Ask" |
| `agent` | The LangGraph graph, approvals, impact, digest |
| `actions` | Calendar files and draft emails |
| `safety` | Injection screen, redaction |
| `google` | Optional Gmail and Calendar, encrypted tokens |
| `eval` | Scores everything and writes `RESULTS.md` |
| `api`, `web/` | The local web API and the page |

## The graph

Each email is one run. Its id is the thread id, so a run can pause for days and carry on after a
restart from its checkpoint in PostgreSQL.

```mermaid
stateDiagram-v2
  [*] --> screen
  screen --> classify
  classify --> extract: about a subscription
  classify --> finish: anything else
  extract --> verify
  verify --> match_plan
  match_plan --> diff_terms
  diff_terms --> assess: a price, terms, renewal or trial notice
  diff_terms --> finish: a receipt, sign-up or cancellation
  assess --> propose
  propose --> approval
  approval --> perform: approved
  perform --> approval
  approval --> approval: rejected, or one of several answered
  approval --> assess: the user said which plan it is
  approval --> finish: nothing left to answer
  finish --> [*]
```

`approval` calls LangGraph's `interrupt()`. The run stops there until the user answers one question:
approve or reject this action, or say which plan the email means. Anything else is refused. Only
`perform` can do something outside the database, and it reads the approval from the database again
before it does.

## Why the verifier sits after the model

A model is good at finding the sentence with the new price. It is unreliable at copying numbers, at
reading `03/04/2027`, and at working out "30 days from this notice". So **the model points and code
reads**. The email goes in as numbered lines. The model answers "line 3, new price, 229 AED". Code
parses line 3 itself and compares. It also checks the role: "from 199 AED to 229 AED" cannot give 199
as the new price, and a date behind "cancel by" cannot be the day the change starts.

If anything disagrees, the field becomes *unknown* with a reason. A missing price makes the user open
the email. A wrong one could make them miss a deadline. `RESULTS.md` shows what this step is worth, with
the same model answers scored with and without it.

Deadlines are never taken from the model. It points to the rule, and code does the sum: "within 30 days"
is counted from the email's date, "before 1 March" means 28 February, and business days skip the user's
weekend. The page shows the calculation.

## Comparing terms

1. Split both versions into sections by headings and numbering.
2. Pair sections by title and content, so renumbering and moving are not changes.
3. Pair sentences inside each section. Identical ones are dropped.
4. Code proves what it can: a changed number, a new "not", a sentence that came or went.
5. The model judges only the sentences that are left, six at a time: does this change what the reader
   may do, must do or pays? It gives a category and one plain sentence.

The model can never overrule step 4. A summary that contains a figure which is not in the sentences
themselves is thrown away, and the page shows the sentences only.

## Why the agent proposes and never acts

The costs are lopsided. An unnecessary reminder costs one click to reject. A cancellation email sent by
mistake can cost a phone number or a price that is no longer offered. So the last step is always the
user's, and this is built in three layers:

- **Code:** there is no function that sends mail. A test searches the source for ways to send.
- **Database:** an action can only be marked as done if it was approved first.
- **Google:** the draft permission (`gmail.drafts.create`) cannot send, even if this code tried to.

## Ask

Terms and emails are cut into passages. A question runs two searches, by meaning (pgvector) and by words
(PostgreSQL full-text), joined by reciprocal rank fusion. Old terms are left out unless the question
asks about the past. The model gets the best five passages as numbered lines and must name the lines it
used. If a figure in the answer is not in those lines, the answer is dropped and the passages are shown.
