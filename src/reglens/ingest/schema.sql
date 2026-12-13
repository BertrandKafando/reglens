-- Index schema. Idempotent: applied at the start of every ingestion run.
-- {dim} is replaced by settings.embedding_dim.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS documents (
    doc_id             text        NOT NULL,
    strategy           text        NOT NULL,
    source             text        NOT NULL,
    title              text        NOT NULL,
    version            text        NOT NULL,
    allowed_principals text[]      NOT NULL,
    n_chunks           integer     NOT NULL,
    used_ocr           boolean     NOT NULL DEFAULT false,
    indexed_at         timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (doc_id, strategy)
);

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id           text PRIMARY KEY,
    doc_id             text    NOT NULL,
    strategy           text    NOT NULL,
    source             text    NOT NULL,
    doc_title          text    NOT NULL,
    doc_hash           text    NOT NULL,
    regulation         text,
    article            text    NOT NULL,
    articles           text[]  NOT NULL DEFAULT '{}',
    chapter            text,
    position           integer NOT NULL,
    language           text    NOT NULL,
    version_date       date    NOT NULL,
    allowed_principals text[]  NOT NULL,
    source_url         text    NOT NULL,
    text               text    NOT NULL,
    embedding          vector({dim}) NOT NULL,
    tsv                tsvector GENERATED ALWAYS AS (
        to_tsvector(
            CASE WHEN language = 'fr' THEN 'french'::regconfig ELSE 'english'::regconfig END,
            text
        )
    ) STORED,
    FOREIGN KEY (doc_id, strategy) REFERENCES documents (doc_id, strategy) ON DELETE CASCADE
);

-- Added after Day 3; filled by `python -m reglens.ingest.run --backfill-articles`.
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS articles text[] NOT NULL DEFAULT '{}';

CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS chunks_tsv_gin ON chunks USING gin (tsv);
CREATE INDEX IF NOT EXISTS chunks_principals_gin ON chunks USING gin (allowed_principals);
CREATE INDEX IF NOT EXISTS chunks_doc ON chunks (doc_id, strategy);
