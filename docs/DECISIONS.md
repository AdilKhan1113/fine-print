# Decisions

Newest at the bottom. Each entry: what, why, and what would change my mind.

## D1. Versions are pinned exactly (checked 28 December 2026 against PyPI and npm)

Python 3.12, langgraph 1.3.6, langchain-core 1.9.7, langchain-anthropic 1.9.3, langchain-ollama
1.2.0, psycopg 3.3.11, pgvector 0.5.1, FastAPI 0.169.1, Pydantic 2.14.4. `uv.lock` and
`package-lock.json` hold the full set.

Surprises while reading current docs:

- `interrupt()` in LangGraph now takes a `response_schema` (since 1.2.12) and validates what a human
  sends back. Approval decisions use it, so a malformed decision raises instead of slipping through.
- `ChatAnthropic.with_structured_output` defaults to tool calling. Current Claude models reject a
  *forced* tool call, so the library quietly drops the forcing for them and a reply can then come back
  without one. The code asks for `method="json_schema"`, which constrains the reply itself.
- `langchain` itself (agents, chains) is not needed. The project depends on `langchain-core`, the two
  provider packages and the text splitters.

## D2. Gmail and Calendar scopes

Read from Google's live discovery documents (Gmail revision 20261214, Calendar 20261216):

- `gmail.messages.readonly` to read. Narrower than `gmail.readonly`, which also exposes settings.
- `gmail.drafts.create`, requested separately and only when the user turns drafts on. `drafts.send`
  does **not** accept it, so a token from this app cannot send mail.
- `calendar.app.created`: can only touch calendars this app created, not the user's own.

## D3. PostgreSQL with pgvector for everything

One database for messages, plans, changes, terms, vectors, audit log and LangGraph checkpoints. A
transaction can then cover "approve action, write audit row", and "delete everything" is one place.
SQLite with sqlite-vec would be lighter for a single user; Postgres was asked for and gives proper
full-text ranking for hybrid search.

## D4. Raw SQL through psycopg, no ORM

About a dozen tables with a few queries each, and the hybrid search is SQL anyway.

## D5. Embeddings: all-MiniLM-L6-v2 through ONNX Runtime

86 MB, runs on CPU, no PyTorch. The file comes from the archive the Chroma project publishes on S3
and is checked against a pinned SHA-256. The Docker image bakes it in, so the demo runs offline.

## D6. Fictional providers

Halyra, Ironfern, Plumvue, Ottermoon, Wavelark, Stowpebble, Sandquill, Nibblewagon, Draftwhistle,
The Morning Quillet, Parlapatch and Loftberry. Each was searched for on 28 December 2026 with no
matching company found. All domains end in the reserved `.example`.

## D7. The model answers with line numbers, not quotes

Copying a quote costs tokens and small models misquote. Emails are split into numbered lines and the
model returns `{at, field, value}`. Code owns the character offsets, so a highlight is always exact.
Two fields are whole sentences ("what happens if you do nothing", "how to cancel"). For those the
model returns only a line number, as a required answer of its own, because in the list the local
model kept forgetting them.

Three things learned from the 4-billion-parameter local model, on the dev split:

- A wide form with twelve nullable fields came back almost empty. A list of facts is filled well.
- A list without a maximum length can loop until the token limit. The list is capped.
- Ollama sorts schema fields by name before constraining the output. Fields are named so that the
  line number comes first alphabetically too: finding the sentence before reading it works better.

## D8. When the verifier puts a wrong line number right

It accepts a value from another line in only two cases. A plan name is the same wherever it stands,
so it is taken from the first line that has it word for word. An amount is taken from another line if
that is the only place in the email with that amount and the words before it say outright that it is
the old, or the new, price. Everything else stays unknown.

## D9. Receipts are read by rules

A receipt is a small, regular text, and most mail about subscriptions is receipts. Rules read them for
free. When the rules are not sure, the model gets the email.

## D10. Flagged text is withheld from the model

A paragraph that speaks to an AI is shown to the user and kept out of prompts and out of the search
index. This is a tripwire, not the defence: `RESULTS.md` also reports what happens when the text is
left in.

