"""GoogleDriveSource on an in-memory Drive: listing, versions, ACLs, fail-closed rules."""

import pytest

from reglens.schemas import SourceKind
from reglens.sources.gdrive import (
    DOCX_MIME,
    GOOGLE_DOC_MIME,
    GoogleDriveSource,
    PermissionsUnreadable,
    detect_language,
)
from tests.fake_drive import FakeDrive, perm

ROOT = "root-folder"


@pytest.fixture
def drive():
    d = FakeDrive()
    d.children[ROOT] = []
    return d


def _source(drive, tmp_path):
    return GoogleDriveSource(drive, ROOT, tmp_path / "cache", default_language="en")


def test_lists_supported_files_recursively_with_acl(drive, tmp_path):
    drive.add_file(ROOT, "f1", "Policy [FR]", GOOGLE_DOC_MIME, [perm("group", "risk@bank.example")])
    drive.add_folder(ROOT, "sub")
    drive.add_file(
        "sub", "f2", "Procedure.pdf", "application/pdf", [perm("user", "a@bank.example")], md5="abc"
    )
    drive.add_file(
        ROOT, "f3", "budget.xlsx", "application/vnd.ms-excel", [perm("user", "a@bank.example")]
    )

    docs = {d.doc_id: d for d in _source(drive, tmp_path).list_documents()}

    assert set(docs) == {"gdrive:f1", "gdrive:f2"}  # spreadsheet skipped
    d1, d2 = docs["gdrive:f1"], docs["gdrive:f2"]
    assert d1.source is SourceKind.GDRIVE and d1.regulation is None
    assert d1.format == "docx" and d1.language == "fr"
    assert d1.version == "modified:2025-06-01T10:00:00.000Z"  # Google Docs: no md5
    assert d1.allowed_principals == ("group:risk@bank.example",)
    assert d2.format == "pdf" and d2.version == "md5:abc" and d2.language == "en"
    assert d2.source_url.endswith("/f2/view")


def test_unreadable_permissions_fail_closed(drive, tmp_path):
    drive.add_file(ROOT, "f1", "Secret", DOCX_MIME, PermissionsUnreadable("403"))
    drive.add_file(ROOT, "f2", "Open", DOCX_MIME, [perm("user", "a@bank.example")])
    assert [d.doc_id for d in _source(drive, tmp_path).list_documents()] == ["gdrive:f2"]


def test_file_nobody_can_read_is_not_listed(drive, tmp_path):
    drive.add_file(ROOT, "f1", "Link only", DOCX_MIME, [perm("anyone", allowFileDiscovery=False)])
    assert _source(drive, tmp_path).list_documents() == []


def test_folder_listing_failure_aborts_instead_of_deleting(drive, tmp_path):
    drive.add_file(ROOT, "f1", "Policy", DOCX_MIME, [perm("user", "a@bank.example")])
    drive.fail_listing = True
    with pytest.raises(RuntimeError):
        _source(drive, tmp_path).list_documents()


def test_folder_cycles_do_not_loop(drive, tmp_path):
    drive.add_folder(ROOT, "sub")
    drive.children["sub"].append(
        {"id": ROOT, "name": "back", "mimeType": "application/vnd.google-apps.folder"}
    )
    drive.add_file("sub", "f1", "Policy", DOCX_MIME, [perm("user", "a@bank.example")])
    assert len(_source(drive, tmp_path).list_documents()) == 1


def test_acl_change_does_not_change_version(drive, tmp_path):
    drive.add_file(ROOT, "f1", "Policy", GOOGLE_DOC_MIME, [perm("group", "risk@bank.example")])
    src = _source(drive, tmp_path)
    before = src.list_documents()[0]
    drive.set_perms("f1", [perm("user", "cro@bank.example")])
    after = src.list_documents()[0]
    assert before.version == after.version
    assert after.allowed_principals == ("user:cro@bank.example",)


def test_fetch_exports_google_docs_and_caches_per_version(drive, tmp_path):
    drive.add_file(
        ROOT, "f1", "Policy", GOOGLE_DOC_MIME, [perm("user", "a@bank.example")], content=b"docx"
    )
    drive.add_file(
        ROOT,
        "f2",
        "Scan.pdf",
        "application/pdf",
        [perm("user", "a@bank.example")],
        content=b"%PDF",
        md5="m",
    )
    src = _source(drive, tmp_path)
    docs = {d.doc_id: d for d in src.list_documents()}

    p1 = src.fetch(docs["gdrive:f1"])
    src.fetch(docs["gdrive:f1"])  # cached: no second download
    p2 = src.fetch(docs["gdrive:f2"])

    assert p1.read_bytes() == b"docx" and p1.suffix == ".docx"
    assert p2.read_bytes() == b"%PDF" and p2.suffix == ".pdf"
    assert drive.downloads == [("f1", DOCX_MIME), ("f2", None)]


def test_missing_folder_id_is_rejected(drive, tmp_path):
    with pytest.raises(ValueError):
        GoogleDriveSource(drive, "", tmp_path)


@pytest.mark.parametrize(
    ("name", "expected"),
    [("Politique [FR]", "fr"), ("Policy (EN).pdf", "en"), ("Policy", "en"), ("FRAUD policy", "en")],
)
def test_language_tag(name, expected):
    assert detect_language(name, "en") == expected


def test_connector_account_is_not_a_reader(drive, tmp_path):
    sa = "reglens@project.iam.gserviceaccount.com"
    drive.add_file(
        ROOT,
        "f1",
        "Shared",
        DOCX_MIME,
        [perm("user", sa, "writer"), perm("user", "a@bank.example")],
    )
    drive.add_file(ROOT, "f2", "Only SA", DOCX_MIME, [perm("user", sa.upper(), "writer")])
    src = GoogleDriveSource(drive, ROOT, tmp_path, connector_account=sa)
    docs = src.list_documents()
    assert [(d.doc_id, d.allowed_principals) for d in docs] == [
        ("gdrive:f1", ("user:a@bank.example",))
    ]
