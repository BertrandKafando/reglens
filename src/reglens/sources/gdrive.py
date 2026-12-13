"""`GoogleDriveSource`: company documents in a Google Drive folder, with their ACLs.

Access: a service account with the read-only scope `drive.readonly`, on a folder
shared with it. The service account key path comes from `.env`; the key is never
committed nor logged.

- Listing: every file under the folder (sub-folders included), not trashed.
- Version: `md5Checksum` for uploaded files, `modifiedTime` for Google Docs (which
  have no checksum). Neither changes when only the sharing changes, so a permission
  change is an ACL-only update: no re-download, no re-embedding.
- Content: Google Docs are exported to DOCX (headings preserved exactly, no layout
  model or OCR needed); PDF / DOCX / HTML are downloaded as-is.
- ACL: `permissions.list` → principals (see `acl.py`). Fail closed: a file whose
  permissions cannot be read is left out of the listing, so it is never indexed,
  and removed from the index if it was. A failure to list the folder itself aborts
  the sync instead (a partial listing would wrongly delete documents).

The Google SDK is only imported here (`GoogleApiDriveClient`), lazily; the rest of
the class works on the small `DriveClient` protocol, so tests use an in-memory fake.
"""

from __future__ import annotations

import hashlib
import io
import logging
import re
from collections.abc import Iterator
from datetime import date, datetime
from pathlib import Path
from typing import Any, Protocol

from reglens.schemas import Language, SourceKind
from reglens.sources.acl import drive_permissions_to_principals
from reglens.sources.base import FileFormat, SourceDocument

log = logging.getLogger(__name__)

SCOPES = ("https://www.googleapis.com/auth/drive.readonly",)  # never widen this

FOLDER_MIME = "application/vnd.google-apps.folder"
GOOGLE_DOC_MIME = "application/vnd.google-apps.document"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

# Drive MIME type -> (format we parse, export MIME type for Google-native files or None)
SUPPORTED: dict[str, tuple[FileFormat, str | None]] = {
    GOOGLE_DOC_MIME: ("docx", DOCX_MIME),
    DOCX_MIME: ("docx", None),
    "application/pdf": ("pdf", None),
    "text/html": ("html", None),
}

FILE_FIELDS = "id, name, mimeType, md5Checksum, modifiedTime, webViewLink"
PERMISSION_FIELDS = (
    "id, type, role, emailAddress, domain, allowFileDiscovery, deleted, "
    "expirationTime, pendingOwner"
)

_LANG_TAG_RE = re.compile(r"[\[(](FR|EN)[\])]", re.IGNORECASE)


class DriveClient(Protocol):
    def list_children(self, folder_id: str) -> list[dict[str, Any]]: ...

    def list_permissions(self, file_id: str) -> list[dict[str, Any]]: ...

    def download(self, file_id: str, export_mime: str | None) -> bytes: ...


class PermissionsUnreadable(RuntimeError):
    pass


def detect_language(name: str, default: Language) -> Language:
    """A "[FR]" / "(EN)" tag in the file name, else the configured default."""
    m = _LANG_TAG_RE.search(name)
    return m.group(1).lower() if m else default  # type: ignore[return-value]


def file_version(f: dict[str, Any]) -> str:
    if f.get("md5Checksum"):
        return f"md5:{f['md5Checksum']}"
    return f"modified:{f['modifiedTime']}"


def doc_id_for(file_id: str) -> str:
    return f"gdrive:{file_id}"


