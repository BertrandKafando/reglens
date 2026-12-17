"""Storage of accounts, sessions and conversations: Postgres (schema `app`) in the real
app, in memory for unit tests and the offline demo. Same interface, same rules.

Every conversation read or write takes the account id: a conversation of another
account is "not found", never "forbidden" (its existence is not revealed).
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib.resources import files
from typing import Any, Protocol

from pydantic import BaseModel


class Account(BaseModel):
    id: int
    email: str
    name: str
    disabled: bool = False


class ConversationSummary(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime


class Turn(BaseModel):
    """One question and the response shown for it."""

    question: str
    standalone: str
    response: dict[str, Any]
    created_at: datetime


class Store(Protocol):
    # accounts (admin)
    def add_account(self, email: str, name: str, password_hash: str) -> Account: ...
    def set_password(self, email: str, password_hash: str) -> bool: ...
    def set_disabled(self, email: str, disabled: bool) -> bool: ...
    def list_accounts(self) -> list[Account]: ...
    def credentials(self, email: str) -> tuple[Account, str] | None: ...
    # sessions
    def create_session(self, account_id: int, token_hash: str, expires_at: datetime) -> None: ...
    def session_account(self, token_hash: str, now: datetime) -> Account | None: ...
    def delete_session(self, token_hash: str) -> None: ...
    def delete_sessions_of(self, account_id: int) -> None: ...
    # conversations
    def create_conversation(self, account_id: int, title: str) -> str: ...
    def list_conversations(self, account_id: int) -> list[ConversationSummary]: ...
    def owns(self, account_id: int, conversation_id: str) -> bool: ...
    def turns(self, account_id: int, conversation_id: str) -> list[Turn] | None: ...
    def add_turn(
        self,
        account_id: int,
        conversation_id: str,
        question: str,
        standalone: str,
        response: dict[str, Any],
    ) -> None: ...
    def delete_conversation(self, account_id: int, conversation_id: str) -> bool: ...


def _now() -> datetime:
    return datetime.now(UTC)


def _valid_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


@dataclass
class _Conv:
    account_id: int
    summary: ConversationSummary
    turns: list[Turn] = field(default_factory=list)


class MemoryStore:
    """In-process store for tests and the offline demo. Lost on restart."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._accounts: dict[str, tuple[Account, str]] = {}
        self._sessions: dict[str, tuple[int, datetime]] = {}
        self._convs: dict[str, _Conv] = {}

    def add_account(self, email: str, name: str, password_hash: str) -> Account:
        email = email.lower()
        with self._lock:
            if email in self._accounts:
                raise ValueError(f"account {email} already exists")
            account = Account(id=len(self._accounts) + 1, email=email, name=name)
            self._accounts[email] = (account, password_hash)
            return account

    def set_password(self, email: str, password_hash: str) -> bool:
        with self._lock:
            found = self._accounts.get(email.lower())
            if found:
                self._accounts[email.lower()] = (found[0], password_hash)
            return found is not None

    def set_disabled(self, email: str, disabled: bool) -> bool:
        with self._lock:
            found = self._accounts.get(email.lower())
            if found:
                account = found[0].model_copy(update={"disabled": disabled})
                self._accounts[email.lower()] = (account, found[1])
            return found is not None

    def list_accounts(self) -> list[Account]:
        return [a for a, _ in self._accounts.values()]

    def credentials(self, email: str) -> tuple[Account, str] | None:
        return self._accounts.get(email.lower())

    def create_session(self, account_id: int, token_hash: str, expires_at: datetime) -> None:
        self._sessions[token_hash] = (account_id, expires_at)

    def session_account(self, token_hash: str, now: datetime) -> Account | None:
        found = self._sessions.get(token_hash)
        if not found or found[1] <= now:
            return None
        return next((a for a, _ in self._accounts.values() if a.id == found[0]), None)

    def delete_session(self, token_hash: str) -> None:
        self._sessions.pop(token_hash, None)

    def delete_sessions_of(self, account_id: int) -> None:
        for token, (owner, _) in list(self._sessions.items()):
            if owner == account_id:
                self._sessions.pop(token, None)

    def create_conversation(self, account_id: int, title: str) -> str:
        cid, now = str(uuid.uuid4()), _now()
        summary = ConversationSummary(id=cid, title=title, created_at=now, updated_at=now)
        self._convs[cid] = _Conv(account_id, summary)
        return cid

    def list_conversations(self, account_id: int) -> list[ConversationSummary]:
        mine = [c.summary for c in self._convs.values() if c.account_id == account_id]
        return sorted(mine, key=lambda s: s.updated_at, reverse=True)

    def owns(self, account_id: int, conversation_id: str) -> bool:
        conv = self._convs.get(conversation_id)
        return conv is not None and conv.account_id == account_id

    def turns(self, account_id: int, conversation_id: str) -> list[Turn] | None:
        if not self.owns(account_id, conversation_id):
            return None
        return list(self._convs[conversation_id].turns)

    def add_turn(self, account_id, conversation_id, question, standalone, response) -> None:
        if not self.owns(account_id, conversation_id):
            raise KeyError(conversation_id)
        conv = self._convs[conversation_id]
        now = _now()
        conv.turns.append(
            Turn(question=question, standalone=standalone, response=response, created_at=now)
        )
        conv.summary = conv.summary.model_copy(update={"updated_at": now})

    def delete_conversation(self, account_id: int, conversation_id: str) -> bool:
        if not self.owns(account_id, conversation_id):
            return False
        del self._convs[conversation_id]
        return True


