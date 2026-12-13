"""The contracts shared by every component. Change with care: eval results depend on them."""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

DISCLAIMER = "RegLens is a demo, not legal advice. Always check the official text."

Language = Literal["fr", "en"]

# Access principals, mirroring the source system's ACL:
#   anyone | user:<email> | group:<email> | domain:<domain>
PRINCIPAL_PATTERN = r"^(anyone|user:[^\s@:]+@[^\s@:]+|group:[^\s@:]+@[^\s@:]+|domain:[a-z0-9.-]+)$"
Principal = Annotated[str, StringConstraints(pattern=PRINCIPAL_PATTERN)]
ANYONE: Principal = "anyone"


class Regulation(StrEnum):
    DORA = "DORA"
    GDPR = "GDPR"
    AI_ACT = "AI_ACT"
    BCEAO_003_03_2025 = "BCEAO_003_03_2025"


class SourceKind(StrEnum):
    MANIFEST = "manifest"  # public regulations listed in corpus/manifest.yaml
    GDRIVE = "gdrive"  # company documents in a Google Drive folder
    LOCAL = "local"  # synthetic internal documents of this repo (reproducible eval)
    REGISTER = "register"  # result of a SQL query on the register (not indexed)


class ChunkStrategy(StrEnum):
    STRUCTURE = "A"  # per article / section / paragraph
    FIXED = "B"  # fixed-size with overlap (baseline)


class AnswerStatus(StrEnum):
    ANSWERED = "answered"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    REFUSED = "refused"  # out of scope or unsafe
    # Greeting, thanks or a question about RegLens itself: no regulatory content, no source.
    CONVERSATION = "conversation"


def make_chunk_id(doc_hash: str, strategy: ChunkStrategy | str, article: str, position: int) -> str:
    """Deterministic chunk ID: same document + strategy + article + position -> same ID.

    The strategy is part of the ID because chunks of both strategies share one table.
    ACLs are not: a permission change must never change chunk IDs.
    """
    strategy = ChunkStrategy(strategy)
    if not doc_hash or not article or position < 0:
        raise ValueError("doc_hash and article must be non-empty, position >= 0")
    return f"{doc_hash[:16]}:{strategy.value}:{article}:{position}"


class Chunk(BaseModel):
    model_config = ConfigDict(frozen=True)

    chunk_id: str
    source: SourceKind
    doc_id: str  # manifest id ("dora-en") or Drive file id
    doc_title: str
    doc_hash: str
    regulation: Regulation | None = None  # None for internal documents
    article: str  # "Art. 28", "Recital 12", "Annex I", or a section title for internal docs
    # Every article the text covers, in order, starting with `article`. One for strategy A;
    # a fixed-size window (B) can span several. Used to score retrieval fairly.
    articles: tuple[str, ...] = ()
    chapter: str | None = None
    position: int = Field(ge=0)
    language: Language
    version_date: date
    # Deny by default: an empty list matches nobody.
    allowed_principals: tuple[Principal, ...] = ()
    source_url: str
    strategy: ChunkStrategy
    text: str = Field(min_length=1)

    @model_validator(mode="after")
    def _check(self) -> Chunk:
        expected = make_chunk_id(self.doc_hash, self.strategy, self.article, self.position)
        if self.chunk_id != expected:
            raise ValueError(f"chunk_id must be {expected!r}, got {self.chunk_id!r}")
        if self.source is SourceKind.MANIFEST and self.regulation is None:
            raise ValueError("a manifest (public regulation) chunk needs a regulation")
        if not self.articles:
            object.__setattr__(self, "articles", (self.article,))
        elif self.articles[0] != self.article or len(set(self.articles)) != len(self.articles):
            raise ValueError("articles must start with article and hold no duplicate")
        return self


class RetrievedChunk(BaseModel):
    """A chunk returned by retrieval, with the scores that ranked it (shown in the UI)."""

    model_config = ConfigDict(frozen=True)

    chunk_id: str
    doc_id: str
    doc_title: str
    source: SourceKind
    regulation: Regulation | None = None
    article: str
    articles: tuple[str, ...] = ()  # every article the chunk covers (see Chunk.articles)
    chapter: str | None = None
    language: Language
    source_url: str
    text: str
    vector_rank: int | None = None  # 1-based rank in the vector search, None = not found
    keyword_rank: int | None = None  # 1-based rank in the full-text search
    rrf_score: float
    rerank_score: float | None = None

    def citation(self) -> Citation:
        return Citation(
            doc_title=self.doc_title,
            regulation=self.regulation,
            article=self.article,
            chunk_id=self.chunk_id,
            source_url=self.source_url,
        )


class Citation(BaseModel):
    model_config = ConfigDict(frozen=True)

    doc_title: str = Field(min_length=1)
    regulation: Regulation | None = None
    article: str = Field(min_length=1)
    chunk_id: str = Field(min_length=1)
    source_url: str = Field(min_length=1)


class Answer(BaseModel):
    question: str
    status: AnswerStatus
    text: str
    citations: list[Citation] = Field(default_factory=list)
    sql: str | None = None  # executed query, when the SQL tool was used
    generator: str | None = None
    disclaimer: str = DISCLAIMER

    @model_validator(mode="after")
    def _answered_needs_evidence(self) -> Answer:
        # An answer without a valid citation is a failure, not a warning.
        if self.status is AnswerStatus.ANSWERED and not (self.citations or self.sql):
            raise ValueError("an answered question must carry citations or the executed SQL")
        # Small talk carries no evidence, so it must not look like it does.
        if self.status is AnswerStatus.CONVERSATION and (self.citations or self.sql):
            raise ValueError("a conversational reply carries no citation and no SQL")
        return self


class EvalItem(BaseModel):
    """One line of eval/golden_v*.jsonl. Every item is human-checked against the source."""

    id: str
    question: str
    language: Language
    expected_articles: list[str] = Field(default_factory=list)  # e.g. ["DORA Art. 28"]
    reference_answer: str | None = None
    user: str | None = None  # demo user email from config/groups.yaml; None = anonymous
    answerable: bool = True
    human_verified: bool = False

    @model_validator(mode="after")
    def _answerable_has_targets(self) -> EvalItem:
        if self.answerable and not self.expected_articles:
            raise ValueError("an answerable item needs at least one expected article")
        return self
