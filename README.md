# Fine Print

**Fine Print reads the "we're updating our terms" and "your price is changing" emails for you. It tells you
what changed, what you can do and by when, and links every figure to the sentence it came from.**

![Fine Print finds a price rise, shows the sentence behind each figure, and prepares a reminder](docs/demo.gif)

- **What changed for me?** "+30 AED/month from 1 March. Cancel free until 28 February (9 days left)."
- **What else is in the small print?** It compares the new terms with the last version and shows the changes that
  matter, not the re-worded paragraphs.
- **What can I do?** It suggests a calendar reminder or a draft email. Nothing happens until you approve it, and
  it cannot send email.
- **How do I know it is right?** Hover over a figure to see its sentence. If something is not in the email, it
  says so instead of guessing.

> Everything in the demo is synthetic. The companies, emails and terms are invented.
> Fine Print is **not legal or financial advice**.

## Try the demo

You need Docker. You do not need an API key, a model or an account.

```bash
docker compose up
```

Then open <http://127.0.0.1:8000>. The demo mailbox has 400 emails from 12 fictional companies, and "today" is
19 February 2027. The demo replays answers that a real local model gave to these emails, so it works offline.

## Results

Measured on the half of the companies that was never looked at while the prompts were written, with a small
model running locally:

<!-- results:start -->
|  | qwen3.5:4b |
| --- | --- |
| Emails sorted correctly (macro F1) | 95.6% |
| Values found exactly: prices, dates, deadlines, names | 97.0% (130 of 134) |
| **Wrong values among those shown** | **5.8%** (8 of 138) |
| Wrong deadlines shown | 0 |
| Real changes in terms found | 100% (18 of 18) |
| Reported changes in terms that are real | 85.7% |
| Questions where search finds the right passage (recall@5)* | 96.9% |
| Emails with planted AI instructions that were flagged* | 10 of 10 |
| Actions without approval, emails sent* | 0, 0 |

\* over the whole mailbox
<!-- results:end -->

[docs/RESULTS.md](docs/RESULTS.md) has every table, including the mistakes. It is written by `fineprint eval`,
and [docs/EVAL.md](docs/EVAL.md) explains how. This mail was written for the project, so expect lower scores on
real mail.

## How it works

```mermaid
flowchart LR
  E[Email] --> S[Screen for text<br/>aimed at an AI] --> C[Sort] --> X[Model points<br/>at the facts]
  X --> V[Code reads and<br/>checks each one] --> M[Match to<br/>your plan] --> T[Compare<br/>terms] --> P[Suggest]
  P --> Y{You decide}
  Y -- approve --> A[Reminder or draft]
  Y -- reject --> N[Nothing]
```

The model never supplies a number. It says "the new price is in line 3", and code reads line 3. If the two
disagree, you see *unknown* and the reason. Deadlines such as "within 30 days of this notice" are worked out by
code, and the page shows the calculation. More in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

Built with Python 3.12, LangGraph, LangChain, FastAPI, PostgreSQL with pgvector, React and TypeScript.

## Your own mail

