-- Runs once, on first start of an empty Postgres volume.
CREATE EXTENSION IF NOT EXISTS vector;

-- Separate database for Langfuse traces.
CREATE DATABASE langfuse;

-- Synthetic compliance register: tables, data and the read-only role `register_ro`
-- (SELECT on this schema only, read-only transactions, statement timeout) are
-- created by `make seed-register` (src/reglens/sql/seed.py).
CREATE SCHEMA IF NOT EXISTS register;
