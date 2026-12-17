import pytest

from reglens.agent.agent import REGISTER_TITLE, register_chunk, run_agent
from reglens.agent.router import Route, parse_route, route_question
from reglens.generation.fake import FakeClient
from reglens.retrieval.retriever import RetrievalResult
from reglens.schemas import AnswerStatus, RetrievedChunk, SourceKind
from reglens.sql.executor import QueryResult
from reglens.sql.text_to_sql import SqlOutcome

DORA_28 = RetrievedChunk(
    chunk_id="a:A:Art. 28:0",
    doc_id="dora-en",
    doc_title="DORA",
    source=SourceKind.MANIFEST,
    regulation="DORA",
    article="Art. 28",
    language="en",
    source_url="https://eur-lex.europa.eu/eli/reg/2022/2554/oj",
    text="DORA Art. 28 — General principles\n\nFinancial entities shall put in place exit "
    "strategies for ICT services supporting critical or important functions.",
    rrf_score=0.03,
)


class Calls:
    def __init__(self):
        self.retrieved, self.sql = [], []

    def retrieve(self, question, principals, strategy, top_k):
        self.retrieved.append(principals)
        return RetrievalResult(chunks=[DORA_28], timings_ms={"embed": 1.0})

    def run_sql(self, validated):
        self.sql.append(validated.sql)
        return QueryResult(
            sql=validated.sql,
            columns=["name", "exit_plan_status", "exit_transition_months"],
            rows=[["NimbusCloud", "drafted", 9]],
        )


MIXED = "Which of our critical providers have no tested exit plan, and what does DORA require?"


@pytest.mark.parametrize(
    ("reply", "route"),
    [
        ("SQL", Route.SQL),
        ("both", Route.BOTH),
        ("RAG.", Route.RAG),
        ("CHAT", Route.CHAT),
        ("hmm", Route.RAG),
    ],
)
def test_parse_route_defaults_to_rag(reply, route):
    assert parse_route(reply) is route


def test_fake_router():
    llm = FakeClient()
    assert route_question(MIXED, llm)[0] is Route.BOTH
    assert route_question("How many incidents did we have?", llm)[0] is Route.SQL
    assert route_question("What does DORA Art. 30 require?", llm)[0] is Route.RAG
    assert route_question("Hello!", llm)[0] is Route.CHAT
    assert route_question("Bonjour, que peux-tu faire ?", llm)[0] is Route.CHAT
    # A greeting with a real question is not small talk.
    assert route_question("Hi, what does DORA require on exit plans?", llm)[0] is Route.RAG


def test_mixed_question_uses_both_tools_and_cites_both():
    calls = Calls()
    result = run_agent(MIXED, ("anyone",), True, calls.retrieve, calls.run_sql, FakeClient())
    assert result.route is Route.BOTH
    assert len(calls.retrieved) == 1 and len(calls.sql) == 1
    assert result.sql.status == "answered"
    assert result.answer.status is AnswerStatus.ANSWERED
    assert result.answer.sql == calls.sql[0]
    assert set(result.generations) == {"router", "sql", "answer"}


def test_sql_only_answer_cites_the_register():
    calls = Calls()
    result = run_agent(
        "Which of our providers have no tested exit plan?",
        ("user:a@example.com",),
        True,
        calls.retrieve,
        calls.run_sql,
        FakeClient(),
    )
    assert result.route is Route.SQL
    assert calls.retrieved == []  # no text search
    assert [c.doc_title for c in result.answer.citations] == [REGISTER_TITLE]
    assert "NimbusCloud" in result.answer.text
    assert result.answer.sql


def test_no_register_access_means_no_sql_and_texts_only():
    calls = Calls()
    result = run_agent(MIXED, ("anyone",), False, calls.retrieve, calls.run_sql, FakeClient())
    assert calls.sql == []  # the SQL tool never ran
    assert result.sql is None
    assert result.answer.sql is None
    assert all(c.doc_title != REGISTER_TITLE for c in result.answer.citations)