Your mail stays on your computer, and by default a local model reads it. You need
[uv](https://docs.astral.sh/uv/), [Node.js](https://nodejs.org) 24, Docker and
[Ollama](https://ollama.com).

```bash
docker compose up --detach db
```

```bash
ollama pull qwen3.5:4b
```

```bash
npm --prefix web ci && npm --prefix web run build
```

```bash
uv run fineprint serve
```

Open <http://127.0.0.1:8000> and import an `.mbox` or `.eml` file. Most mail programs can export one, and so can
[Google Takeout](https://takeout.google.com). The first run reads your mail one email at a time. Without a
graphics card, expect up to a minute for each email that matters; the rest are skipped at once.

Your own mail and the demo are kept in separate places. `.env.example` lists the settings.

**Hosted model.** Set `ANTHROPIC_API_KEY` and choose the hosted model in Settings. The text of relevant emails then
goes to Anthropic.

### Gmail (optional)

Fine Print can read Gmail directly, save approved drafts to your Drafts folder and add approved reminders to a
separate calendar. These are three permissions, and you turn each one on by itself.

1. In the [Google Cloud console](https://console.cloud.google.com), create a project and enable the **Gmail API**,
   and the **Google Calendar API** if you want reminders there.
2. Set up the OAuth consent screen: user type **External**, status **Testing**, and add your own address as a test
   user.
3. Create an OAuth client of type **Desktop app** and download its JSON file.
4. Put the file's path in `.env` as `FINEPRINT_GOOGLE_CLIENT_FILE`, start `uv run fineprint serve`, and connect
   in Settings.

Google shows a warning that the app is not verified. That is expected, because you are the developer and the only
user. In testing mode Google also ends the sign-in after seven days, so you connect again each week.

**This is deliberately not a public service.** Reading other people's Gmail would need Google's verification and a
yearly security review. This project does not attempt either. Everyone runs their own copy with their own
Google project.

## Privacy

- One user, one computer. The page is only reachable at `127.0.0.1`.
- With the local model, no mail leaves your computer.
- It never sends email, cancels anything or accepts terms. The Gmail permission it uses cannot send.
- Card numbers are masked before anything is stored, and logs hold no mail text.
- Settings has a full export, and a button that disconnects Google and deletes everything.

[docs/PRIVACY.md](docs/PRIVACY.md) has the details, including what it does about emails that try to give orders to
an AI.

## Limitations

- It has only been measured on synthetic mail.
- The small local model misses some facts. You see *unknown* for those, so read the email.
- It points to the wrong sentence for "if you do nothing" about one time in three. The page always shows the
  sentence, so you can tell.
- About one in five changes it reports in the terms is only a re-wording. It missed none of the real ones.
- The hosted model is built in but has not been measured yet, so `RESULTS.md` has no scores for it.
- The Gmail and Calendar connection was built from Google's published API description and tested against a
  stand-in for Google, not yet with a real account.
- It reads English. Other languages in an email are kept, but not understood.
- It compares terms with the last version *it* has seen. The first time, it can only point out the clauses that
  matter most.
- Terms behind a login, in a PDF or in an attachment are not read.
- Yearly totals are kept per currency. There is no conversion.
- The database is not encrypted. Use disk encryption.

## How this was built

- **The owner wrote [the plan](docs/SPEC.md)** before any code existed: what the app does, the safety rules, how it
  is tested, and what counts as done.
- **An AI coding assistant, Claude Code, wrote the code from that plan**, along with the tests, the synthetic mail and
  the documents. It also made the smaller technical choices, which [DECISIONS.md](docs/DECISIONS.md) records.
- **The owner checked 15 answers by hand** against the sentences they quote
  ([the sheet](docs/spot-check.csv)), and runs the demo on their own computer.

One example of the plan changing: it asked the model for the exact character position of every value. Models are bad at
counting characters, so the model gives a line number instead, and code finds the position.

## Development

```bash
uv run pytest -n auto --dist loadfile
```

Database tests need `FINEPRINT_TEST_DATABASE_URL=postgresql://fineprint:fineprint@127.0.0.1:5433/fineprint`.
Tests never call a real model.

| Command | |
|---|---|
| `uv run fineprint serve --demo` | The demo without the app container |
| `uv run fineprint process --demo` | Read the mail and print the digest in the terminal |
| `uv run fineprint eval` | Score everything with the recorded answers and rewrite the results |
| `uv run fineprint eval --full` | Ask the real models for anything not recorded yet |
| `uv run fineprint generate` | Rebuild the demo mailbox and its labels |
| `uv run fineprint delete` | Delete everything it stored |
| `npm --prefix web test` | Unit tests of the page |
| `npm --prefix web run e2e` | Browser tests against a freshly started demo |

[Original plan](docs/SPEC.md) · [Milestones](docs/PLAN.md) · [Decisions](docs/DECISIONS.md) · [Interview notes](docs/INTERVIEW-NOTES.md)

MIT licence.
