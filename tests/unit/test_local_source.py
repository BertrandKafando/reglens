from pathlib import Path

import pytest
from pydantic import ValidationError

from reglens.retrieval.access import caller_principals, load_directory
from reglens.schemas import SourceKind
from reglens.sources.local import LocalFolderSource

ROOT = Path(__file__).resolve().parents[2]


def _write(tmp_path: Path, acl: str, files: dict[str, str]) -> LocalFolderSource:
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    (tmp_path / "acl.yaml").write_text(acl, encoding="utf-8")
    return LocalFolderSource(tmp_path, tmp_path / "acl.yaml")


ONE_DOC = """
documents:
  - file: a.md
    title: A
    language: en
    version_date: 2025-01-01
    allowed_principals: [group:team@example.com, group:team@example.com]
"""


def test_lists_documents_with_their_acl(tmp_path):
    source = _write(tmp_path, ONE_DOC, {"a.md": "# A\n\ntext", "unlisted.md": "# secret"})
    [doc] = source.list_documents()
    assert doc.source is SourceKind.LOCAL
    assert doc.doc_id == "local:a"
    assert doc.format == "md"
    assert doc.allowed_principals == ("group:team@example.com",)
    assert source.fetch(doc).read_text(encoding="utf-8") == "# A\n\ntext"


def test_unlisted_file_is_not_indexed(tmp_path):
    source = _write(tmp_path, ONE_DOC, {"a.md": "x", "unlisted.md": "secret"})
    assert [d.doc_id for d in source.list_documents()] == ["local:a"]


def test_empty_acl_is_not_indexed(tmp_path):
    acl = ONE_DOC.replace("[group:team@example.com, group:team@example.com]", "[]")
    source = _write(tmp_path, acl, {"a.md": "x"})
    assert source.list_documents() == []


def test_acl_must_be_stated(tmp_path):
    acl = ONE_DOC.split("    allowed_principals")[0]
    with pytest.raises(ValidationError):
        _write(tmp_path, acl, {"a.md": "x"})


def test_invalid_principal_is_rejected(tmp_path):
    acl = ONE_DOC.replace("[group:team@example.com, group:team@example.com]", "[everyone]")
    with pytest.raises(ValidationError):
        _write(tmp_path, acl, {"a.md": "x"})


def test_version_changes_with_content_only(tmp_path):
    source = _write(tmp_path, ONE_DOC, {"a.md": "v1"})
    v1 = source.list_documents()[0].version
    assert source.list_documents()[0].version == v1
    (tmp_path / "a.md").write_text("v2", encoding="utf-8")
    assert source.list_documents()[0].version != v1


def test_repo_acl_matches_the_sharing_matrix():
    """corpus/internal/acl.yaml against config/groups.yaml: who reads what (README matrix)."""
    source = LocalFolderSource(ROOT / "corpus/internal", ROOT / "corpus/internal/acl.yaml")
    directory = load_directory(ROOT / "config/groups.yaml")
    docs = {d.doc_id: set(d.allowed_principals) for d in source.list_documents()}

    def readable(user: str | None) -> set[str]:
        principals = set(caller_principals(user, directory))
        return {doc_id for doc_id, acl in docs.items() if acl & principals}

    assert readable("alice.compliance@example.com") == set(docs)
    assert readable("bob.it@example.com") == {
        "local:ict-third-party-risk-policy",
        "local:procedure-incidents-tic-fr",
    }
    assert readable("carol.analyst@example.com") == {"local:procedure-incidents-tic-fr"}
    assert readable(None) == set()
