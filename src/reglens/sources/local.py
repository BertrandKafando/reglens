"""Internal documents read from a folder of this repository, with ACLs from a YAML file.

    python -m reglens.ingest.run --source local      # = make ingest-internal

The same synthetic documents as the Google Drive demo folder (corpus/internal/), shared
as in corpus/internal/acl.yaml. It makes the evaluation reproducible on any machine and
in CI: no Drive account, no real e-mail address in the golden set.

Deny by default, like the Drive connector: a file the ACL file does not list is not
indexed, and an entry with no principal is skipped.
"""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from reglens.schemas import Language, Principal, SourceKind
from reglens.sources.base import SourceDocument
from reglens.sources.manifest import sha256_file

log = logging.getLogger(__name__)


class LocalDoc(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file: str = Field(pattern=r"^[A-Za-z0-9._-]+\.md$")
    title: str
    language: Language
    version_date: date
    # Required, no default: access must be stated explicitly.
    allowed_principals: list[Principal]


class LocalAcl(BaseModel):
    model_config = ConfigDict(extra="forbid")

    documents: list[LocalDoc]


class LocalFolderSource:
    kind = SourceKind.LOCAL

    def __init__(self, folder: str | Path, acl_file: str | Path) -> None:
        self.folder = Path(folder)
        self.acl = LocalAcl.model_validate(
            yaml.safe_load(Path(acl_file).read_text(encoding="utf-8"))
        )

    def list_documents(self) -> list[SourceDocument]:
        docs = []
        for entry in self.acl.documents:
            path = self.folder / entry.file
            principals = tuple(sorted(set(entry.allowed_principals)))
            if not principals:
                log.warning("%s: no principal, not indexed (deny by default)", entry.file)
                continue
            if not path.is_file():
                raise FileNotFoundError(f"{path} is listed in the ACL file but does not exist")
            docs.append(
                SourceDocument(
                    source=SourceKind.LOCAL,
                    doc_id=f"local:{path.stem}",
                    title=entry.title,
                    version=sha256_file(path),
                    format="md",
                    language=entry.language,
                    version_date=entry.version_date,
                    source_url=path.as_posix(),
                    allowed_principals=principals,
                )
            )
        return docs

    def fetch(self, doc: SourceDocument) -> Path:
        return self.folder / f"{doc.doc_id.removeprefix('local:')}.md"
