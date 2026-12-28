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
