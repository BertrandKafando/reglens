"""Offline demo API: no Postgres, no model download, FakeClient. For the Playwright
end-to-end test (CI) and a quick look at the web chat.

    uv run python -m reglens.api.offline --port 8081

What is real here: the directory (config/groups.yaml), the ACLs (corpus/internal/
acl.yaml), the internal documents' text, the agent, the SQL validator and the
deterministic register seed. What is not: retrieval is a keyword match over a few
in-memory chunks (filtered with the same rule as the SQL filter, ACL ∩ principals),
the register runs in an in-memory SQLite copy of the seed, transpiled from Postgres by
sqlglot, and accounts live in memory: one per directory user, all with the demo
password OFFLINE_PASSWORD (offline demo only, never the real app). Never use it for an
evaluation.
"""

from __future__ import annotations

import argparse
import re
import sqlite3
import time
from collections.abc import Sequence
from pathlib import Path

import sqlglot
import yaml

from reglens.api.app import create_app
from reglens.api.services import Services
from reglens.auth.passwords import hash_password
from reglens.auth.store import MemoryStore
from reglens.config import Settings
from reglens.generation.fake import FakeClient
from reglens.retrieval.access import load_directory
from reglens.retrieval.retriever import RetrievalResult
from reglens.schemas import (
    ChunkStrategy,
    Principal,
    Regulation,
    RetrievedChunk,
    SourceKind,
)
from reglens.sql.executor import QueryResult
from reglens.sql.seed import generate
from reglens.sql.validator import ValidatedSQL

# A real sentence of DORA (Regulation (EU) 2022/2554, Art. 28(8)): public, ACL anyone.
DORA_28 = RetrievedChunk(
    chunk_id="offline:dora:Art. 28",
    doc_id="dora-en",
    doc_title="DORA",
    source=SourceKind.MANIFEST,
    regulation=Regulation.DORA,
    article="Art. 28",
    language="en",
    source_url="https://eur-lex.europa.eu/eli/reg/2022/2554/oj",
    text=(
        "DORA Art. 28 — General principles\n\n8. For ICT services supporting critical "
        "or important functions, financial entities shall put in place exit strategies."
    ),
    rrf_score=0.0,
)
# Offline demo only (in-memory accounts, placeholder users): not a secret.
OFFLINE_PASSWORD = "reglens-offline-demo"
STOPWORDS = {"the", "and", "what", "which", "does", "have", "our", "with", "for", "are"}


def internal_chunks(internal_dir: Path, acl_path: Path) -> dict[str, tuple[RetrievedChunk, set]]:
    """One chunk per '## ' section of each internal document, with its ACL."""
    acl = yaml.safe_load(acl_path.read_text(encoding="utf-8"))
    out: dict[str, tuple[RetrievedChunk, set]] = {}
    for doc in acl["documents"]:
        text = (internal_dir / doc["file"]).read_text(encoding="utf-8")
        stem = Path(doc["file"]).stem
        for section in re.split(r"^## ", text, flags=re.MULTILINE)[1:]:
            heading, _, body = section.partition("\n")
            chunk = RetrievedChunk(
                chunk_id=f"offline:{stem}:{heading.strip()}",
                doc_id=f"local:{stem}",
                doc_title=doc["title"],
                source=SourceKind.LOCAL,
                article=heading.strip(),
                language=doc["language"],
                source_url=f"corpus/internal/{doc['file']}",
                text=f"{doc['title']} — {heading.strip()}\n\n{body.strip()}",
                rrf_score=0.0,
            )
            out[chunk.chunk_id] = (chunk, set(doc.get("allowed_principals") or []))
    return out


class MemorySearch:
    """Keyword overlap over a few chunks; access rule as in SQL: ACL ∩ principals ≠ ∅."""

    def __init__(self, chunks: dict[str, tuple[RetrievedChunk, set]]) -> None:
        self.chunks = chunks

    def _visible(self, principals: Sequence[Principal]) -> list[RetrievedChunk]:
        caller = set(principals)
        return [c for c, acl in self.chunks.values() if acl & caller]

    def retrieve(
        self,
        question: str,
        principals: Sequence[Principal],
        strategy: ChunkStrategy,
        top_k: int | None,
    ) -> RetrievalResult:
        t = time.perf_counter()
        words = {w for w in re.findall(r"\w{3,}", question.lower()) if w not in STOPWORDS}

        def score(c: RetrievedChunk) -> int:
            return len(words & set(re.findall(r"\w{3,}", c.text.lower())))

        ranked = sorted(
            (c for c in self._visible(principals) if score(c) > 0), key=score, reverse=True
        )[: top_k or 5]
        chunks = [
            c.model_copy(update={"keyword_rank": i + 1, "rrf_score": 1 / (60 + i + 1)})
            for i, c in enumerate(ranked)
        ]
        return RetrievalResult(
            chunks=chunks, timings_ms={"keyword_search": (time.perf_counter() - t) * 1000}
        )

    def get_chunk(self, chunk_id: str, principals: Sequence[Principal]) -> RetrievedChunk | None:
        return next((c for c in self._visible(principals) if c.chunk_id == chunk_id), None)


class SqliteRegister:
    """The deterministic seed in in-memory SQLite; runs validated queries only."""

    def __init__(self, row_limit: int) -> None:
        self.row_limit = row_limit
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        for table, rows in generate().items():
            cols = list(rows[0])
            self.conn.execute(f"CREATE TABLE {table} ({', '.join(cols)})")
            self.conn.executemany(
                f"INSERT INTO {table} VALUES ({', '.join('?' * len(cols))})",
                [[_sqlite_value(r[c]) for c in cols] for r in rows],
            )

    def __call__(self, validated: ValidatedSQL) -> QueryResult:
        t = time.perf_counter()
        query = sqlglot.transpile(validated.sql, read="postgres", write="sqlite")[0]
        cur = self.conn.execute(query)
        rows = [list(r) for r in cur.fetchmany(self.row_limit + 1)]
        return QueryResult(
            sql=validated.sql,
            columns=[d[0] for d in cur.description or []],
            rows=rows[: self.row_limit],
            truncated=len(rows) > self.row_limit,
            elapsed_ms=(time.perf_counter() - t) * 1000,
        )


def _sqlite_value(v: object) -> object:
    return v.isoformat() if hasattr(v, "isoformat") else v


def build_offline_services(settings: Settings | None = None) -> Services:
    # Pinned to the committed placeholders (they match corpus/internal/acl.yaml), whatever
    # GROUPS_PATH says: the offline demo never sees a real address.
    settings = settings or Settings(
        _env_file=None,
        generator="fake",
        groups_path="config/groups.yaml",
        internal_dir="corpus/internal",
        internal_acl_path="corpus/internal/acl.yaml",
    )
    directory = load_directory(settings.groups_path)
    chunks = internal_chunks(Path(settings.internal_dir), Path(settings.internal_acl_path))
    chunks[DORA_28.chunk_id] = (DORA_28, {"anyone"})
    store = MemoryStore()
    password_hash = hash_password(OFFLINE_PASSWORD)
    for email, user in directory.users.items():
        store.add_account(email, user.name, password_hash)
    return Services(
        settings=settings,
        directory=directory,
        search=MemorySearch(chunks),
        llm=FakeClient(),
        run_sql=SqliteRegister(settings.sql_row_limit),
        store=store,
    )


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--port", type=int, default=8081)
    parser.add_argument("--web-dist", default="web/dist")
    args = parser.parse_args()
    app = create_app(build_offline_services(), web_dist=args.web_dist)
    uvicorn.run(app, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
