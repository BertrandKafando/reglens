"""The agent: route → RAG and/or SQL → one answer with citations and the SQL shown.

Access control applies to both tools: retrieval filters chunks by the caller's
principals, and the SQL tool only runs for callers listed in the directory's
`register_readers` (deny by default). A caller without register access gets the
texts only, never register data.

The SQL result becomes one more numbered source in the answer prompt ("Register of
information — SQL query"): the model cites it like an article, the citation check
applies unchanged, and the answer carries the executed query.

Route CHAT (greeting, thanks, "what can you do?") uses no tool: the reply comes from
the capability description (generation/chat.py) and has status CONVERSATION, never
regulatory content.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from reglens.agent.router import Route, route_question
from reglens.generation.answer import answer_question
from reglens.generation.base import Generation, LLMClient
from reglens.generation.chat import answer_chat
from reglens.retrieval.retriever import RetrievalResult
from reglens.schemas import (
    Answer,
    AnswerStatus,
    ChunkStrategy,
    Principal,
    RetrievedChunk,
    SourceKind,
)
from reglens.sql.text_to_sql import Executor, SqlOutcome, text_to_sql

REGISTER_TITLE = "Register of information (SYNTHETIC)"
MAX_ROWS_IN_PROMPT = 30

Retrieve = Callable[[str, Sequence[Principal], ChunkStrategy, int | None], RetrievalResult]
# Progress events for streaming: ("route" | "retrieved" | "sql" | "token", payload).
Emit = Callable[[str, object], None]


def _silent(event: str, payload: object) -> None:
    pass


@dataclass
class AgentResult:
    route: Route
    answer: Answer
    retrieved: list[RetrievedChunk]
    sql: SqlOutcome | None = None
    register_allowed: bool = False
    generations: dict[str, Generation] = field(default_factory=dict)
    timings_ms: dict[str, float] = field(default_factory=dict)


def register_chunk(outcome: SqlOutcome) -> RetrievedChunk:
    """The SQL result as a source the answer can cite (a Markdown table)."""
    result = outcome.result
    assert result is not None
    header = "| " + " | ".join(result.columns) + " |"
    rule = "|" + "---|" * len(result.columns)
    rows = [
        "| " + " | ".join("" if v is None else str(v) for v in row) + " |"
        for row in result.rows[:MAX_ROWS_IN_PROMPT]
    ]
    shown = len(rows)
    more = len(result.rows) - shown
    note = f"{len(result.rows)} row(s)" + (f", first {shown} shown" if more else "")
    if result.truncated:
        note += ", result truncated at the row limit"
    text = "\n".join(
        [
            f"Answer of the bank's register to: {outcome.question}",
            f"Query: {result.sql}",
            f"Result ({note}; synthetic data):",
            "",
            header if result.columns else "(no column)",
            rule,
            *rows,
        ]
    )
    digest = hashlib.sha256(result.sql.encode("utf-8")).hexdigest()[:16]
    return RetrievedChunk(
        chunk_id=f"register:{digest}",
        doc_id="register",
        doc_title=REGISTER_TITLE,
        source=SourceKind.REGISTER,
        article="SQL query",
        language="en",
        source_url="register",
        text=text,
        rrf_score=0.0,
    )


def run_agent(
    question: str,
    principals: Sequence[Principal],
    register_allowed: bool,
    retrieve: Retrieve,
    run_sql: Executor,
    llm: LLMClient,
    *,
    strategy: ChunkStrategy = ChunkStrategy.STRUCTURE,
    top_k: int | None = None,
    row_limit: int = 100,
    temperature: float = 0.0,
    emit: Emit = _silent,
) -> AgentResult:
    generations: dict[str, Generation] = {}
    timings: dict[str, float] = {}

    route, gen = route_question(question, llm)
    if gen:
        generations["router"], timings["route"] = gen, gen.latency_ms
    emit("route", {"route": route.value, "register_allowed": register_allowed})

    if route is Route.CHAT:
        answer, gen = answer_chat(
            question,
            llm,
            register_allowed=register_allowed,
            temperature=temperature,
            on_token=lambda t: emit("token", t),
        )
        if gen:
            generations["answer"], timings["generate"] = gen, gen.latency_ms
        return AgentResult(
            route=route,
            answer=answer,
            retrieved=[],
            sql=None,
            register_allowed=register_allowed,
            generations=generations,
            timings_ms=timings,
        )

    retrieved: list[RetrievedChunk] = []
    if route in (Route.RAG, Route.BOTH) or not register_allowed:
        result = retrieve(question, principals, strategy, top_k)
        retrieved = result.chunks
        timings.update(result.timings_ms)
        emit("retrieved", retrieved)

    outcome: SqlOutcome | None = None
    if route in (Route.SQL, Route.BOTH) and register_allowed:
        outcome = text_to_sql(question, llm, run_sql, row_limit)
        if outcome.generation:
            generations["sql"] = outcome.generation
            timings["text_to_sql"] = outcome.generation.latency_ms
        if outcome.result:
            timings["sql_execute"] = outcome.result.elapsed_ms
        emit("sql", outcome)

    sources = list(retrieved)
    if outcome and outcome.status == "answered":
        sources.append(register_chunk(outcome))
    answer, gen = answer_question(
        question, sources, llm, temperature=temperature, on_token=lambda t: emit("token", t)
    )
    if gen:
        generations["answer"], timings["generate"] = gen, gen.latency_ms
    if outcome and outcome.executed_sql and answer.status is AnswerStatus.ANSWERED:
        answer = answer.model_copy(update={"sql": outcome.executed_sql})
    return AgentResult(
        route=route,
        answer=answer,
        retrieved=retrieved,
        sql=outcome,
        register_allowed=register_allowed,
        generations=generations,
        timings_ms=timings,
    )
