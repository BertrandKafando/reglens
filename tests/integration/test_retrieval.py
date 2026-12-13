"""Hybrid retrieval against a real Postgres: ranking plumbing and, above all, access control."""

from datetime import date

import pytest

from reglens.ingest.embed import HashEmbedder
from reglens.ingest.run import ingest_source
from reglens.retrieval.rerank import KeepOrderReranker
from reglens.retrieval.retriever import Retriever
from reglens.schemas import ChunkStrategy, SourceKind
from reglens.sources.base import SourceDocument
from tests.integration.conftest import DIM

pytestmark = pytest.mark.integration

PUBLIC_MD = """\
# Public guidance

## Incident reporting

Major ICT-related incidents are reported to the competent authority.

## Register of information

Financial entities maintain a register of information on ICT contracts.
"""

RESTRICTED_MD = """\
# Exit Plan Standard

## Testing

Every exit plan for a critical provider is tested every 12 months.
"""

ALICE = ("anyone", "group:compliance@bank.example", "user:alice@bank.example")
BOB = ("anyone", "user:bob@bank.example")


class Source:
    kind = SourceKind.GDRIVE

    def __init__(self, tmp):
        self.tmp = tmp
        self.docs = []

    def add(self, doc_id, text, acl):
        (self.tmp / f"{doc_id}.docx").write_text(text, encoding="utf-8")
        self.docs.append(
            SourceDocument(
                source=self.kind,
                doc_id=doc_id,
                title=doc_id,
                version="v1",
                format="docx",
                language="en",
                version_date=date(2025, 1, 1),
                source_url=f"https://drive.example/{doc_id}",
                allowed_principals=acl,
            )
        )

    def list_documents(self):
        return self.docs

    def fetch(self, doc):
        return self.tmp / f"{doc.doc_id}.docx"


@pytest.fixture
def retriever(conn, settings, tmp_path):
    src = Source(tmp_path)
    src.add("public", PUBLIC_MD, ("anyone",))
    src.add("exit-plan", RESTRICTED_MD, ("group:compliance@bank.example",))
    embedder = HashEmbedder(DIM)
    ingest_source(conn, src, [ChunkStrategy.STRUCTURE], embedder, settings)
    return Retriever(conn, embedder, KeepOrderReranker(), settings)


def test_keyword_match_is_ranked_first(retriever):
    result = retriever.retrieve("how often is an exit plan tested?", ALICE)
    top = result.chunks[0]
    assert (top.doc_id, top.article) == ("exit-plan", "Testing")
    assert top.keyword_rank == 1
    assert set(result.timings_ms) == {"embed", "vector_search", "keyword_search", "rerank"}


def test_restricted_chunk_never_returned_to_other_users(retriever):
    for question in ["how often is an exit plan tested?", "Every exit plan", "12 months"]:
        for caller in (BOB, ("anyone",)):
            docs = {c.doc_id for c in retriever.retrieve(question, caller, top_k=50).chunks}
            assert "exit-plan" not in docs


def test_no_principal_means_no_result(retriever):
    assert retriever.retrieve("exit plan", ()).chunks == []
    assert retriever.retrieve("exit plan", ("user:nobody@bank.example",)).chunks == []


def test_rows_are_matched_with_their_language_stemming(retriever):
    # "reported" / "reporting" share the English stem "report".
    docs = [c.article for c in retriever.retrieve("report incidents", BOB).chunks]
    assert docs[0] == "Incident reporting"


def test_strategy_filter(retriever):
    assert retriever.retrieve("exit plan", ALICE, strategy=ChunkStrategy.FIXED).chunks == []
