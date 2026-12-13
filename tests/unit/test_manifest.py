from pathlib import Path

import pytest
from pydantic import ValidationError

from reglens.sources.manifest import ManifestDoc, ManifestSource, load_manifest, record_sha256

ROOT = Path(__file__).resolve().parents[2]

SAMPLE = """\
documents:
  - id: doc-a
    sha256: null   # comment kept
    title: A
  - id: doc-b
    sha256: null
"""


def test_repository_manifest_is_valid():
    manifest = load_manifest(ROOT / "corpus" / "manifest.yaml")
    ids = [d.id for d in manifest.documents]
    assert len(ids) == len(set(ids))
    for d in manifest.documents:
        assert d.allowed_principals, f"{d.id}: ACL must be explicit"


def test_record_sha256_targets_one_block_and_keeps_comments():
    out = record_sha256(SAMPLE, "doc-b", "b" * 64)
    assert f'sha256: "{"b" * 64}"' in out
    assert "sha256: null   # comment kept" in out


def test_record_sha256_unknown_doc():
    with pytest.raises(ValueError):
        record_sha256(SAMPLE, "doc-z", "b" * 64)


def test_acl_is_required():
    with pytest.raises(ValidationError):
        ManifestDoc(
            id="x",
            regulation="DORA",
            title="x",
            language="en",
            format="html",
            download_url="http://x",
            source_url="http://x",
        )


def test_source_refuses_unverified_documents(tmp_path):
    manifest = tmp_path / "m.yaml"
    manifest.write_text(
        "documents:\n"
        "  - {id: x, regulation: DORA, title: x, language: en, format: html,\n"
        "     download_url: 'http://x', source_url: 'http://x', version_date: 2022-12-27,\n"
        "     sha256: null, allowed_principals: [anyone]}\n",
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="sha256 not recorded"):
        ManifestSource(manifest, tmp_path).list_documents()


def test_source_detects_tampered_file(tmp_path):
    (tmp_path / "x.html").write_text("tampered", encoding="utf-8")
    manifest = tmp_path / "m.yaml"
    manifest.write_text(
        "documents:\n"
        "  - {id: x, regulation: DORA, title: x, language: en, format: html,\n"
        "     download_url: 'http://x', source_url: 'http://x', version_date: 2022-12-27,\n"
        f"     sha256: '{'0' * 64}', allowed_principals: [anyone]}}\n",
        encoding="utf-8",
    )
    src = ManifestSource(manifest, tmp_path)
    with pytest.raises(RuntimeError, match="mismatch"):
        src.fetch(src.list_documents()[0])
