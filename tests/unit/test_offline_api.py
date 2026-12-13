"""The offline demo API (Playwright e2e): real ACLs, agent and validator, no DB."""

import pytest
from fastapi.testclient import TestClient

from reglens.api.app import create_app
from reglens.api.offline import build_offline_services

ALICE, BOB, CAROL = (
    "alice.compliance@example.com",
    "bob.it@example.com",
    "carol.analyst@example.com",
)
MIXED = "Which of our critical ICT providers have no exit plan, and what does DORA require?"


@pytest.fixture(scope="module")
def client():
    return TestClient(create_app(build_offline_services()))


def ask(client, question, user):
    return client.post("/api/ask", json={"question": question, "user": user}).json()


def test_mixed_question_runs_validated_sql_on_the_seed(client):
    r = ask(client, MIXED, ALICE)
    assert r["route"] == "both"
    assert r["sql"]["status"] == "answered"
    assert r["sql"]["executed_sql"].endswith("LIMIT 100")
    names = [row[0] for row in r["sql"]["rows"]]
    assert "NimbusCloud" in " ".join(names)
    assert "CoreBank Systems" not in names  # its exit plan is tested


def test_internal_acl_mirrors_acl_yaml(client):
    q = "How often is an exit plan tested?"
    alice = {c["doc_id"] for c in ask(client, q, ALICE)["retrieved"]}
    carol = {c["doc_id"] for c in ask(client, q, CAROL)["retrieved"]}
    assert "local:exit-plan-standard" in alice  # compliance-team
    assert "local:exit-plan-standard" not in carol  # no group
    anon = ask(client, q, None)
    assert {c["doc_id"] for c in anon["retrieved"]} <= {"dora-en"}


def test_register_denied_outside_register_readers(client):
    r = ask(client, MIXED, CAROL)
    assert r["register_allowed"] is False
    assert r["sql"] is None


def test_forbidden_chunk_is_404(client):
    chunk = next(
        c for c in ask(client, "exit plan tested", ALICE)["retrieved"] if c["source"] == "local"
    )
    path = f"/api/articles/{chunk['chunk_id']}"
    assert client.get(path, params={"user": ALICE}).status_code == 200
    assert client.get(path, params={"user": CAROL}).status_code == 404


def test_greeting_is_answered_without_sources(client):
    r = ask(client, "Bonjour, que peux-tu faire ?", CAROL)
    assert r["route"] == "chat"
    assert r["answer"]["status"] == "conversation"
    assert r["retrieved"] == [] and r["sql"] is None
    assert r["answer"]["citations"] == []