## D11. The demo and CI replay real model answers

`data/recordings/` holds the answers a real local model gave, keyed by a hash of the exact prompt and
schema. Editing a prompt therefore invalidates its recordings instead of serving stale ones, and
`fineprint eval --full` fills the gaps. Nothing in that file is written by hand. For a prompt with no
recording, "Ask" says so and shows the closest passages.

## D12. Local model: Qwen 3.5, 4 billion parameters, 4-bit

It fits in 4 GB of memory and runs without a graphics card. In this build it was pulled from Docker
Hub (`ai/qwen3.5:4b-q4_K_M`), because the build environment could not reach Ollama's own registry. The
README uses Ollama's name for it, `qwen3.5:4b`. If the two ever differ in quantisation, scores may
differ slightly.

## D13. Hosted model: Claude Opus 5.6, effort `low`, off by default

It is only used when the user picks it and sets their own `ANTHROPIC_API_KEY`. This model requires
30-day data retention at Anthropic, so it is not available to organisations with zero data
retention. `PRIVACY.md` says so. `FINEPRINT_ANTHROPIC_MODEL` changes the model.

## D14. Drafts are templates

A model could write warmer emails. It could also invent an account number or a legal threat, and a
letter in the user's name is the last place for that. Drafts are filled from verified facts only.

## D15. What counts as a tool call

The limit is six per message. Anything that leaves the process counts: a model call or fetching a terms
page. Database reads do not.

## D16. The digest is computed when it is opened

The spec allows a weekly digest in the app, as an `.eml`, or as a Gmail draft to oneself. The app shows
it and offers the `.eml`. It does not create Gmail drafts by itself, because that would be an action
nobody approved.

## D17. Terms are fetched only for companies the user already has a plan with

Otherwise anyone could find out that an address is read by sending it a "terms" link. Links are also
limited to the sender's own site over https, with public addresses only and size and time limits.

## D18. FastAPI: telemetry off, body size limited

FastAPI 0.169 can export traces if `OTEL_*` variables happen to be set on the machine. For an app that
handles private mail that is switched off in code. The new `max_body_size` limits requests to 1 MB,
and 200 MB for a mail import.

## D19. Google sign-in asks for one permission at a time

Reading, saving drafts and adding reminders are three buttons and three scopes. The key for the stored
token lives in the system keyring. A container has none, so Gmail needs a native run, or the opt-in
`FINEPRINT_KEY_FILE`, which is weaker because the key then sits on the same disk as the data.

## D20. Web page

React without a component library or state library; five screens do not need one. `oxlint` instead of
ESLint, because typescript-eslint does not support TypeScript 7 yet. Playwright 1.63.0. The cost chart
has a slider on top, so the values can be read with the keyboard, and the same data as a table. Python
counts code points and JavaScript counts UTF-16 units, so highlights are cut by code point: otherwise
one emoji shifts every highlight after it.

## D21. A gold label was corrected during development

The Halyra welcome email says "First bill: 1 September 2025". The first version of the gold data had no
renewal date for it. The model found it, and it was right, so the label was fixed. It is on the dev
split and is the only label changed after a model had seen the data.

## D22. The pre-filter does not tell marketing from other mail

It only decides that an email needs no work. In the label scores those two therefore count as one
class, "nothing to act on". The confusion matrix still shows them apart.

## D23. What changed after the test half had been run

One verifier rule. On the dev split, "new version" had been accepted as the name of a plan, so a plan name must now
contain a capital letter or a digit. The test scores are the same with and without it. Mistakes that only show on
the test half are listed in `RESULTS.md` and were left as they are, because fixing them one by one would turn the
test half into a second dev half.

## D24. A model that is away is not a model that is wrong

A useless answer makes a field unknown. A model that cannot be reached leaves the email unread, and the page offers
to try again. After three such emails in a row the app stops trying.

## D25. The demo and the user's own mail live in separate database schemas

`fineprint_demo` and `fineprint`. Deleting one does not touch the other, and synthetic mail can never end up in a
real yearly total.
