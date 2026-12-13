"""The two first-stage retrievers, in SQL. Access control is part of every query.

Both queries filter on `ACCESS_FILTER` (`allowed_principals && caller principals`)
inside Postgres: a chunk the caller may not read never leaves the database.

- vector  : cosine distance on bge-m3 embeddings (HNSW). pgvector's iterative scan
            keeps scanning the graph until enough rows pass the filter, so a restrictive
            ACL does not silently return fewer results.
- keyword : Postgres full-text search. Each row is matched with its own language's
            configuration (french / english stemming), and query terms are OR-ed: a
            natural-language question rarely contains every term of the answer.
"""

from __future__ import annotations

from collections.abc import Sequence

import psycopg

from reglens.retrieval.access import ACCESS_FILTER
from reglens.schemas import ChunkStrategy, Principal

CHUNK_COLUMNS = (
    "chunk_id, doc_id, doc_title, source, regulation, article, articles, chapter, language, "
    "source_url, text"
)

_OR_QUERY = (
    "CASE WHEN language = 'fr' "
    "THEN replace(plainto_tsquery('french', %(q)s)::text, '&', '|')::tsquery "
    "ELSE replace(plainto_tsquery('english', %(q)s)::text, '&', '|')::tsquery END"
)


def vector_search(
    conn: psycopg.Connection,
    query_embedding: Sequence[float],
    principals: Sequence[Principal],
    strategy: ChunkStrategy,
    limit: int,
) -> list[dict]:
    import numpy as np

    with conn.transaction():
        conn.execute("SET LOCAL hnsw.iterative_scan = strict_order")
        rows = conn.execute(
            f"SELECT {CHUNK_COLUMNS} FROM chunks "
            f"WHERE strategy = %(strategy)s AND {ACCESS_FILTER} "
            "ORDER BY embedding <=> %(emb)s LIMIT %(limit)s",
            {
                "strategy": strategy.value,
                "principals": list(principals),
                "emb": np.asarray(query_embedding, dtype=np.float32),
                "limit": limit,
            },
        )
        return _dicts(rows)


def keyword_search(
    conn: psycopg.Connection,
    query: str,
    principals: Sequence[Principal],
    strategy: ChunkStrategy,
    limit: int,
) -> list[dict]:
    rows = conn.execute(
        f"SELECT {CHUNK_COLUMNS} FROM ("
        f"  SELECT *, {_OR_QUERY} AS tsq FROM chunks"
        f"  WHERE strategy = %(strategy)s AND {ACCESS_FILTER}"
        ") c WHERE tsv @@ tsq "
        "ORDER BY ts_rank_cd(tsv, tsq) DESC, chunk_id LIMIT %(limit)s",
        {"q": query, "strategy": strategy.value, "principals": list(principals), "limit": limit},
    )
    return _dicts(rows)


def get_chunk(
    conn: psycopg.Connection, chunk_id: str, principals: Sequence[Principal]
) -> dict | None:
    """One chunk by ID, only if the caller may read it (same filter as search)."""
    rows = _dicts(
        conn.execute(
            f"SELECT {CHUNK_COLUMNS} FROM chunks WHERE chunk_id = %(id)s AND {ACCESS_FILTER}",
            {"id": chunk_id, "principals": list(principals)},
        )
    )
    return rows[0] if rows else None


def _dicts(cursor: psycopg.Cursor) -> list[dict]:
    names = [d.name for d in cursor.description]
    return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]
