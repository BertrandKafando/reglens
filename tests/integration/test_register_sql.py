"""The database side of the SQL safety layer: what `register_ro` can and cannot do.

Seeds the synthetic register (deterministic, idempotent) and refreshes the role, then
runs queries as the role, some of them bypassing the validator on purpose.
"""

import os

import psycopg
import pytest

from reglens.sql.executor import SQLExecutionError, SQLTimeout, execute
from reglens.sql.seed import SCHEMA, ensure_readonly_role, generate, load
from reglens.sql.validator import ValidatedSQL, validate

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://reglens:reglens@localhost:5432/reglens")
READONLY_URL = os.getenv(
    "SQL_READONLY_URL", "postgresql://register_ro:register_ro@localhost:5432/reglens"
)


@pytest.fixture(scope="module", autouse=True)
def seeded():
    try:
        conn = psycopg.connect(DATABASE_URL, autocommit=True, connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip("Postgres not running (docker compose up -d)")
    with conn:
        load(conn, generate(), SCHEMA)
        ensure_readonly_role(conn, READONLY_URL, SCHEMA, timeout_ms=5000)


def raw(sql: str, timeout_ms: int = 5000):
    """Run SQL as the read-only role WITHOUT the validator."""
    return execute(ValidatedSQL(sql=sql, tables=()), READONLY_URL, timeout_ms, row_limit=100)


def test_validated_query_answers_from_the_register():
    query = validate(
        "SELECT name FROM ict_providers "
        "WHERE criticality = 'critical' AND exit_plan_status <> 'tested'",
        row_limit=100,
    )
    result = execute(query, READONLY_URL, 5000, 100)
    assert result.columns == ["name"]
    assert result.rows == [["NimbusCloud"]]
    assert result.sql.endswith("LIMIT 100")


def test_row_limit_is_applied_when_fetching():
    result = execute(
        ValidatedSQL(sql="SELECT incident_id FROM incidents", tables=()), READONLY_URL, 5000, 10
    )
    assert len(result.rows) == 10
    assert result.truncated


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO incidents (incident_id) VALUES ('x')",
        "UPDATE ict_providers SET exit_plan_status = 'tested'",
        "DELETE FROM contracts",
        "DROP TABLE register.incidents",
        "CREATE TABLE register.stolen (a int)",
    ],
)
def test_role_cannot_write_even_without_the_validator(sql):
    with pytest.raises(SQLExecutionError):
        raw(sql)


def test_role_cannot_read_outside_the_register():
    with pytest.raises(SQLExecutionError):
        raw("SELECT count(*) FROM public.chunks")


def test_statement_timeout_stops_long_queries():
    with pytest.raises(SQLTimeout):
        raw("SELECT pg_sleep(2)", timeout_ms=200)


def test_read_only_transaction_even_if_role_setting_is_overridden():
    with pytest.raises(SQLExecutionError):
        raw(
            "SET default_transaction_read_only = off; INSERT INTO incidents (incident_id) "
            "VALUES ('x')"
        )