class PostgresStore:
    """Schema `app` in the RegLens database, through a small connection pool."""

    def __init__(self, database_url: str) -> None:
        from psycopg_pool import ConnectionPool

        self.pool = ConnectionPool(
            database_url, min_size=1, max_size=4, kwargs={"autocommit": True}, open=True
        )
        with self.pool.connection() as conn:
            conn.execute(files("reglens.auth").joinpath("schema.sql").read_text("utf-8"))

    def _one(self, sql: str, params: tuple = ()) -> tuple | None:
        with self.pool.connection() as conn:
            return conn.execute(sql, params).fetchone()

    def _all(self, sql: str, params: tuple = ()) -> list[tuple]:
        with self.pool.connection() as conn:
            return conn.execute(sql, params).fetchall()

    def _exec(self, sql: str, params: tuple = ()) -> None:
        with self.pool.connection() as conn:
            conn.execute(sql, params)

    def _count(self, sql: str, params: tuple = ()) -> int:
        with self.pool.connection() as conn:
            return conn.execute(sql, params).rowcount

    @staticmethod
    def _account(row: tuple) -> Account:
        return Account(id=row[0], email=row[1], name=row[2], disabled=row[3])

    def add_account(self, email: str, name: str, password_hash: str) -> Account:
        import psycopg

        try:
            row = self._one(
                "INSERT INTO app.accounts (email, name, password_hash) VALUES (%s, %s, %s) "
                "RETURNING id, email, name, disabled",
                (email.lower(), name, password_hash),
            )
        except psycopg.errors.UniqueViolation as e:
            raise ValueError(f"account {email.lower()} already exists") from e
        assert row
        return self._account(row)

    def set_password(self, email: str, password_hash: str) -> bool:
        return bool(
            self._count(
                "UPDATE app.accounts SET password_hash = %s WHERE email = %s",
                (password_hash, email.lower()),
            )
        )

    def set_disabled(self, email: str, disabled: bool) -> bool:
        return bool(
            self._count(
                "UPDATE app.accounts SET disabled = %s WHERE email = %s",
                (disabled, email.lower()),
            )
        )

    def list_accounts(self) -> list[Account]:
        rows = self._all("SELECT id, email, name, disabled FROM app.accounts ORDER BY email")
        return [self._account(r) for r in rows]

    def credentials(self, email: str) -> tuple[Account, str] | None:
        row = self._one(
            "SELECT id, email, name, disabled, password_hash FROM app.accounts WHERE email = %s",
            (email.lower(),),
        )
        return (self._account(row), row[4]) if row else None

    def create_session(self, account_id: int, token_hash: str, expires_at: datetime) -> None:
        self._exec(
            "INSERT INTO app.sessions (token_hash, account_id, expires_at) VALUES (%s, %s, %s)",
            (token_hash, account_id, expires_at),
        )

    def session_account(self, token_hash: str, now: datetime) -> Account | None:
        row = self._one(
            "SELECT a.id, a.email, a.name, a.disabled FROM app.sessions s "
            "JOIN app.accounts a ON a.id = s.account_id "
            "WHERE s.token_hash = %s AND s.expires_at > %s",
            (token_hash, now),
        )
        return self._account(row) if row else None

    def delete_session(self, token_hash: str) -> None:
        self._exec("DELETE FROM app.sessions WHERE token_hash = %s", (token_hash,))

    def delete_sessions_of(self, account_id: int) -> None:
        self._exec("DELETE FROM app.sessions WHERE account_id = %s", (account_id,))

    def create_conversation(self, account_id: int, title: str) -> str:
        cid = str(uuid.uuid4())
        self._exec(
            "INSERT INTO app.conversations (id, account_id, title) VALUES (%s, %s, %s)",
            (cid, account_id, title),
        )
        return cid

    def list_conversations(self, account_id: int) -> list[ConversationSummary]:
        rows = self._all(
            "SELECT id, title, created_at, updated_at FROM app.conversations "
            "WHERE account_id = %s ORDER BY updated_at DESC",
            (account_id,),
        )
        return [
            ConversationSummary(id=str(r[0]), title=r[1], created_at=r[2], updated_at=r[3])
            for r in rows
        ]

    def owns(self, account_id: int, conversation_id: str) -> bool:
        if not _valid_uuid(conversation_id):
            return False
        return (
            self._one(
                "SELECT 1 FROM app.conversations WHERE id = %s AND account_id = %s",
                (conversation_id, account_id),
            )
            is not None
        )

    def turns(self, account_id: int, conversation_id: str) -> list[Turn] | None:
        if not self.owns(account_id, conversation_id):
            return None
        rows = self._all(
            "SELECT question, standalone, response, created_at FROM app.messages "
            "WHERE conversation_id = %s ORDER BY id",
            (conversation_id,),
        )
        return [Turn(question=r[0], standalone=r[1], response=r[2], created_at=r[3]) for r in rows]

    def add_turn(self, account_id, conversation_id, question, standalone, response) -> None:
        from psycopg.types.json import Jsonb

        if not self.owns(account_id, conversation_id):
            raise KeyError(conversation_id)
        with self.pool.connection() as conn, conn.transaction():
            conn.execute(
                "INSERT INTO app.messages (conversation_id, question, standalone, response) "
                "VALUES (%s, %s, %s, %s)",
                (conversation_id, question, standalone, Jsonb(response)),
            )
            conn.execute(
                "UPDATE app.conversations SET updated_at = now() WHERE id = %s",
                (conversation_id,),
            )

    def delete_conversation(self, account_id: int, conversation_id: str) -> bool:
        if not _valid_uuid(conversation_id):
            return False
        return bool(
            self._count(
                "DELETE FROM app.conversations WHERE id = %s AND account_id = %s",
                (conversation_id, account_id),
            )
        )
