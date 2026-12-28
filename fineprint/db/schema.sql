-- Fine Print schema. Applied on start; every statement is safe to run again.
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;

CREATE TABLE IF NOT EXISTS messages (
  id            text PRIMARY KEY,
  sent_at       timestamptz NOT NULL,
  notice_at     timestamptz NOT NULL,
  origin_name   text NOT NULL,
  origin_domain text NOT NULL,
  subject       text NOT NULL,
  data          jsonb NOT NULL,
  label         text,
  confidence    text,
  method        text,
  flags         jsonb NOT NULL DEFAULT '[]',
  usage         jsonb,
  processed_at  timestamptz
);
CREATE INDEX IF NOT EXISTS messages_sent ON messages (sent_at);

CREATE TABLE IF NOT EXISTS plans (
  id            text PRIMARY KEY,
  provider      text NOT NULL,
  domain        text,
  name          text NOT NULL,
  hint          text,
  price_minor   bigint,
  currency      text,
  period        text,
  renewal_date  date,
  status        text NOT NULL DEFAULT 'active' CHECK (status IN ('trial', 'active', 'cancelled')),
  origin        text NOT NULL DEFAULT 'detected' CHECK (origin IN ('detected', 'manual')),
  confirmed     boolean NOT NULL DEFAULT false,
  needs_review  boolean NOT NULL DEFAULT false
);

CREATE TABLE IF NOT EXISTS plan_events (
  id            bigserial PRIMARY KEY,
  plan_id       text NOT NULL REFERENCES plans ON DELETE CASCADE,
  message_id    text REFERENCES messages ON DELETE CASCADE,
  day           date NOT NULL,
  kind          text NOT NULL,
  price_minor   bigint,
  currency      text,
  period        text,
  UNIQUE NULLS NOT DISTINCT (plan_id, message_id, kind)
);

CREATE TABLE IF NOT EXISTS changes (
  id            bigserial PRIMARY KEY,
  message_id    text NOT NULL UNIQUE REFERENCES messages ON DELETE CASCADE,
  plan_id       text REFERENCES plans ON DELETE SET NULL,
  match         jsonb NOT NULL,
  label         text NOT NULL,
  extraction    jsonb NOT NULL,
  impact        jsonb NOT NULL,
  urgency       text NOT NULL,
  act_by        date,
  terms         jsonb,
  status        text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'past', 'done'))
);

CREATE TABLE IF NOT EXISTS terms_snapshots (
  id            bigserial PRIMARY KEY,
  domain        text NOT NULL,
  url           text NOT NULL,
  title         text NOT NULL,
  fetched_at    timestamptz NOT NULL,
  message_id    text REFERENCES messages ON DELETE CASCADE,
  sha256        text NOT NULL,
  sections      jsonb NOT NULL,
  UNIQUE (domain, sha256)
);

CREATE TABLE IF NOT EXISTS actions (
  id            text PRIMARY KEY,
  change_id     bigint NOT NULL REFERENCES changes ON DELETE CASCADE,
  kind          text NOT NULL CHECK (kind IN ('reminder', 'draft_cancel', 'draft_keep_price', 'review_plan')),
  payload       jsonb NOT NULL,
  status        text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected', 'done', 'failed')),
  decided_at    timestamptz,
  result        jsonb
);

CREATE TABLE IF NOT EXISTS chunks (
  id            bigserial PRIMARY KEY,
  source_kind   text NOT NULL CHECK (source_kind IN ('message', 'terms')),
  message_id    text REFERENCES messages ON DELETE CASCADE,
  snapshot_id   bigint REFERENCES terms_snapshots ON DELETE CASCADE,
  title         text NOT NULL,
  provider      text NOT NULL,
  day           date NOT NULL,
  current       boolean NOT NULL DEFAULT true,
  body          text NOT NULL,
  embedding     public.vector(384) NOT NULL,
  words         tsvector GENERATED ALWAYS AS (
                  setweight(to_tsvector('english', provider || ' ' || title), 'A') ||
                  setweight(to_tsvector('english', body), 'B')) STORED
);
CREATE INDEX IF NOT EXISTS chunks_words ON chunks USING gin (words);

CREATE TABLE IF NOT EXISTS audit_log (
  id            bigserial PRIMARY KEY,
  at            timestamptz NOT NULL DEFAULT now(),
  event         text NOT NULL,
  detail        jsonb NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS tokens (
  name          text PRIMARY KEY,
  sealed        bytea NOT NULL,
  scopes        jsonb NOT NULL
);

CREATE TABLE IF NOT EXISTS preferences (
  name          text PRIMARY KEY,
  value         jsonb NOT NULL
);