def test_sql_question_without_register_access_falls_back_to_texts():
    calls = Calls()
    result = run_agent(
        "How many incidents did we have?",
        ("anyone",),
        False,
        calls.retrieve,
        calls.run_sql,
        FakeClient(),
    )
    assert calls.sql == [] and len(calls.retrieved) == 1
    assert result.answer.sql is None


def test_refused_sql_does_not_add_a_register_source():
    calls = Calls()
    # The fake SQL model has no canned query for this: CANNOT_ANSWER.
    result = run_agent(
        "Which of our contracts renew next year?",
        ("anyone",),
        True,
        calls.retrieve,
        calls.run_sql,
        FakeClient(),
    )
    assert result.sql.status == "refused"
    assert calls.sql == []
    assert result.answer.status is AnswerStatus.INSUFFICIENT_EVIDENCE


def test_register_chunk_renders_a_table():
    outcome = SqlOutcome(
        question="q",
        status="answered",
        generated_sql="SELECT 1",
        result=QueryResult(
            sql="SELECT name FROM ict_providers LIMIT 100",
            columns=["name"],
            rows=[["A"], [None]],
            truncated=True,
        ),
    )
    chunk = register_chunk(outcome)
    assert chunk.source is SourceKind.REGISTER
    assert "| name |" in chunk.text and "| A |" in chunk.text and "|  |" in chunk.text
    assert "truncated" in chunk.text
    assert chunk.chunk_id == register_chunk(outcome).chunk_id  # deterministic


@pytest.mark.parametrize("register_allowed", [True, False])
def test_greeting_uses_no_tool_and_cites_nothing(register_allowed):
    calls, events = Calls(), []
    result = run_agent(
        "Hello, what can you do?",
        ("anyone",),
        register_allowed,
        calls.retrieve,
        calls.run_sql,
        FakeClient(),
        emit=lambda e, p: events.append(e),
    )
    assert result.route is Route.CHAT
    assert calls.retrieved == [] and calls.sql == []  # no retrieval, no SQL
    assert result.answer.status is AnswerStatus.CONVERSATION
    assert result.answer.citations == [] and result.answer.sql is None
    assert "RegLens" in result.answer.text
    assert ("do not have access to the register" in result.answer.text) is not register_allowed
    assert events[0] == "route" and "token" in events and "retrieved" not in events


def test_greeting_in_french_gets_a_french_reply():
    calls = Calls()
    result = run_agent("Bonjour !", ("anyone",), True, calls.retrieve, calls.run_sql, FakeClient())
    assert result.answer.text.startswith("Bonjour")


def test_follow_up_is_rewritten_before_routing_and_retrieval():
    from reglens.agent.followup import HistoryTurn

    calls, events = Calls(), []
    history = [HistoryTurn(question="What does DORA require on exit plans?", answer="...")]
    result = run_agent(
        "And for GDPR?",
        ("anyone",),
        False,
        calls.retrieve,
        calls.run_sql,
        FakeClient(),
        history=history,
        emit=lambda e, p: events.append((e, p)),
    )
    assert result.standalone == "What does GDPR require on exit plans?"
    assert events[0] == ("standalone", result.standalone)
    assert "condense" in result.generations


def test_no_history_no_rewrite_call():
    result = run_agent("Exit plans?", ("anyone",), False, Calls().retrieve, None, FakeClient())
    assert result.standalone == "Exit plans?" and "condense" not in result.generations


def test_a_bad_rewrite_keeps_the_original_question():
    from reglens.agent.followup import HistoryTurn, standalone_question
    from reglens.generation.base import Generation

    class Empty:
        name = "x"

        def generate(self, messages, **kw):
            return Generation(text="  ", model="x")

    q, gen = standalone_question("And for GDPR?", [HistoryTurn(question="a", answer="b")], Empty())
    assert q == "And for GDPR?" and gen is not None
