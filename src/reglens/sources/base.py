"""The `DocumentSource` contract. Every source (manifest, Google Drive, later SharePoint)
returns the same `SourceDocument` and a local file; the ingestion pipeline never knows
where a document came from."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict

from reglens.schemas import Language, Principal, Regulation, SourceKind

FileFormat = Literal["html", "pdf", "docx", "md"]


class SourceDocument(BaseModel):
    model_config = ConfigDict(frozen=True)

    source: SourceKind
    doc_id: str
    title: str
    # Changes whenever the content changes (sha256, Drive md5Checksum / version).
    version: str
    format: FileFormat
    language: Language
    regulation: Regulation | None = None
    version_date: date | None = None
    source_url: str
    # ACL mirrored from the source system. Empty = nobody (deny by default).
    allowed_principals: tuple[Principal, ...] = ()
    # Official article count, when known: a parsing quality check.
    expected_articles: int | None = None


class DocumentSource(Protocol):
    kind: SourceKind

    def list_documents(self) -> list[SourceDocument]:
        """Current listing, with versions and ACLs. Cheap: no content download."""
        ...

    def fetch(self, doc: SourceDocument) -> Path:
        """Return a local file with the document's content (downloaded if needed)."""
        ...
