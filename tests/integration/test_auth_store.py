"""PostgresStore against the Compose Postgres (schema `app`, idempotent). Each test uses
fresh e-mails and deletes its accounts (sessions and conversations cascade)."""

import os
import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from reglens.auth.passwords import hash_password
from reglens.auth.store import PostgresStore

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://reglens:reglens@localhost:5432/reglens")


@pytest.fixture(scope="module")
def store():
    try:
        psycopg.connect(DATABASE_URL, connect_timeout=3).close()
    except psycopg.OperationalError:
        pytest.skip("Postgres not running (docker compose up -d)")
    s = PostgresStore(DATABASE_URL)
    PostgresStore(DATABASE_URL)  # schema creation is idempotent
    return s


@pytest.fixture
def emails(store):
    made = [f"t-{uuid.uuid4().hex[:8]}@bank.example" for _ in range(2)]
    yield made
    with store.pool.connection() as conn:
        conn.execute("DELETE FROM app.accounts WHERE email = ANY(%s)", (made,))


def test_accounts_sessions_and_private_conversations(store, emails):
    alice = store.add_account(emails[0].upper(), "Alice", hash_password("x" * 12))
    bob = store.add_account(emails[1], "Bob", hash_password("y" * 12))
    assert alice.email == emails[0]  # stored lower-case
    with pytest.raises(ValueError):
        store.add_account(emails[0], "Again", "h")

    now = datetime.now(UTC)
    store.create_session(alice.id, "h-" + emails[0], now + timedelta(hours=1))
    assert store.session_account("h-" + emails[0], now).id == alice.id
    assert store.session_account("h-" + emails[0], now + timedelta(hours=2)) is None

    cid = store.create_conversation(alice.id, "Exit plans")
    store.add_turn(alice.id, cid, "q1", "q1", {"answer": {"text": "a1"}})
    store.add_turn(alice.id, cid, "and?", "q2", {"answer": {"text": "a2"}})
    assert [t.standalone for t in store.turns(alice.id, cid)] == ["q1", "q2"]
    assert store.turns(alice.id, cid)[1].response == {"answer": {"text": "a2"}}
    assert [c.id for c in store.list_conversations(alice.id)] == [cid]

    assert store.turns(bob.id, cid) is None
    assert store.turns(alice.id, "not-a-uuid") is None
    with pytest.raises(KeyError):
        store.add_turn(bob.id, cid, "q", "q", {})
    assert not store.delete_conversation(bob.id, cid)
    assert store.delete_conversation(alice.id, cid)
    assert store.list_conversations(alice.id) == []

    store.set_disabled(emails[1], True)
    assert store.credentials(emails[1])[0].disabled
    store.delete_sessions_of(alice.id)
    assert store.session_account("h-" + emails[0], now) is None


def test_api_login_ask_follow_up_on_postgres(store, emails):
    from fastapi.testclient import TestClient

    from reglens.api.app import create_app
    from reglens.api.services import Services
    from reglens.config import Settings
    from reglens.generation.fake import FakeClient
    from reglens.retrieval.access import Directory
    from tests.unit.test_api import MemorySearch

    directory = Directory.model_validate({"users": {emails[0]: {"name": "Tmp"}}})
    store.add_account(emails[0], "Tmp", hash_password("long enough pw"))
    services = Services(
        Settings(_env_file=None), directory, MemorySearch(), FakeClient(), store=store
    )
    client = TestClient(create_app(services))
    r = client.post("/auth/login", json={"email": emails[0], "password": "long enough pw"})
    assert r.status_code == 200

    first = client.post("/ask", json={"question": "What does DORA require?"}).json()
    cid = first["conversation_id"]
    follow = client.post("/ask", json={"question": "And for GDPR?", "conversation_id": cid}).json()
    assert follow["standalone_question"] == "What does GDPR require?"
    detail = client.get(f"/conversations/{cid}").json()
    assert [t["question"] for t in detail["turns"]] == ["What does DORA require?", "And for GDPR?"]

    assert client.post("/auth/logout").status_code == 204
    assert client.get("/conversations").status_code == 401
