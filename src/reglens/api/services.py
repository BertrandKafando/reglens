"""Heavy dependencies of the API, built once at startup and injected (fakes in tests)."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from reglens.auth.service import AuthService
from reglens.auth.store import MemoryStore, Store
from reglens.config import Settings
from reglens.generation.base import LLMClient
from reglens.observability import NoTracer, Tracer
from reglens.retrieval.access import Directory
from reglens.retrieval.retriever import RetrievalResult
from reglens.schemas import ChunkStrategy, Principal, RetrievedChunk
from reglens.sql.text_to_sql import Executor

log = logging.getLogger(__name__)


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
    # Accounts, sessions and conversations. Postgres in the app (build_services);
    # the in-memory default is for tests and the offline demo.
    store: Store = field(default_factory=MemoryStore)
    auth: AuthService = field(init=False)

    def __post_init__(self) -> None:
        from datetime import timedelta

        self.auth = AuthService(
            self.store,
            self.directory,
            session_ttl=timedelta(hours=self.settings.session_ttl_hours),
            max_failures=self.settings.login_max_failures,
        )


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

    def warm_up(self) -> float:
        """Load the embedder and the re-ranker now (seconds taken), not on the first
        question: loading them is most of a cold request's latency."""
        import time

        start = time.perf_counter()
        self.embedder.embed(["warm-up"])
        self.reranker.score("warm-up", ["warm-up"])
        return time.perf_counter() - start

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
    from reglens.generation.vllm import VLLMClient

    key = settings.vllm_api_key.get_secret_value() if settings.vllm_api_key else None
    return VLLMClient(
        settings.vllm_model,
        base_url=settings.vllm_base_url,
        cache_dir=Path(settings.llm_cache_dir) / "vllm",
        gpu_usd_per_hour=settings.vllm_gpu_usd_per_hour,
        api_key=key,
    )


def build_services(settings: Settings) -> Services:
    import os
    from pathlib import Path

    from reglens.auth.admin import ensure_default_account
    from reglens.auth.store import PostgresStore
    from reglens.observability import build_tracer
    from reglens.retrieval.access import load_directory

    os.environ.setdefault("HF_HOME", str(Path(settings.hf_home).resolve()))
    directory = load_directory(settings.groups_path)
    store = PostgresStore(settings.database_url)
    password = settings.default_user_password
    status = ensure_default_account(
        store,
        set(directory.users),
        settings.default_user_email,
        settings.default_user_name,
        password.get_secret_value() if password else None,
        settings.password_min_length,
    )
    (log.info if not status.startswith("skipped") else log.warning)("default account %s", status)
    return Services(
        settings=settings,
        directory=directory,
        search=PostgresSearch(settings),
        llm=build_llm(settings),
        run_sql=build_sql_executor(settings),
        tracer=build_tracer(settings),
        store=store,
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
