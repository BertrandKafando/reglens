"""Postgres + pgvector index: documents and chunks, written per (document, strategy)."""

from __future__ import annotations

import hashlib
from importlib.resources import files

import psycopg
from pgvector.psycopg import register_vector

from reglens.ingest.sync import IndexedDoc
from reglens.schemas import Chunk, ChunkStrategy
from reglens.sources.base import SourceDocument


def connect(database_url: str) -> psycopg.Connection:
    # Autocommit: each `with conn.transaction()` below is a real, short transaction
    # (one per document). Without it, the whole run would sit in one long transaction
    # and nothing would be committed until the end.
    return psycopg.connect(database_url, autocommit=True)


def ensure_schema(conn: psycopg.Connection, dim: int) -> None:
    sql = files("reglens.ingest").joinpath("schema.sql").read_text(encoding="utf-8")
    conn.execute(sql.replace("{dim}", str(int(dim))))
    conn.commit()
    register_vector(conn)


def indexed_documents(
    conn: psycopg.Connection, source: str, strategy: ChunkStrategy
) -> dict[str, IndexedDoc]:
    rows = conn.execute(
        "SELECT doc_id, version, allowed_principals FROM documents "
        "WHERE source = %s AND strategy = %s",
        (source, strategy.value),
    ).fetchall()
    return {r[0]: IndexedDoc(r[0], r[1], frozenset(r[2])) for r in rows}


def replace_document(
    conn: psycopg.Connection,
    doc: SourceDocument,
    strategy: ChunkStrategy,
    chunks: list[Chunk],
    embeddings: list[list[float]],
    used_ocr: bool,
) -> None:
    """Atomically replace all chunks of one document for one strategy."""
    if len(chunks) != len(embeddings):
        raise ValueError("chunks and embeddings differ in length")
    import numpy as np

    with conn.transaction():
        conn.execute(
            "DELETE FROM documents WHERE doc_id = %s AND strategy = %s",
            (doc.doc_id, strategy.value),
        )
        conn.execute(
            "INSERT INTO documents (doc_id, strategy, source, title, version, "
            "allowed_principals, n_chunks, used_ocr) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                doc.doc_id,
                strategy.value,
                doc.source.value,
                doc.title,
                doc.version,
                list(doc.allowed_principals),
                len(chunks),
                used_ocr,
            ),
        )
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO chunks (chunk_id, doc_id, strategy, source, doc_title, doc_hash, "
                "regulation, article, articles, chapter, position, language, version_date, "
                "allowed_principals, source_url, text, embedding) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                [
                    (
                        c.chunk_id,
                        c.doc_id,
                        c.strategy.value,
                        c.source.value,
                        c.doc_title,
                        c.doc_hash,
                        c.regulation.value if c.regulation else None,
                        c.article,
                        list(c.articles),
                        c.chapter,
                        c.position,
                        c.language,
                        c.version_date,
                        list(c.allowed_principals),
                        c.source_url,
                        c.text,
                        np.asarray(e, dtype=np.float32),
                    )
                    for c, e in zip(chunks, embeddings, strict=True)
                ],
            )


def update_acl(conn: psycopg.Connection, doc: SourceDocument) -> None:
    """Permission change only: no re-parse, no re-embedding, chunk IDs unchanged."""
    principals = list(doc.allowed_principals)
    with conn.transaction():
        conn.execute(
            "UPDATE documents SET allowed_principals = %s, indexed_at = now() WHERE doc_id = %s",
            (principals, doc.doc_id),
        )
        conn.execute(
            "UPDATE chunks SET allowed_principals = %s WHERE doc_id = %s",
            (principals, doc.doc_id),
        )


def set_articles(conn: psycopg.Connection, chunks: list[Chunk]) -> int:
    """Fill `articles` of already indexed chunks (same IDs): no re-embedding."""
    with conn.transaction(), conn.cursor() as cur:
        cur.executemany(
            "UPDATE chunks SET articles = %s WHERE chunk_id = %s",
            [(list(c.articles), c.chunk_id) for c in chunks],
        )
    return len(chunks)


def missing_articles(conn: psycopg.Connection, source: str, strategy: ChunkStrategy) -> set[str]:
    """Documents with chunks indexed before the `articles` column existed."""
    rows = conn.execute(
        "SELECT DISTINCT doc_id FROM chunks WHERE source = %s AND strategy = %s "
        "AND cardinality(articles) = 0",
        (source, strategy.value),
    )
    return {r[0] for r in rows}


def chunk_ids(conn: psycopg.Connection, doc_id: str, strategy: ChunkStrategy) -> set[str]:
    rows = conn.execute(
        "SELECT chunk_id FROM chunks WHERE doc_id = %s AND strategy = %s",
        (doc_id, strategy.value),
    )
    return {r[0] for r in rows}


def delete_document(conn: psycopg.Connection, doc_id: str) -> None:
    with conn.transaction():
        conn.execute("DELETE FROM documents WHERE doc_id = %s", (doc_id,))


def index_fingerprint(conn: psycopg.Connection) -> tuple[int, str]:
    """(chunk count, SHA-256 of sorted chunk IDs): equal across runs = idempotent."""
    ids = [r[0] for r in conn.execute("SELECT chunk_id FROM chunks ORDER BY chunk_id")]
    return len(ids), hashlib.sha256("\n".join(ids).encode("utf-8")).hexdigest()
