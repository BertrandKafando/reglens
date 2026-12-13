"""Request / response bodies of the HTTP API. The web chat's TypeScript types are
generated from the OpenAPI schema built from these models: never hand-written."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from reglens.schemas import Answer, ChunkStrategy, Principal, RetrievedChunk


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    # Demo user picked in the UI (no real login). None = anonymous: public texts only.
    user: str | None = None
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


class AskResponse(BaseModel):
    answer: Answer
    route: Literal["rag", "sql", "both", "chat"]
    retrieved: list[RetrievedChunk]
    principals: list[Principal]
    # False when the caller may not query the register: the SQL tool did not run.
    register_allowed: bool
    sql: SqlResultOut | None = None
    timings_ms: dict[str, float]
    generation: GenerationStats | None = None  # the answer step
    generations: dict[str, GenerationStats] = {}  # every LLM step: router, sql, answer
    trace_url: str | None = None  # Langfuse trace of this request, when tracing is on


class DemoUserOut(BaseModel):
    email: str | None
    name: str


class Health(BaseModel):
    status: str
    generator: str
