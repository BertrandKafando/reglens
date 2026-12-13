"""One test per rejection rule of the SQL safety layer (AGENTS.md: never weaken it)."""

import pytest

from reglens.sql.validator import UnsafeSQL, validate

LIMIT = 100


def ok(query: str) -> str:
    return validate(query, LIMIT).sql


def rejected(query: str) -> str:
    with pytest.raises(UnsafeSQL) as e:
        validate(query, LIMIT)
    return str(e.value)


# --- accepted -----------------------------------------------------------------------


def test_plain_select_gets_a_limit():
    sql = ok("SELECT name FROM ict_providers WHERE criticality = 'critical'")
    assert sql.endswith("LIMIT 100")


def test_schema_qualified_tables_and_joins_are_allowed():
    result = validate(
        "SELECT p.name, f.name FROM register.ict_providers p "
        "JOIN register.contracts c ON c.provider_id = p.provider_id "
        "JOIN register.business_functions f ON f.function_id = c.function_id",
        LIMIT,
    )
    assert result.tables == ("business_functions", "contracts", "ict_providers")


def test_ctes_and_set_operations_are_allowed():
    sql = ok(
        "WITH crit AS (SELECT provider_id FROM ict_providers WHERE criticality = 'critical') "
        "SELECT provider_id FROM crit UNION SELECT provider_id FROM contracts"
    )
    assert "LIMIT 100" in sql


def test_aggregates_and_date_functions_are_allowed():
    ok(
        "SELECT severity, count(*), avg(extract(epoch FROM resolved_at - detected_at)) "
        "FROM incidents WHERE detected_at >= now() - interval '1 year' GROUP BY severity"
    )


def test_smaller_limit_is_kept_larger_one_is_lowered():
    assert ok("SELECT * FROM incidents LIMIT 5").endswith("LIMIT 5")
    assert ok("SELECT * FROM incidents LIMIT 100000").endswith("LIMIT 100")
    assert ok("SELECT * FROM incidents LIMIT ALL").endswith("LIMIT 100")


# --- rejected: statements ------------------------------------------------------------


def test_multiple_statements():
    assert "one statement" in rejected("SELECT 1 FROM incidents; SELECT 2 FROM incidents")


def test_stacked_write_after_select():
    rejected("SELECT * FROM incidents; DROP TABLE register.incidents")


def test_unparsable_sql():
    assert "not valid" in rejected("SELEC name FROM")


@pytest.mark.parametrize(
    "query",
    [
        "INSERT INTO incidents (incident_id) VALUES ('x')",
        "UPDATE ict_providers SET exit_plan_status = 'tested'",
        "DELETE FROM contracts",
        "DROP TABLE incidents",
        "TRUNCATE incidents",
        "CREATE TABLE x (a int)",
        "ALTER TABLE incidents ADD COLUMN x int",
        "COPY incidents TO '/tmp/out.csv'",
        "SET statement_timeout = 0",
        "BEGIN",
        "GRANT SELECT ON incidents TO public",
    ],
)
def test_non_select_statements(query):
    rejected(query)


def test_select_into():
    assert "INTO" in rejected("SELECT * INTO stolen FROM incidents")


def test_row_locking():
    assert "LOCK" in rejected("SELECT * FROM incidents FOR UPDATE")


def test_write_inside_a_cte():
    rejected("WITH gone AS (DELETE FROM incidents RETURNING *) SELECT * FROM gone")


# --- rejected: tables ----------------------------------------------------------------


def test_table_outside_the_allowlist():
    assert "not allowed" in rejected("SELECT * FROM chunks")


def test_other_schema():
    rejected("SELECT * FROM public.chunks")


def test_system_catalogs():
    rejected("SELECT * FROM pg_catalog.pg_roles")
    rejected("SELECT * FROM information_schema.tables")
    rejected("SELECT rolname FROM pg_authid")


def test_cross_database_reference():
    rejected("SELECT * FROM langfuse.public.users")


def test_table_function():
    rejected("SELECT * FROM generate_series(1, 1000000000)")


def test_allowed_table_hidden_in_subquery_still_checked():
    rejected("SELECT * FROM incidents WHERE provider_id IN (SELECT usename FROM pg_user)")


def test_query_without_register_table():
    assert "no register table" in rejected("SELECT 1")


# --- rejected: functions -------------------------------------------------------------


@pytest.mark.parametrize(
    "call",
    [
        "pg_sleep(10)",
        "pg_read_file('/etc/passwd')",
        "pg_ls_dir('.')",
        "lo_import('/etc/passwd')",
        "dblink('host=evil', 'select 1')",
        "set_config('statement_timeout', '0', false)",
        "current_setting('data_directory')",
        "version()",
        "query_to_xml('select * from pg_authid', true, true, '')",
        "pg_terminate_backend(1)",
    ],
)
def test_dangerous_functions(call):
    assert "not allowed" in rejected(f"SELECT {call} FROM incidents")
