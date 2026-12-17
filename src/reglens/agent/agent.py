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

Guardrails (reglens.guardrails), each switchable in settings:
- personal data is masked in the question and the history before any model sees them;
- a question attempting prompt injection is blocked (route BLOCKED, status REFUSED);
- a retrieved chunk carrying instructions is dropped before the prompt is built;
- an answer whose numbers are not in the sources it cites becomes INSUFFICIENT_EVIDENCE.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from reglens.agent.followup import HistoryTurn, standalone_question
from reglens.agent.router import Route, route_question
from reglens.generation.answer import answer_question, blocked_answer, insufficient_answer
from reglens.generation.base import Generation, LLMClient
from reglens.generation.chat import answer_chat
from reglens.guardrails import GuardrailEvent, GuardrailSettings
from reglens.guardrails.grounding import unsupported_numbers
from reglens.guardrails.injection import drop_injected, find_injection
from reglens.guardrails.pii import redact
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
ALL_GUARDRAILS = GuardrailSettings()

Retrieve = Callable[[str, Sequence[Principal], ChunkStrategy, int | None], RetrievalResult]
# Progress events for streaming: ("standalone" | "route" | "retrieved" | "sql" | "token",
# payload). "standalone" is sent only when a follow-up was rewritten.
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
    # The question actually routed and searched: the rewrite of a follow-up, else the
    # question itself (personal data masked).
    standalone: str = ""
    guardrails: list[GuardrailEvent] = field(default_factory=list)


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
    history: Sequence[HistoryTurn] = (),
    guardrails: GuardrailSettings = ALL_GUARDRAILS,
) -> AgentResult:
    generations: dict[str, Generation] = {}
    timings: dict[str, float] = {}
    events: list[GuardrailEvent] = []

    if guardrails.pii:
        question, kinds = redact(question)
        events += [GuardrailEvent(f"pii.{k}", "redacted") for k in kinds]
        history = [
            HistoryTurn(question=redact(t.question)[0], answer=redact(t.answer)[0]) for t in history
        ]
    if guardrails.injection and (rules := find_injection(question)):
        events += [GuardrailEvent(f"injection.{r}", "blocked") for r in rules]
        emit("route", {"route": Route.BLOCKED.value, "register_allowed": register_allowed})
        return AgentResult(
            route=Route.BLOCKED,
            answer=blocked_answer(question, llm.name),
            retrieved=[],
            register_allowed=register_allowed,
            standalone=question,
            guardrails=events,
        )

    asked = question
    question, gen = standalone_question(question, history, llm)
    if gen:
        generations["condense"], timings["condense"] = gen, gen.latency_ms
    if question != asked:
        emit("standalone", question)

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
            standalone=question,
            guardrails=events,
        )

    retrieved: list[RetrievedChunk] = []
    if route in (Route.RAG, Route.BOTH) or not register_allowed:
        result = retrieve(question, principals, strategy, top_k)
        retrieved = result.chunks
        timings.update(result.timings_ms)
        if guardrails.injection:
            retrieved, dropped = drop_injected(retrieved)
            events += dropped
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
    grounded = guardrails.grounding and answer.status is AnswerStatus.ANSWERED
    if grounded and (missing := unsupported_numbers(answer.text, sources, question)):
        events.append(GuardrailEvent("grounding.number", "rejected_answer", ", ".join(missing)))
        answer = insufficient_answer(question, answer.generator)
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
        standalone=question,
        guardrails=events,
    )