class GoogleDriveSource:
    kind = SourceKind.GDRIVE

    def __init__(
        self,
        client: DriveClient,
        folder_id: str,
        cache_dir: str | Path,
        default_language: Language = "en",
        connector_account: str | None = None,
    ) -> None:
        if not folder_id:
            raise ValueError("GDRIVE_FOLDER_ID is not set")
        self.client = client
        self.folder_id = folder_id
        self.cache_dir = Path(cache_dir)
        self.default_language = default_language
        # The connector's own identity (the service account) is not a person: drop it
        # from every ACL. A file shared only with it is then visible to nobody.
        self._ignored = {f"user:{connector_account.lower()}"} if connector_account else set()
        self._export: dict[str, str | None] = {}

    def _walk(self, folder_id: str, seen: set[str]) -> Iterator[dict[str, Any]]:
        if folder_id in seen:  # a folder can have several parents: never loop
            return
        seen.add(folder_id)
        for f in self.client.list_children(folder_id):
            if f["mimeType"] == FOLDER_MIME:
                yield from self._walk(f["id"], seen)
            else:
                yield f

    def list_documents(self) -> list[SourceDocument]:
        docs: list[SourceDocument] = []
        for f in self._walk(self.folder_id, set()):
            if f["mimeType"] not in SUPPORTED:
                log.info("skip %s (%s): unsupported type", f["name"], f["mimeType"])
                continue
            try:
                principals = drive_permissions_to_principals(self.client.list_permissions(f["id"]))
                principals = tuple(p for p in principals if p not in self._ignored)
            except Exception as e:  # fail closed: unreadable ACL -> not indexed for anyone
                log.warning("skip %s: permissions unreadable (%s), deny by default", f["name"], e)
                continue
            if not principals:
                log.warning("skip %s: no principal can read it (deny by default)", f["name"])
                continue
            fmt, export_mime = SUPPORTED[f["mimeType"]]
            self._export[f["id"]] = export_mime
            docs.append(
                SourceDocument(
                    source=SourceKind.GDRIVE,
                    doc_id=doc_id_for(f["id"]),
                    title=f["name"],
                    version=file_version(f),
                    format=fmt,
                    language=detect_language(f["name"], self.default_language),
                    regulation=None,
                    version_date=_date(f["modifiedTime"]),
                    source_url=f.get("webViewLink")
                    or f"https://drive.google.com/file/d/{f['id']}/view",
                    allowed_principals=principals,
                )
            )
        return docs

    def fetch(self, doc: SourceDocument) -> Path:
        file_id = doc.doc_id.removeprefix("gdrive:")
        tag = hashlib.sha256(doc.version.encode()).hexdigest()[:12]
        path = self.cache_dir / f"{file_id}-{tag}.{doc.format}"
        if not path.exists():
            data = self.client.download(file_id, self._export.get(file_id))
            if not data:
                raise RuntimeError(f"{doc.doc_id}: empty download")
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".part")
            tmp.write_bytes(data)
            tmp.replace(path)
        return path


def _date(rfc3339: str) -> date:
    return datetime.fromisoformat(rfc3339.replace("Z", "+00:00")).date()


class GoogleApiDriveClient:
    """`DriveClient` on the real Drive API v3, authenticated as a service account."""

    def __init__(self, service_account_file: str | Path) -> None:
        # Imported lazily: only the sync command needs the Google SDK.
        from google.oauth2 import service_account
        from googleapiclient.discovery import build

        creds = service_account.Credentials.from_service_account_file(
            str(service_account_file), scopes=list(SCOPES)
        )
        self.account_email: str = creds.service_account_email
        self._files = build("drive", "v3", credentials=creds, cache_discovery=False)

    def _paged(self, request_fn, key: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        token = None
        while True:
            resp = request_fn(token).execute()
            items.extend(resp.get(key, []))
            token = resp.get("nextPageToken")
            if not token:
                return items

    def list_children(self, folder_id: str) -> list[dict[str, Any]]:
        files = self._files.files()
        return self._paged(
            lambda token: files.list(
                q=f"'{folder_id}' in parents and trashed = false",
                fields=f"nextPageToken, files({FILE_FIELDS})",
                pageSize=100,
                pageToken=token,
                supportsAllDrives=True,
                includeItemsFromAllDrives=True,
            ),
            "files",
        )

    def list_permissions(self, file_id: str) -> list[dict[str, Any]]:
        perms = self._files.permissions()
        try:
            return self._paged(
                lambda token: perms.list(
                    fileId=file_id,
                    fields=f"nextPageToken, permissions({PERMISSION_FIELDS})",
                    pageToken=token,
                    supportsAllDrives=True,
                ),
                "permissions",
            )
        except Exception as e:
            raise PermissionsUnreadable(str(e)) from e

    def download(self, file_id: str, export_mime: str | None) -> bytes:
        from googleapiclient.http import MediaIoBaseDownload

        files = self._files.files()
        if export_mime:
            request = files.export_media(fileId=file_id, mimeType=export_mime)
        else:
            request = files.get_media(fileId=file_id, supportsAllDrives=True)
        buf = io.BytesIO()
        downloader = MediaIoBaseDownload(buf, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
        return buf.getvalue()
