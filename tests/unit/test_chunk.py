from datetime import date

import pytest

from reglens.ingest.chunk import Segment, chunk_fixed, chunk_structure, group_paragraphs
from reglens.schemas import ChunkStrategy, Regulation, SourceKind
from reglens.sources.base import SourceDocument

DOC = SourceDocument(
    source=SourceKind.MANIFEST,
    doc_id="dora-en",
    title="DORA",
    version="v1",
    format="html",
    language="en",
    regulation=Regulation.DORA,
    version_date=date(2022, 12, 27),
    source_url="https://eur-lex.europa.eu/eli/reg/2022/2554/oj/eng",
    allowed_principals=("anyone",),
)
HASH = "f" * 64


def _w(n, tag="w"):
    return " ".join(f"{tag}{i}" for i in range(n))


SEGMENTS = [
    Segment("Art. 1", "Subject matter", "CHAPTER I", (_w(10, "a"), _w(10, "b"))),
    Segment("Art. 2", None, "CHAPTER I", (_w(30, "c"), _w(30, "d"), _w(30, "e"))),
]


def test_group_paragraphs_respects_limit_and_order():
    groups = group_paragraphs((_w(30), _w(30), _w(30)), max_words=70)
    assert [len(g.split()) for g in groups] == [60, 30]


def test_group_paragraphs_splits_oversized_paragraph():
    groups = group_paragraphs((_w(5), _w(25)), max_words=10)
    assert [len(g.split()) for g in groups] == [5, 10, 10, 5]


def test_structure_one_chunk_per_short_article_with_header():
    chunks = chunk_structure(DOC, HASH, SEGMENTS, max_words=100)
    a1 = [c for c in chunks if c.article == "Art. 1"]
    assert len(a1) == 1
    assert a1[0].text.startswith("DORA Art. 1 — Subject matter\n\n")
    assert a1[0].chapter == "CHAPTER I"
    assert a1[0].allowed_principals == ("anyone",)


def test_structure_long_article_split_on_paragraphs():
    chunks = [
        c for c in chunk_structure(DOC, HASH, SEGMENTS, max_words=60) if c.article == "Art. 2"
    ]
    assert [c.position for c in chunks] == [0, 1]
    assert all(c.text.startswith("DORA Art. 2\n\n") for c in chunks)


def test_chunking_is_deterministic():
    a = chunk_structure(DOC, HASH, SEGMENTS, max_words=60)
    b = chunk_structure(DOC, HASH, SEGMENTS, max_words=60)
    assert [c.chunk_id for c in a] == [c.chunk_id for c in b]
    assert len({c.chunk_id for c in a}) == len(a)


def test_fixed_windows_overlap_and_attribution():
    chunks = chunk_fixed(DOC, HASH, SEGMENTS, size=40, overlap=10)
    words = [c.text.split() for c in chunks]
    assert all(len(w) <= 40 for w in words)
    assert words[0][-10:] == words[1][:10]  # overlap
    assert chunks[0].article == "Art. 1"  # starts in Art. 1
    assert chunks[1].article == "Art. 2"  # starts at word 30, inside Art. 2
    assert {c.strategy for c in chunks} == {ChunkStrategy.FIXED}
    # Every word of the document is covered.
    total = sum(len(s.text.split()) for s in SEGMENTS)
    covered = {w for ws in words for w in ws}
    assert len(covered) == total
    assert len({c.chunk_id for c in chunks}) == len(chunks)


def test_fixed_rejects_bad_overlap():
    with pytest.raises(ValueError):
        chunk_fixed(DOC, HASH, SEGMENTS, size=10, overlap=10)


def test_fixed_window_lists_every_article_it_covers():
    chunks = chunk_fixed(DOC, HASH, SEGMENTS, size=40, overlap=10)
    assert chunks[0].articles == ("Art. 1", "Art. 2")  # words 0-39 span both articles
    assert chunks[1].articles == ("Art. 2",)


def test_structure_chunk_covers_its_own_article():
    chunks = chunk_structure(DOC, HASH, SEGMENTS, max_words=100)
    assert all(c.articles == (c.article,) for c in chunks)


def test_chunk_articles_must_start_with_its_article():
    chunk = chunk_structure(DOC, HASH, SEGMENTS, max_words=100)[0]
    data = chunk.model_dump()
    with pytest.raises(ValueError):
        type(chunk).model_validate({**data, "articles": ("Art. 2", "Art. 1")})
    with pytest.raises(ValueError):
        type(chunk).model_validate({**data, "articles": ("Art. 1", "Art. 1")})
    assert type(chunk).model_validate({**data, "articles": ()}).articles == ("Art. 1",)
