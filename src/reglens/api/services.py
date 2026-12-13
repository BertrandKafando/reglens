"""Heavy dependencies of the API, built once at startup and injected (fakes in tests)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from reglens.config import Settings
from reglens.generation.base import LLMClient
from reglens.observability import NoTracer, Tracer
from reglens.retrieval.access import Directory
from reglens.retrieval.retriever import RetrievalResult
from reglens.schemas import ChunkStrategy, Principal, RetrievedChunk
from reglens.sql.text_to_sql import Executor


class Search(Protocol):
    def retrieve(
        self,
        question: str,
        principals: Sequence[Principal],
        strategy: ChunkStrategy,
        top_k: int | None,
    ) -> RetrievalResult: ...

    def get_chunk(
        self, chunk_id: str, principals: Sequence[Principal]
    ) -> RetrievedChunk | None: ...


@dataclass
class Services:
    settings: Settings
    directory: Directory
    search: Search
    llm: LLMClient
    # Runs a validated query as the read-only role. None = SQL tool unavailable.
    run_sql: Executor | None = None
    tracer: Tracer = field(default_factory=NoTracer)


class PostgresSearch:
    """Retriever over a connection pool: one pooled connection per request."""

    def __init__(self, settings: Settings) -> None:
        from pgvector.psycopg import register_vector
        from psycopg_pool import ConnectionPool

        from reglens.ingest.embed import SentenceTransformerEmbedder
        from reglens.retrieval.rerank import CrossEncoderReranker

        self.settings = settings
        self.pool = ConnectionPool(
            settings.database_url,
            min_size=1,
            max_size=4,
            kwargs={"autocommit": True},
            configure=register_vector,
            open=True,
        )
        self.embedder = SentenceTransformerEmbedder(
            settings.embedding_model, settings.embedding_dim, settings.embedding_batch_size
        )
        self.reranker = CrossEncoderReranker(settings.reranker_model)

    def retrieve(self, question, principals, strategy, top_k):
        from reglens.retrieval.retriever import Retriever

        with self.pool.connection() as conn:
            retriever = Retriever(conn, self.embedder, self.reranker, self.settings)
            return retriever.retrieve(question, principals, strategy, top_k)

    def get_chunk(self, chunk_id, principals):
        from reglens.retrieval.search import get_chunk

        with self.pool.connection() as conn:
            row = get_chunk(conn, chunk_id, principals)
        return RetrievedChunk(**row, rrf_score=0.0) if row else None


def build_llm(settings: Settings) -> LLMClient:
    if settings.generator == "fake":
        from reglens.generation.fake import FakeClient

        return FakeClient()
    if settings.generator == "api":
        from reglens.generation.api import ApiClient

        key = settings.llm_api_key.get_secret_value() if settings.llm_api_key else None
        return ApiClient(
            settings.llm_model,
            cache_dir=settings.llm_cache_dir,
            budget_usd=settings.llm_budget_usd,
            input_per_mtok=settings.llm_input_usd_per_mtok,
            output_per_mtok=settings.llm_output_usd_per_mtok,
            effort=settings.llm_effort,
            api_key=key,
        )
    raise NotImplementedError("GENERATOR=vllm: the vLLM client arrives with the GPU run")


def build_services(settings: Settings) -> Services:
    import os
    from pathlib import Path

    from reglens.observability import build_tracer
    from reglens.retrieval.access import load_directory

    os.environ.setdefault("HF_HOME", str(Path(settings.hf_home).resolve()))
    return Services(
        settings=settings,
        directory=load_directory(settings.groups_path),
        search=PostgresSearch(settings),
        llm=build_llm(settings),
        run_sql=build_sql_executor(settings),
        tracer=build_tracer(settings),
    )


def build_sql_executor(settings: Settings) -> Executor:
    from functools import partial

    from reglens.sql.executor import execute

    return partial(
        execute,
        readonly_url=settings.sql_readonly_url,
        timeout_ms=settings.sql_statement_timeout_ms,
        row_limit=settings.sql_row_limit,
    )
