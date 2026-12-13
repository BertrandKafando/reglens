"""Who is asking → which principals → which chunks they may retrieve.

The caller is a demo user picked in the UI / API (no real login). Their principals
come from the static directory `config/groups.yaml`:
    anyone, user:<email>, group:<g> for each listed group, domain:<d> if <d> is listed.

Deny by default:
- anonymous caller → `anyone` only;
- unknown user → `UnknownUser` (the API answers 400), never a guessed identity;
- a domain principal is only granted for domains listed in the directory (an email
  address alone does not prove membership of a Google Workspace domain).

Access is enforced in SQL with `ACCESS_FILTER` (`&&` = arrays overlap), never only in
the prompt. Retrieval (Day 3) appends this filter to every query.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated

import psycopg
import yaml
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from reglens.schemas import ANYONE, ChunkStrategy, Principal

ACCESS_FILTER = "allowed_principals && %(principals)s::text[]"


Email = Annotated[
    str, StringConstraints(strip_whitespace=True, to_lower=True, pattern=r"^[^\s@:]+@[^\s@:]+$")
]


class UnknownUser(LookupError):
    pass


class DemoUser(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    groups: tuple[Email, ...] = ()


class Directory(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    domains: tuple[str, ...] = ()
    users: dict[Email, DemoUser] = Field(default_factory=dict)
    # Who may query the register of information through the SQL tool. Deny by default:
    # empty = nobody. Same principal syntax as document ACLs.
    register_readers: tuple[Principal, ...] = ()


def load_directory(path: str | Path) -> Directory:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return Directory.model_validate(data)


@lru_cache
def cached_directory(path: str) -> Directory:
    return load_directory(path)


def caller_principals(user: str | None, directory: Directory) -> tuple[Principal, ...]:
    if user is None:
        return (ANYONE,)
    email = user.strip().lower()
    entry = directory.users.get(email)
    if entry is None:
        raise UnknownUser(f"unknown demo user: {user}")
    principals: set[str] = {ANYONE, f"user:{email}"}
    principals.update(f"group:{g.lower()}" for g in entry.groups)
    domain = email.rsplit("@", 1)[1]
    if domain in {d.lower() for d in directory.domains}:
        principals.add(f"domain:{domain}")
    return tuple(sorted(principals))


def can_query_register(principals: tuple[Principal, ...], directory: Directory) -> bool:
    return bool(set(principals) & set(directory.register_readers))


def visible_documents(
    conn: psycopg.Connection, principals: tuple[Principal, ...], strategy: ChunkStrategy
) -> list[str]:
    """IDs of the documents the caller can retrieve at least one chunk of."""
    rows = conn.execute(
        f"SELECT DISTINCT doc_id FROM chunks WHERE strategy = %(strategy)s AND {ACCESS_FILTER} "
        "ORDER BY doc_id",
        {"strategy": strategy.value, "principals": list(principals)},
    )
    return [r[0] for r in rows]
