"""Shared fixtures: a throw-away schema in the Compose Postgres, parsing faked."""

import os
import uuid

import pytest

from reglens.config import Settings
from reglens.ingest import index, parse

DIM = 8
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://reglens:reglens@localhost:5432/reglens")


@pytest.fixture
def conn():
    psycopg = pytest.importorskip("psycopg")
    try:
        psycopg.connect(DATABASE_URL, connect_timeout=3).close()
    except psycopg.OperationalError:
        pytest.skip("Postgres not reachable (docker compose up -d)")
    c = index.connect(DATABASE_URL)  # same connection mode as production
    schema = f"test_{uuid.uuid4().hex[:8]}"
    c.execute("CREATE EXTENSION IF NOT EXISTS vector")
    c.execute(f"CREATE SCHEMA {schema}")
    c.execute(f"SET search_path TO {schema}, public")
    index.ensure_schema(c, DIM)
    c.schema_name = schema
    yield c
    c.execute(f"DROP SCHEMA {schema} CASCADE")
    c.close()


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setattr(parse, "_convert", lambda path, do_ocr: (path.read_text("utf-8"), None))
    return Settings(_env_file=None, parse_cache_dir=str(tmp_path / "cache"))
