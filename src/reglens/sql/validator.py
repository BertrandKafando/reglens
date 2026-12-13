"""SQL safety layer: only one read-only query on the register tables gets through.

Second line of defence, after the database itself (role `register_ro`: SELECT on schema
`register` only, read-only transactions, statement timeout). Every rule below has a test
in tests/unit/test_sql_validator.py; never weaken one.

Rules (deny by default):
- exactly one statement, which parses as PostgreSQL;
- the statement is a SELECT (or UNION / INTERSECT / EXCEPT of SELECTs), CTEs allowed;
- no write, DDL, session or locking construct anywhere: INSERT/UPDATE/DELETE/MERGE,
  CREATE/DROP/ALTER/TRUNCATE, COPY, SELECT INTO, FOR UPDATE/SHARE, SET, transactions...;
- every table is an allowlisted register table (bare or `register.`-qualified) or a CTE
  defined in the query: no catalog, no other schema, no table function;
- no function that reads server state, files or other databases, or sleeps
  (pg_*, lo_*, dblink, set_config, current_setting, *_to_xml, version, ...);
- a LIMIT is forced: added if missing, lowered to the row limit if larger.
"""

from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

ALLOWED_TABLES = frozenset({"business_functions", "ict_providers", "contracts", "incidents"})
SCHEMA = "register"

# Matched on the node class name, so the rule holds across sqlglot versions.
_FORBIDDEN_NODES = frozenset(
    {
        "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "AlterColumn",
        "TruncateTable", "Copy", "Into", "Lock", "Set", "SetItem", "Transaction", "Commit",
        "Rollback", "Grant", "Revoke", "Command", "Use", "Pragma", "LoadData", "Kill",
        "Analyze", "Execute", "Describe", "Show", "Cache", "Uncache", "Refresh",
    }
)  # fmt: skip
_FORBIDDEN_FUNCTION_PREFIXES = ("pg_", "lo_", "dblink", "txid_")
_FORBIDDEN_FUNCTIONS = frozenset(
    {
        "set_config", "current_setting", "version", "current_version", "current_user",
        "session_user",
        "current_database", "current_schema", "current_schemas", "inet_server_addr",
        "inet_server_port", "inet_client_addr", "query_to_xml", "table_to_xml",
        "database_to_xml", "schema_to_xml", "cursor_to_xml", "query_to_xml_and_xmlschema",
        "has_table_privilege", "has_schema_privilege", "has_database_privilege",
    }
)  # fmt: skip


class UnsafeSQL(ValueError):
    """The query was rejected by the safety layer; the message says which rule."""


@dataclass(frozen=True)
class ValidatedSQL:
    sql: str  # normalized query, LIMIT enforced: the one that is executed and shown
    tables: tuple[str, ...]


def _function_name(node: exp.Func) -> str:
    # Known functions come normalized (version() → CURRENT_VERSION): both names listed.
    name = node.name if isinstance(node, exp.Anonymous) else node.sql_name()
    return (name or "").lower()


def validate(query: str, row_limit: int) -> ValidatedSQL:
    if row_limit <= 0:
        raise ValueError("row_limit must be positive")
    try:
        statements = [s for s in sqlglot.parse(query, read="postgres") if s is not None]
    except ParseError as e:
        raise UnsafeSQL(f"not valid PostgreSQL: {e}") from e
    if len(statements) != 1:
        raise UnsafeSQL(f"exactly one statement allowed, got {len(statements)}")
    [root] = statements
    if not isinstance(root, (exp.Select, exp.SetOperation)):
        raise UnsafeSQL(f"only SELECT queries are allowed, got {root.key.upper()}")

    ctes = {cte.alias_or_name.lower() for cte in root.find_all(exp.CTE)}
    tables: set[str] = set()
    for node in root.walk():
        kind = type(node).__name__
        if kind in _FORBIDDEN_NODES:
            raise UnsafeSQL(f"forbidden construct: {kind.upper()}")
        if isinstance(node, exp.Table):
            name, schema = node.name.lower(), node.db.lower()
            if node.catalog:
                raise UnsafeSQL(f"cross-database reference: {node.sql()}")
            if not name:
                raise UnsafeSQL(f"table functions are not allowed: {node.sql()}")
            if not schema and name in ctes:
                continue
            if schema not in ("", SCHEMA) or name not in ALLOWED_TABLES:
                raise UnsafeSQL(f"table not allowed: {node.sql()}")
            tables.add(name)
        elif isinstance(node, exp.Func):
            fname = _function_name(node)
            if fname in _FORBIDDEN_FUNCTIONS or fname.startswith(_FORBIDDEN_FUNCTION_PREFIXES):
                raise UnsafeSQL(f"function not allowed: {fname}")
    if not tables:
        raise UnsafeSQL("the query reads no register table")

    _force_limit(root, row_limit)
    return ValidatedSQL(sql=root.sql(dialect="postgres"), tables=tuple(sorted(tables)))


def _force_limit(root: exp.Expression, row_limit: int) -> None:
    limit = root.args.get("limit")
    current = None
    value = limit.expression if isinstance(limit, exp.Limit) else None
    if isinstance(value, exp.Literal) and value.is_int:
        current = int(value.this)
    if current is None or current > row_limit:
        root.set("limit", exp.Limit(expression=exp.Literal.number(row_limit)))
