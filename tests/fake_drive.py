"""In-memory Drive used by unit and integration tests (no network, no Google SDK)."""

from __future__ import annotations

from typing import Any

from reglens.sources.gdrive import FOLDER_MIME


def perm(kind: str, value: str | None = None, role: str = "reader", **extra: Any) -> dict:
    p: dict[str, Any] = {"type": kind, "role": role, **extra}
    if kind in ("user", "group"):
        p["emailAddress"] = value
    elif kind == "domain":
        p["domain"] = value
    return p


class FakeDrive:
    def __init__(self) -> None:
        self.children: dict[str, list[dict[str, Any]]] = {}
        self.perms: dict[str, list[dict[str, Any]] | Exception] = {}
        self.content: dict[str, bytes] = {}
        self.downloads: list[tuple[str, str | None]] = []
        self.fail_listing = False

    def add_folder(self, parent: str, folder_id: str) -> None:
        self.children.setdefault(parent, []).append(
            {"id": folder_id, "name": folder_id, "mimeType": FOLDER_MIME}
        )
        self.children.setdefault(folder_id, [])

    def add_file(
        self,
        parent: str,
        file_id: str,
        name: str,
        mime: str,
        perms: list[dict[str, Any]] | Exception,
        content: bytes = b"content",
        md5: str | None = None,
        modified: str = "2025-06-01T10:00:00.000Z",
    ) -> None:
        f = {"id": file_id, "name": name, "mimeType": mime, "modifiedTime": modified}
        if md5:
            f["md5Checksum"] = md5
        self.children.setdefault(parent, []).append(f)
        self.perms[file_id] = perms
        self.content[file_id] = content

    def set_perms(self, file_id: str, perms: list[dict[str, Any]] | Exception) -> None:
        self.perms[file_id] = perms

    def remove(self, file_id: str) -> None:
        for files in self.children.values():
            files[:] = [f for f in files if f["id"] != file_id]

    # --- DriveClient protocol ---------------------------------------------------
    def list_children(self, folder_id: str) -> list[dict[str, Any]]:
        if self.fail_listing:
            raise RuntimeError("Drive API unavailable")
        return [dict(f) for f in self.children.get(folder_id, [])]

    def list_permissions(self, file_id: str) -> list[dict[str, Any]]:
        p = self.perms[file_id]
        if isinstance(p, Exception):
            raise p
        return p

    def download(self, file_id: str, export_mime: str | None) -> bytes:
        self.downloads.append((file_id, export_mime))
        return self.content[file_id]
