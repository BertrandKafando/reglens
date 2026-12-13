"""API with FakeClient and an in-memory search: offline, < 1 s."""

import json

import pytest
from fastapi.testclient import TestClient

from reglens.api.app import create_app
from reglens.api.services import Services
from reglens.config import Settings
from reglens.generation.fake import FakeClient
from reglens.retrieval.access import ACCESS_FILTER, Directory
from reglens.retrieval.retriever import RetrievalResult
from reglens.schemas import DISCLAIMER, Regulation, RetrievedChunk, SourceKind

assert "&&" in ACCESS_FILTER  # the real filter is tested against Postgres (integration)

PUBLIC = RetrievedChunk(
    chunk_id="p:A:Art. 28:0",
    doc_id="dora-en",
    doc_title="DORA",
    source=SourceKind.MANIFEST,
    regulation=Regulation.DORA,
    article="Art. 28",
    language="en",
    source_url="https://eur-lex.europa.eu/eli/reg/2022/2554/oj",
    text="Financial entities shall manage ICT third-party risk. More.",
    rrf_score=0.03,
)
RESTRICTED = RetrievedChunk(
    chunk_id="r:A:Testing:0",
    doc_id="gdrive:exit",
    doc_title="Exit Plan Standard",
    source=SourceKind.GDRIVE,
    article="4. Testing",
    language="en",
    source_url="https://docs.google.com/document/d/exit",
    text="Every exit plan is tested every 12 months.",
    rrf_score=0.03,
)
ACL = {PUBLIC.chunk_id: {"anyone"}, RESTRICTED.chunk_id: {"group:compliance@bank.example"}}


class MemorySearch:
    """Applies the same rule as the SQL filter: ACL ∩ principals ≠ ∅."""

    def __init__(self):
        self.calls = []

    def _visible(self, principals):
        return [c for c in (RESTRICTED, PUBLIC) if ACL[c.chunk_id] & set(principals)]

    def retrieve(self, question, principals, strategy, top_k):
        self.calls.append((question, tuple(principals), strategy))
        return RetrievalResult(chunks=self._visible(principals), timings_ms={"embed": 1.0})

    def get_chunk(self, chunk_id, principals):
        return next((c for c in self._visible(principals) if c.chunk_id == chunk_id), None)


@pytest.fixture
def search():
    return MemorySearch()


@pytest.fixture
def client(search):
    directory = Directory.model_validate(
        {
            "users": {
                "alice@bank.example": {"name": "Alice", "groups": ["compliance@bank.example"]},
                "bob@bank.example": {"name": "Bob"},
            }
        }
    )
    services = Services(Settings(_env_file=None), directory, search, FakeClient())
    return TestClient(create_app(services))


def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "generator": "fake"}


def test_users_lists_anonymous_first(client):
    users = client.get("/users").json()
    assert users[0]["email"] is None
    assert [u["email"] for u in users[1:]] == ["alice@bank.example", "bob@bank.example"]


def test_same_question_different_users_different_sources(client):
    q = {"question": "How often are exit plans tested?"}
    alice = client.post("/ask", json={**q, "user": "alice@bank.example"}).json()
    bob = client.post("/ask", json={**q, "user": "bob@bank.example"}).json()

    assert alice["answer"]["citations"][0]["doc_title"] == "Exit Plan Standard"
    assert alice["answer"]["status"] == "answered"
    assert all(c["doc_id"] != "gdrive:exit" for c in bob["retrieved"])
    assert all(c["doc_title"] != "Exit Plan Standard" for c in bob["answer"]["citations"])
    assert "group:compliance@bank.example" in alice["principals"]
    assert bob["answer"]["disclaimer"] == DISCLAIMER


def test_anonymous_gets_public_principal_only(client, search):
    r = client.post("/ask", json={"question": "ICT risk?"}).json()
    assert r["principals"] == ["anyone"]
    assert search.calls[-1][1] == ("anyone",)
    assert r["generation"]["model"] == "fake"


def test_unknown_user_is_rejected(client, search):
    r = client.post("/ask", json={"question": "q", "user": "mallory@bank.example"})
    assert r.status_code == 400
    assert search.calls == []  # retrieval never ran


def test_article_hidden_from_users_without_access(client):
    url = f"/articles/{RESTRICTED.chunk_id}"
    assert client.get(url, params={"user": "alice@bank.example"}).status_code == 200
    assert client.get(url, params={"user": "bob@bank.example"}).status_code == 404
    assert client.get(url).status_code == 404
    assert client.get("/articles/does-not-exist").status_code == 404


