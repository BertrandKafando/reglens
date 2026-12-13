"""Chunking strategies. Pure functions: segments in, `Chunk`s out.

A (structure-aware): one chunk per article; a long article is split on paragraph
  boundaries into groups of at most `max_words`. Each chunk starts with a header
  ("DORA Art. 28 — General principles") so it is self-describing.
B (fixed-size baseline): the whole document as one word stream, windows of
  `size` words with `overlap`; a window is attributed to the article where it starts.
  No header: this is the naive baseline the comparison is made against.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from reglens.schemas import Chunk, ChunkStrategy, make_chunk_id
from reglens.sources.base import SourceDocument


@dataclass(frozen=True)
class Segment:
    """A structural unit of a document: an article, a recital, an annex, a section."""

    article: str  # "Art. 28", "Recital 12", "Annex I", "Preamble", or a section title
    title: str | None = None
    chapter: str | None = None
    paragraphs: tuple[str, ...] = field(default_factory=tuple)

    @property
    def text(self) -> str:
        return "\n\n".join(self.paragraphs)


def _words(text: str) -> list[str]:
    return text.split()


def _split_long_paragraph(paragraph: str, max_words: int) -> list[str]:
    words = _words(paragraph)
    return [" ".join(words[i : i + max_words]) for i in range(0, len(words), max_words)]


def group_paragraphs(paragraphs: tuple[str, ...], max_words: int) -> list[str]:
    """Greedily pack consecutive paragraphs into groups of at most `max_words` words."""
    groups: list[str] = []
    current: list[str] = []
    count = 0
    for p in paragraphs:
        n = len(_words(p))
        if n == 0:
            continue
        if n > max_words:
            if current:
                groups.append("\n\n".join(current))
                current, count = [], 0
            groups.extend(_split_long_paragraph(p, max_words))
            continue
        if count + n > max_words and current:
            groups.append("\n\n".join(current))
            current, count = [], 0
        current.append(p)
        count += n
    if current:
        groups.append("\n\n".join(current))
    return groups


def _header(doc: SourceDocument, seg: Segment) -> str:
    prefix = doc.regulation.value if doc.regulation else doc.title
    head = f"{prefix} {seg.article}"
    return f"{head} — {seg.title}" if seg.title else head


def _make_chunk(
    doc: SourceDocument,
    doc_hash: str,
    strategy: ChunkStrategy,
    seg: Segment,
    pos: int,
    text: str,
    articles: tuple[str, ...] = (),
) -> Chunk:
    if doc.version_date is None:
        raise ValueError(f"{doc.doc_id}: version_date is required to build chunks")
    return Chunk(
        chunk_id=make_chunk_id(doc_hash, strategy, seg.article, pos),
        source=doc.source,
        doc_id=doc.doc_id,
        doc_title=doc.title,
        doc_hash=doc_hash,
        regulation=doc.regulation,
        article=seg.article,
        articles=articles or (seg.article,),
        chapter=seg.chapter,
        position=pos,
        language=doc.language,
        version_date=doc.version_date,
        allowed_principals=doc.allowed_principals,
        source_url=doc.source_url,
        strategy=strategy,
        text=text,
    )


def chunk_structure(
    doc: SourceDocument, doc_hash: str, segments: list[Segment], max_words: int
) -> list[Chunk]:
    chunks: list[Chunk] = []
    for seg in segments:
        header = _header(doc, seg)
        for pos, body in enumerate(group_paragraphs(seg.paragraphs, max_words)):
            chunks.append(
                _make_chunk(doc, doc_hash, ChunkStrategy.STRUCTURE, seg, pos, f"{header}\n\n{body}")
            )
    return chunks


def chunk_fixed(
    doc: SourceDocument, doc_hash: str, segments: list[Segment], size: int, overlap: int
) -> list[Chunk]:
    if overlap >= size:
        raise ValueError("overlap must be smaller than size")
    words: list[str] = []
    owner: list[int] = []  # index of the segment each word belongs to
    for i, seg in enumerate(segments):
        w = _words(seg.text)
        words.extend(w)
        owner.extend([i] * len(w))

    chunks: list[Chunk] = []
    step = size - overlap
    # Last window start that still adds unseen words; windows never start past the end.
    starts = range(0, max(len(words) - overlap, 1), step) if words else range(0)
    for pos, start in enumerate(starts):
        seg = segments[owner[start]]
        text = " ".join(words[start : start + size])
        covered = tuple(dict.fromkeys(segments[i].article for i in owner[start : start + size]))
        chunks.append(_make_chunk(doc, doc_hash, ChunkStrategy.FIXED, seg, pos, text, covered))
    return chunks
