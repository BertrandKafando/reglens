"""Execute a validated query with the read-only role, in a read-only transaction.

Defence in depth: even a query that slipped past the validator runs as `register_ro`
(SELECT on schema `register` only), in a READ ONLY transaction that is rolled back,
with a statement timeout, and at most `row_limit` rows are fetched.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import psycopg

from reglens.sql.validator import ValidatedSQL


class SQLExecutionError(RuntimeError):
    pass


class SQLTimeout(SQLExecutionError):
    pass


@dataclass(frozen=True)
class QueryResult:
    sql: str  # the executed query, always shown to the user
    columns: list[str]
    rows: list[list[Any]] = field(default_factory=list)
    truncated: bool = False
    elapsed_ms: float = 0.0


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def execute(query: ValidatedSQL, readonly_url: str, timeout_ms: int, row_limit: int) -> QueryResult:
    t0 = time.perf_counter()
    try:
        with psycopg.connect(
            readonly_url,
            connect_timeout=5,
            options=f"-c statement_timeout={int(timeout_ms)}",
        ) as conn:
            conn.read_only = True
            try:
                cur = conn.execute(query.sql)
                columns = [d.name for d in cur.description or []]
                rows = cur.fetchmany(row_limit + 1)
            finally:
                conn.rollback()
    except psycopg.errors.QueryCanceled as e:
        raise SQLTimeout(f"query cancelled after {timeout_ms} ms") from e
    except psycopg.Error as e:
        raise SQLExecutionError(str(e).strip().splitlines()[0]) from e
    return QueryResult(
        sql=query.sql,
        columns=columns,
        rows=[[_jsonable(v) for v in row] for row in rows[:row_limit]],
        truncated=len(rows) > row_limit,
        elapsed_ms=round((time.perf_counter() - t0) * 1000, 1),
    )
