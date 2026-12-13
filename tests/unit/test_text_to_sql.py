import pytest

from reglens.generation.base import Generation, LLMRefusal
from reglens.sql.executor import QueryResult, SQLTimeout
from reglens.sql.text_to_sql import (
    build_messages,
    extract_sql,
    load_semantic,
    render_schema,
    text_to_sql,
)
from reglens.sql.validator import ALLOWED_TABLES


class CannedLLM:
    name = "canned"

    def __init__(self, reply: str | Exception):
        self.reply = reply
        self.prompts = []

    def generate(self, messages, *, temperature=0.0, max_tokens=512, on_token=None):
        self.prompts.append(messages)
        if isinstance(self.reply, Exception):
            raise self.reply
        return Generation(text=self.reply, model="canned")


def fake_run(validated):
    return QueryResult(sql=validated.sql, columns=["name"], rows=[["NimbusCloud"]])


def test_semantic_layer_covers_exactly_the_allowlisted_tables():
    assert set(load_semantic().tables) == ALLOWED_TABLES


def test_semantic_layer_matches_the_database_schema():
    from importlib.resources import files

    ddl = files("reglens.sql").joinpath("schema.sql").read_text(encoding="utf-8")
    for table, spec in load_semantic().tables.items():
        block = ddl.split(f"CREATE TABLE {{schema}}.{table} (")[1].split(");")[0]
        for column in spec.columns:
            assert f"\n    {column} " in block, f"{table}.{column} not in schema.sql"


def test_schema_rendering_with_and_without_descriptions():
    layer = load_semantic()
    full = render_schema(layer, descriptions=True)
    bare = render_schema(layer, descriptions=False)
    assert "values: none, drafted, tested" in full
    assert "Examples:" in full
    assert "exit_plan_status text" in bare
    assert "drafted" not in bare and "Examples:" not in bare
    assert "Joins:" in bare


def test_prompt_puts_the_question_in_the_user_turn_only():
    messages = build_messages("Which providers?", load_semantic())
    assert messages[0].role == "system" and "Which providers?" not in messages[0].content
    assert messages[1].content == "Question: Which providers?"


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("```sql\nSELECT 1\n```", "SELECT 1"),
        ("Here:\n```SQL\nSELECT name FROM x;\n```\n", "SELECT name FROM x;"),
        ("SELECT 2", "SELECT 2"),
        ("CANNOT_ANSWER", None),
        ("  ", None),
    ],
)
def test_extract_sql(reply, expected):
    assert extract_sql(reply) == expected


def test_answered_query_is_validated_then_run():
    llm = CannedLLM("```sql\nSELECT name FROM ict_providers WHERE criticality = 'critical'\n```")
    outcome = text_to_sql("Critical providers?", llm, fake_run, row_limit=50)
    assert outcome.status == "answered"
    assert outcome.executed_sql.endswith("LIMIT 50")
    assert outcome.result.rows == [["NimbusCloud"]]


def test_unsafe_query_is_rejected_and_never_run():
    ran = []
    llm = CannedLLM("```sql\nDELETE FROM contracts\n```")
    outcome = text_to_sql("Delete contracts", llm, lambda v: ran.append(v), row_limit=50)
    assert outcome.status == "rejected"
    assert outcome.generated_sql == "DELETE FROM contracts"
    assert ran == []


def test_cannot_answer_is_a_refusal():
    outcome = text_to_sql("What does DORA say?", CannedLLM("CANNOT_ANSWER"), fake_run, 50)
    assert outcome.status == "refused"
    assert outcome.result is None


def test_model_refusal_is_a_refusal():
    outcome = text_to_sql("x", CannedLLM(LLMRefusal()), fake_run, 50)
    assert outcome.status == "refused"


def test_database_error_is_reported_with_the_query():
    def timeout(_):
        raise SQLTimeout("query cancelled after 5000 ms")

    llm = CannedLLM("```sql\nSELECT * FROM incidents\n```")
    outcome = text_to_sql("All incidents", llm, timeout, 50)
    assert outcome.status == "error"
    assert "cancelled" in outcome.reason
    assert outcome.generated_sql == "SELECT * FROM incidents"
