"""Map a source system's permissions to RegLens principals. Pure functions, no I/O.

Principals: `anyone | user:<email> | group:<email> | domain:<domain>`.

Rules (each one has a test in tests/unit/test_acl.py):
- Every Drive role (reader … owner) can read, so every role grants read.
- A permission marked `deleted`, pending an ownership transfer, or past its
  `expirationTime` grants nothing.
- "Anyone with the link" / "anyone at <domain> with the link" (`allowFileDiscovery`
  false) grants nothing: the source only lets people who already hold the link open
  the file, and search would make it discoverable. RegLens never grants more than the
  source does. Only discoverable `anyone` / `domain` shares are mirrored.
- A permission whose type is unknown or whose email/domain is missing grants nothing.
- No readable permission at all → empty ACL → the document is visible to nobody.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

from reglens.schemas import ANYONE, PRINCIPAL_PATTERN, Principal

_PRINCIPAL_RE = re.compile(PRINCIPAL_PATTERN)

READ_ROLES = frozenset({"reader", "commenter", "writer", "fileOrganizer", "organizer", "owner"})


def _expired(perm: Mapping[str, Any], now: datetime) -> bool:
    raw = perm.get("expirationTime")
    if not raw:
        return False
    expires = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    return expires <= now


def drive_permission_to_principal(
    perm: Mapping[str, Any], now: datetime | None = None
) -> Principal | None:
    """One Drive `permissions` resource → a principal, or None if it grants no read."""
    now = now or datetime.now(UTC)
    if perm.get("deleted") or perm.get("pendingOwner") or _expired(perm, now):
        return None
    if perm.get("role") not in READ_ROLES:
        return None
    kind = perm.get("type")
    if kind in ("user", "group"):
        email = str(perm.get("emailAddress") or "").strip().lower()
        principal = f"{kind}:{email}" if email else None
    elif kind == "domain":
        if not perm.get("allowFileDiscovery", False):
            return None  # "anyone at <domain> with the link"
        domain = str(perm.get("domain") or "").strip().lower()
        principal = f"domain:{domain}" if domain else None
    elif kind == "anyone":
        if not perm.get("allowFileDiscovery", False):
            return None  # "anyone with the link"
        principal = ANYONE
    else:
        return None
    if principal is None or not _PRINCIPAL_RE.match(principal):
        return None
    return principal


def drive_permissions_to_principals(
    perms: Iterable[Mapping[str, Any]], now: datetime | None = None
) -> tuple[Principal, ...]:
    """Whole ACL → sorted, de-duplicated principals (sorted so the diff is stable)."""
    found = {p for perm in perms if (p := drive_permission_to_principal(perm, now)) is not None}
    return tuple(sorted(found))
