"""Ingestion against a real Postgres + pgvector (docker compose up -d).

Runs in a throw-away schema; parsing and embeddings are faked, the SQL is real.
"""

import os
from datetime import date
from pathlib import Path

import pytest

from reglens.ingest import index
from reglens.ingest.embed import HashEmbedder
from reglens.ingest.run import ingest_source
from reglens.schemas import ChunkStrategy, SourceKind
from reglens.sources.base import SourceDocument

pytestmark = pytest.mark.integration

DIM = 8
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://reglens:reglens@localhost:5432/reglens")

POLICY_MD = """\
Article 1

Scope

1. This policy applies to all ICT third-party providers.

Article 2

Exit plans

1. Every critical provider must have a tested exit plan.
"""


class FakeSource:
    kind = SourceKind.GDRIVE

    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.docs: dict[str, SourceDocument] = {}

    def put(self, doc_id: str, content: str, acl: tuple[str, ...]) -> None:
        path = self.tmp / f"{doc_id}.html"
        path.write_text(content, encoding="utf-8")
        self.docs[doc_id] = SourceDocument(
            source=self.kind,
            doc_id=doc_id,
            title=f"Policy {doc_id}",
            version=str(hash(content)),
            format="html",
            language="en",
            version_date=date(2025, 1, 1),
            source_url=f"https://drive.example/{doc_id}",
            allowed_principals=acl,
        )

    def list_documents(self):
        return list(self.docs.values())

    def fetch(self, doc):
        return self.tmp / f"{doc.doc_id}.html"


class CountingEmbedder(HashEmbedder):
    def __init__(self) -> None:
        super().__init__(DIM)
        self.calls = 0

    def embed(self, texts):
        self.calls += len(texts)
        return super().embed(texts)


def _count_from_other_connection(schema: str) -> int:
    """What another session sees: proves each document is really committed."""
    with index.connect(DATABASE_URL) as other:
        return other.execute(f"SELECT count(*) FROM {schema}.chunks").fetchone()[0]


def _visible_docs(conn, principals):
    rows = conn.execute(
        "SELECT DISTINCT doc_id FROM chunks WHERE allowed_principals && %s::text[]",
        (list(principals),),
    ).fetchall()
    return {r[0] for r in rows}


def test_reingestion_is_idempotent_and_acl_aware(conn, settings, tmp_path):
    src = FakeSource(tmp_path)
    src.put("policy-public", POLICY_MD, ("anyone",))
    src.put("policy-risk", POLICY_MD + "\nInternal note.", ("group:risk@bank.example",))
    emb = CountingEmbedder()
    strategies = [ChunkStrategy.STRUCTURE, ChunkStrategy.FIXED]

    ingest_source(conn, src, strategies, emb, settings)
    first = index.index_fingerprint(conn)
    embedded_once = emb.calls
    assert first[0] > 0
    assert _count_from_other_connection(conn.schema_name) == first[0]

    # Second run: nothing changes, nothing is re-embedded.
    ingest_source(conn, src, strategies, emb, settings)
    assert index.index_fingerprint(conn) == first
    assert emb.calls == embedded_once

    # Permission filter, deny by default.
    assert _visible_docs(conn, ["anyone"]) == {"policy-public"}
    assert _visible_docs(conn, ["anyone", "group:risk@bank.example"]) == {
        "policy-public",
        "policy-risk",
    }
    assert _visible_docs(conn, ["user:nobody@bank.example"]) == set()

    # ACL change at the source: same chunk IDs, no re-embedding, access revoked.
    src.put("policy-risk", POLICY_MD + "\nInternal note.", ("user:cro@bank.example",))
    ingest_source(conn, src, strategies, emb, settings)
    assert index.index_fingerprint(conn) == first
    assert emb.calls == embedded_once
    assert "policy-risk" not in _visible_docs(conn, ["anyone", "group:risk@bank.example"])
    assert "policy-risk" in _visible_docs(conn, ["user:cro@bank.example"])

    # Empty ACL = nobody.
    src.put("policy-risk", POLICY_MD + "\nInternal note.", ())
    ingest_source(conn, src, strategies, emb, settings)
    assert "policy-risk" not in _visible_docs(conn, ["user:cro@bank.example", "anyone"])

    # Deleted at the source: gone from the index.
    del src.docs["policy-risk"]
    ingest_source(conn, src, strategies, emb, settings)
    assert conn.execute("SELECT count(*) FROM chunks WHERE doc_id = 'policy-risk'").fetchone() == (
        0,
    )

    # Content change: re-embedded, new chunk IDs.
    src.put("policy-public", POLICY_MD + "\n\nArticle 3\n\nNew rule.\n\n1. Text.", ("anyone",))
    ingest_source(conn, src, strategies, emb, settings)
    assert emb.calls > embedded_once
    assert index.index_fingerprint(conn) != first


# --- Day 2 definition of done: Drive revocation reaches retrieval -------------------
from reglens.retrieval.access import Directory, caller_principals, visible_documents  # noqa: E402
from reglens.sources.gdrive import GOOGLE_DOC_MIME, GoogleDriveSource  # noqa: E402
from tests.fake_drive import FakeDrive, perm  # noqa: E402

INTERNAL_MD = b"""\
SYNTHETIC DOCUMENT - demo only.

# Exit Plan Standard

## 1. Scope

Applies to critical ICT providers.

## 2. Testing

Exit plans are tested every year.
"""


def test_revoking_access_in_drive_removes_document_from_user_results(conn, settings, tmp_path):
    directory = Directory.model_validate(
        {
            "users": {
                "alice@bank.example": {"name": "Alice", "groups": ["risk@bank.example"]},
                "bob@bank.example": {"name": "Bob"},
            }
        }
    )
    alice = caller_principals("alice@bank.example", directory)
    bob = caller_principals("bob@bank.example", directory)

    drive = FakeDrive()
    drive.children["root"] = []
    drive.add_file(
        "root",
        "exit",
        "Exit Plan Standard",
        GOOGLE_DOC_MIME,
        [perm("group", "risk@bank.example"), perm("user", "bob@bank.example")],
        content=INTERNAL_MD,
    )
    source = GoogleDriveSource(drive, "root", tmp_path / "gdrive")
    emb = CountingEmbedder()
    strategies = [ChunkStrategy.STRUCTURE]

    ingest_source(conn, source, strategies, emb, settings)
    embedded = emb.calls
    fingerprint = index.index_fingerprint(conn)
    articles = {r[0] for r in conn.execute("SELECT article FROM chunks")}
    assert articles == {"Introduction", "1. Scope", "2. Testing"}
    assert visible_documents(conn, alice, ChunkStrategy.STRUCTURE) == ["gdrive:exit"]
    assert visible_documents(conn, bob, ChunkStrategy.STRUCTURE) == ["gdrive:exit"]

    # Bob's access is revoked in Drive, then `make sync`.
    drive.set_perms("exit", [perm("group", "risk@bank.example")])
    ingest_source(conn, source, strategies, emb, settings)

    assert visible_documents(conn, bob, ChunkStrategy.STRUCTURE) == []
    assert visible_documents(conn, alice, ChunkStrategy.STRUCTURE) == ["gdrive:exit"]
    assert emb.calls == embedded  # no re-embedding
    assert index.index_fingerprint(conn) == fingerprint  # same chunk IDs
    assert drive.downloads == [
        ("exit", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    ]

    # Permissions become unreadable: fail closed, the document leaves the index.
    drive.set_perms("exit", RuntimeError("403"))
    ingest_source(conn, source, strategies, emb, settings)
    assert visible_documents(conn, alice, ChunkStrategy.STRUCTURE) == []