def test_question_validation(client):
    assert client.post("/ask", json={"question": ""}).status_code == 422
    assert client.post("/ask", json={"question": "q", "top_k": 99}).status_code == 422


def test_spent_budget_answers_503(search):
    from reglens.generation.base import BudgetExceeded

    class BrokeLLM:
        name = "api"

        def generate(self, messages, *, temperature=0.0, max_tokens=512, on_token=None):
            raise BudgetExceeded("LLM budget reached")

    services = Services(Settings(_env_file=None), Directory(), search, BrokeLLM())
    response = TestClient(create_app(services)).post("/ask", json={"question": "What is DORA?"})
    assert response.status_code == 503
    assert "budget" in response.json()["detail"]


def test_mixed_question_shows_route_sql_and_register_citation(search):
    from reglens.sql.executor import QueryResult

    directory = Directory.model_validate(
        {
            "users": {"alice@bank.example": {"name": "Alice"}, "bob@bank.example": {"name": "Bob"}},
            "register_readers": ["user:alice@bank.example"],
        }
    )

    def run_sql(validated):
        return QueryResult(sql=validated.sql, columns=["name"], rows=[["NimbusCloud"]])

    services = Services(Settings(_env_file=None), directory, search, FakeClient(), run_sql)
    client = TestClient(create_app(services))
    q = "Which of our critical providers have no tested exit plan, and what does DORA require?"

    alice = client.post("/ask", json={"question": q, "user": "alice@bank.example"}).json()
    assert alice["route"] == "both"
    assert alice["register_allowed"] is True
    assert alice["sql"]["status"] == "answered"
    assert alice["sql"]["executed_sql"].endswith("LIMIT 100")
    assert alice["sql"]["rows"] == [["NimbusCloud"]]
    assert alice["answer"]["sql"] == alice["sql"]["executed_sql"]
    assert set(alice["generations"]) == {"router", "sql", "answer"}

    # Bob is not a register reader: same question, no SQL, no register data.
    bob = client.post("/ask", json={"question": q, "user": "bob@bank.example"}).json()
    assert bob["register_allowed"] is False
    assert bob["sql"] is None
    assert bob["answer"]["sql"] is None


def _events(text):
    out = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        out.append((lines["event"], json.loads(lines["data"])))
    return out


def test_stream_sends_steps_then_the_final_answer(client):
    q = {"question": "How often are exit plans tested?", "user": "alice@bank.example"}
    with client.stream("POST", "/ask/stream", json=q) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        events = _events(response.read().decode("utf-8"))
    names = [e for e, _ in events]
    assert names[0] == "route" and names[1] == "retrieved"
    assert "token" in names and names[-1] == "answer"
    final = events[-1][1]
    streamed = "".join(d for e, d in events if e == "token")
    assert streamed == final["answer"]["text"]
    assert final["retrieved"][0]["doc_title"] == "Exit Plan Standard"


def test_stream_rejects_unknown_user_before_streaming(client):
    response = client.post("/ask/stream", json={"question": "x", "user": "mallory@evil"})
    assert response.status_code == 400


def test_routes_also_answer_under_api_prefix(client):
    assert client.get("/api/health").json() == client.get("/health").json()
    assert client.get("/api/users").status_code == 200


def test_serves_built_web_chat_when_present(search, tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><title>RegLens</title>")
    services = Services(Settings(_env_file=None), Directory(), search, FakeClient())
    client = TestClient(create_app(services, web_dist=tmp_path))
    assert "RegLens" in client.get("/").text
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/health").json()["status"] == "ok"  # API routes win over static


def test_no_web_dist_no_static_route(search, tmp_path):
    services = Services(Settings(_env_file=None), Directory(), search, FakeClient())
    client = TestClient(create_app(services, web_dist=tmp_path / "missing"))
    assert client.get("/").status_code == 404


def test_metrics_count_requests_answers_and_llm_usage(client):
    client.post("/api/ask", json={"question": "How often are exit plans tested?"})
    client.get("/articles/nope")
    text = client.get("/metrics").text
    assert 'reglens_http_requests_total{method="POST",path="/ask",status="200"} 1' in text
    assert 'path="/articles/{chunk_id:path}",status="404"' in text
    assert 'reglens_answers_total{route="rag",status="answered"} 1' in text
    assert 'reglens_llm_calls_total{model="fake",step="answer"}' in text
    assert 'reglens_http_request_duration_seconds_count{method="POST",path="/ask"} 1' in text
    assert "How often" not in text  # never a question (or a user) in a label
