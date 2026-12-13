"""Hybrid retrieval: vector + full-text (both access-filtered in SQL) → RRF → re-rank → top-k.

Deny by default: a caller with no principal gets nothing, without touching the index.
Every stage is timed; the timings go to the API response and to tracing.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass, field

import psycopg

from reglens.config import Settings
from reglens.ingest.embed import Embedder
from reglens.retrieval.fusion import rrf
from reglens.retrieval.rerank import Reranker
from reglens.retrieval.search import keyword_search, vector_search
from reglens.schemas import ChunkStrategy, Principal, RetrievedChunk


@dataclass
class RetrievalResult:
    chunks: list[RetrievedChunk]
    timings_ms: dict[str, float] = field(default_factory=dict)
    candidates: int = 0  # distinct chunks after fusion, before re-ranking


class Retriever:
    def __init__(
        self,
        conn: psycopg.Connection,
        embedder: Embedder,
        reranker: Reranker,
        settings: Settings,
    ) -> None:
        self.conn = conn
        self.embedder = embedder
        self.reranker = reranker
        self.settings = settings

    def retrieve(
        self,
        question: str,
        principals: Sequence[Principal],
        strategy: ChunkStrategy = ChunkStrategy.STRUCTURE,
        top_k: int | None = None,
    ) -> RetrievalResult:
        question = question.strip()
        top_k = top_k or self.settings.top_k
        if not question or not principals:
            return RetrievalResult(chunks=[])

        timings: dict[str, float] = {}
        n = self.settings.candidates_per_retriever

        t = time.perf_counter()
        [query_vec] = self.embedder.embed([question])
        timings["embed"] = _ms(t)

        t = time.perf_counter()
        by_vector = vector_search(self.conn, query_vec, principals, strategy, n)
        timings["vector_search"] = _ms(t)

        t = time.perf_counter()
        by_keyword = keyword_search(self.conn, question, principals, strategy, n)
        timings["keyword_search"] = _ms(t)

        rows = {r["chunk_id"]: r for r in by_vector + by_keyword}
        vector_rank = {r["chunk_id"]: i for i, r in enumerate(by_vector, start=1)}
        keyword_rank = {r["chunk_id"]: i for i, r in enumerate(by_keyword, start=1)}
        fused = rrf([list(vector_rank), list(keyword_rank)], k=self.settings.rrf_k)
        fused = fused[: self.settings.rerank_candidates]

        t = time.perf_counter()
        scores = self.reranker.score(question, [rows[cid]["text"] for cid, _ in fused])
        timings["rerank"] = _ms(t)

        ranked = sorted(zip(fused, scores, strict=True), key=lambda x: (-x[1], -x[0][1], x[0][0]))
        chunks = [
            RetrievedChunk(
                **{k: v for k, v in rows[cid].items()},
                vector_rank=vector_rank.get(cid),
                keyword_rank=keyword_rank.get(cid),
                rrf_score=rrf_score,
                rerank_score=score,
            )
            for (cid, rrf_score), score in ranked[:top_k]
        ]
        return RetrievalResult(chunks=chunks, timings_ms=timings, candidates=len(rows))


def _ms(t0: float) -> float:
    return round((time.perf_counter() - t0) * 1000, 1)
