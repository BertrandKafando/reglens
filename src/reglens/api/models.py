"""Request / response bodies of the HTTP API. The web chat's TypeScript types are
generated from the OpenAPI schema built from these models: never hand-written."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from reglens.schemas import Answer, ChunkStrategy, Principal, RetrievedChunk


class AskRequest(BaseModel):
    """The caller is the logged-in account (session cookie), never a request field."""

    question: str = Field(min_length=1, max_length=2000)
    # Continue this conversation (follow-ups use its last turns); None = start a new one.
    conversation_id: str | None = Field(None, max_length=64)
    strategy: ChunkStrategy = ChunkStrategy.STRUCTURE
    top_k: int | None = Field(None, ge=1, le=20)


class GenerationStats(BaseModel):
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    cost_usd: float
    cached: bool


class SqlResultOut(BaseModel):
    """What the SQL tool did, always shown: the query the model wrote, and the one that
    ran (validated, LIMIT enforced) with its result. Synthetic register data."""

    status: Literal["answered", "refused", "rejected", "error"]
    generated_sql: str | None = None
    executed_sql: str | None = None
    columns: list[str] = []
    rows: list[list[str | int | float | bool | None]] = []
    truncated: bool = False
    reason: str | None = None


class GuardrailEventOut(BaseModel):
    """A guardrail that acted on this request. `detail` never holds personal data."""

    rule: str  # injection.override, injection.source.override, grounding.number, pii.email…
    action: Literal["blocked", "dropped_source", "rejected_answer", "redacted"]
    detail: str = ""


class AskResponse(BaseModel):
    answer: Answer
    # "blocked": stopped by a guardrail before routing (prompt injection).
    route: Literal["rag", "sql", "both", "chat", "blocked"]
    retrieved: list[RetrievedChunk]
    principals: list[Principal]
    # False when the caller may not query the register: the SQL tool did not run.
    register_allowed: bool
    sql: SqlResultOut | None = None
    timings_ms: dict[str, float]
    generation: GenerationStats | None = None  # the answer step
    generations: dict[str, GenerationStats] = {}  # every LLM step: router, sql, answer
    trace_url: str | None = None  # Langfuse trace of this request, when tracing is on
    conversation_id: str | None = None  # where this turn was saved
    # The question actually searched when a follow-up was rewritten, else None.
    standalone_question: str | None = None
    guardrails: list[GuardrailEventOut] = []


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=1024)


class Me(BaseModel):
    email: str
    name: str
    register_allowed: bool  # may this account query the register (SQL tool)?


class ConversationOut(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime


class TurnOut(BaseModel):
    question: str
    response: AskResponse
    created_at: datetime


class ConversationDetail(ConversationOut):
    turns: list[TurnOut]


class Health(BaseModel):
    status: str
    generator: str
