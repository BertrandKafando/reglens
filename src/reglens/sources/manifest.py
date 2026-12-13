"""Public regulations listed in corpus/manifest.yaml: download + SHA-256 verification.

    python -m reglens.sources.manifest            # download missing files, verify hashes
    python -m reglens.sources.manifest --record   # write hashes of files whose sha256 is null

A hash mismatch is an error: the source changed and must be reviewed by a human.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from datetime import date
from pathlib import Path

import httpx
import yaml
from pydantic import BaseModel, Field

from reglens.schemas import Language, Principal, Regulation, SourceKind
from reglens.sources.base import FileFormat, SourceDocument

USER_AGENT = "reglens-corpus-downloader/0.1"


class ManifestDoc(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9-]+$")
    regulation: Regulation
    title: str
    language: Language
    format: FileFormat
    download_url: str
    # HTTP content negotiation (EU Publications Office Cellar API).
    accept: str | None = None
    accept_language: str | None = None
    # Human-readable official page, used in citations.
    source_url: str
    version_date: date | None = None
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    # Required, no default: access must be stated explicitly, even for public texts.
    allowed_principals: list[Principal]
    expected_articles: int | None = None

    @property
    def filename(self) -> str:
        return f"{self.id}.{self.format}"


class Manifest(BaseModel):
    documents: list[ManifestDoc]


def load_manifest(path: str | Path) -> Manifest:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return Manifest.model_validate(data)


def record_sha256(manifest_text: str, doc_id: str, sha256: str) -> str:
    """Set `sha256:` in the block of `doc_id`, keeping comments and layout intact."""
    block = re.compile(
        rf"(^\s*-\s+id:\s*{re.escape(doc_id)}\s*$.*?^\s*sha256:\s*)(\S+)",
        re.MULTILINE | re.DOTALL,
    )
    new_text, n = block.subn(lambda m: m.group(1) + f'"{sha256}"', manifest_text, count=1)
    if n != 1:
        raise ValueError(f"no sha256 field found for document {doc_id!r}")
    return new_text


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _download(doc: ManifestDoc, dest: Path) -> None:
    headers = {"User-Agent": USER_AGENT}
    if doc.accept:
        headers["Accept"] = doc.accept
    if doc.accept_language:
        headers["Accept-Language"] = doc.accept_language
    tmp = dest.with_suffix(dest.suffix + ".part")
    with httpx.stream(
        "GET", doc.download_url, headers=headers, follow_redirects=True, timeout=120
    ) as r:
        r.raise_for_status()
        with tmp.open("wb") as f:
            for chunk in r.iter_bytes():
                f.write(chunk)
    if tmp.stat().st_size == 0:
        tmp.unlink()
        raise RuntimeError(f"{doc.id}: empty response from {doc.download_url}")
    tmp.replace(dest)


class ManifestSource:
    """Serves documents that `download` has fetched and verified."""

    kind = SourceKind.MANIFEST

    def __init__(self, manifest_path: str | Path, raw_dir: str | Path) -> None:
        self.manifest = load_manifest(manifest_path)
        self.raw_dir = Path(raw_dir)

    def _path(self, doc_id: str) -> Path:
        doc = next(d for d in self.manifest.documents if d.id == doc_id)
        return self.raw_dir / doc.filename

    def list_documents(self) -> list[SourceDocument]:
        docs = []
        for d in self.manifest.documents:
            if d.sha256 is None:
                raise RuntimeError(f"{d.id}: sha256 not recorded; run the download first")
            if d.version_date is None:
                raise RuntimeError(f"{d.id}: version_date missing in the manifest")
            docs.append(
                SourceDocument(
                    source=self.kind,
                    doc_id=d.id,
                    title=d.title,
                    version=d.sha256,
                    format=d.format,
                    language=d.language,
                    regulation=d.regulation,
                    version_date=d.version_date,
                    source_url=d.source_url,
                    allowed_principals=tuple(d.allowed_principals),
                    expected_articles=d.expected_articles,
                )
            )
        return docs

    def fetch(self, doc: SourceDocument) -> Path:
        path = self._path(doc.doc_id)
        if not path.exists():
            raise FileNotFoundError(f"{path} missing; run `make corpus`")
        if sha256_file(path) != doc.version:
            raise RuntimeError(f"{doc.doc_id}: sha256 mismatch, source changed")
        return path


def download_all(manifest_path: Path, raw_dir: Path, record: bool) -> int:
    manifest = load_manifest(manifest_path)
    raw_dir.mkdir(parents=True, exist_ok=True)
    manifest_text = manifest_path.read_text(encoding="utf-8")
    errors = 0
    for doc in manifest.documents:
        dest = raw_dir / doc.filename
        if not dest.exists():
            print(f"[download]   {doc.id} <- {doc.download_url}")
            _download(doc, dest)
        digest = sha256_file(dest)
        if doc.sha256 is None:
            if record:
                manifest_text = record_sha256(manifest_text, doc.id, digest)
                print(f"[record]     {doc.id} sha256={digest}")
            else:
                print(f"[unverified] {doc.id} sha256={digest} (run with --record)")
        elif doc.sha256 != digest:
            print(f"[MISMATCH]   {doc.id}: expected {doc.sha256}, got {digest}", file=sys.stderr)
            errors += 1
        else:
            print(f"[ok]         {doc.id}")
    if record:
        manifest_path.write_text(manifest_text, encoding="utf-8")
    return 1 if errors else 0


def main(argv: list[str] | None = None) -> int:
    from reglens.config import get_settings

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true", help="record missing sha256")
    args = parser.parse_args(argv)
    s = get_settings()
    return download_all(Path(s.manifest_path), Path(s.corpus_dir), args.record)


if __name__ == "__main__":
    sys.exit(main())
