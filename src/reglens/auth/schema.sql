-- Accounts, login sessions and saved conversations (schema `app`). Idempotent.
CREATE SCHEMA IF NOT EXISTS app;

CREATE TABLE IF NOT EXISTS app.accounts (
    id            bigserial PRIMARY KEY,
    email         text NOT NULL UNIQUE CHECK (email = lower(email)),
    name          text NOT NULL,
    password_hash text NOT NULL,
    disabled      boolean NOT NULL DEFAULT false,
    created_at    timestamptz NOT NULL DEFAULT now()
);

-- Only the SHA-256 of the session token is stored: a database leak gives no session.
CREATE TABLE IF NOT EXISTS app.sessions (
    token_hash text PRIMARY KEY,
    account_id bigint NOT NULL REFERENCES app.accounts (id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS sessions_account ON app.sessions (account_id);

CREATE TABLE IF NOT EXISTS app.conversations (
    id         uuid PRIMARY KEY,
    account_id bigint NOT NULL REFERENCES app.accounts (id) ON DELETE CASCADE,
    title      text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS conversations_account ON app.conversations (account_id, updated_at DESC);

-- One row per turn: the question as asked, the standalone question actually searched,
-- and the full API response (answer, citations, SQL) as shown at the time.
CREATE TABLE IF NOT EXISTS app.messages (
    id              bigserial PRIMARY KEY,
    conversation_id uuid NOT NULL REFERENCES app.conversations (id) ON DELETE CASCADE,
    question        text NOT NULL,
    standalone      text NOT NULL,
    response        jsonb NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS messages_conversation ON app.messages (conversation_id, id);
