from types import SimpleNamespace

import pytest

from reglens.generation.answer import answer_question
from reglens.generation.api import ApiClient, cost_usd, split_system
from reglens.generation.base import BudgetExceeded, LLMRefusal, Message
from reglens.schemas import AnswerStatus, RetrievedChunk, SourceKind


class FakeSdk:
    """Stands in for anthropic.Anthropic(): records requests, returns canned responses."""

    def __init__(self, text="Answer [1].", stop_reason="end_turn", tokens=(1000, 200)):
        self.requests: list[dict] = []
        self.text, self.stop_reason, self.tokens = text, stop_reason, tokens
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **request):
        self.requests.append(request)
        return SimpleNamespace(
            model=request["model"],
            stop_reason=self.stop_reason,
            content=[
                SimpleNamespace(type="thinking", thinking=""),
                SimpleNamespace(type="text", text=self.text),
            ],
            usage=SimpleNamespace(
                input_tokens=self.tokens[0],
                output_tokens=self.tokens[1],
                cache_creation_input_tokens=0,
                cache_read_input_tokens=0,
            ),
        )


MESSAGES = [Message(role="system", content="rules"), Message(role="user", content="q?")]


def _client(tmp_path, sdk, budget=1.0):
    return ApiClient(
        "claude-haiku-5-5",
        cache_dir=tmp_path,
        budget_usd=budget,
        input_per_mtok=0.10,
        output_per_mtok=0.50,
        client=sdk,
    )


def test_request_shape_has_no_sampling_parameter(tmp_path):
    sdk = FakeSdk()
    gen = _client(tmp_path, sdk).generate(MESSAGES, temperature=0.0)
    [request] = sdk.requests
    assert request["system"] == "rules"
    assert request["messages"] == [{"role": "user", "content": "q?"}]
    assert request["output_config"] == {"effort": "low"}
    assert "temperature" not in request  # rejected by Claude Haiku 5.5
    assert gen.text == "Answer [1]."  # thinking blocks are skipped
    assert gen.cost_usd == pytest.approx((1000 * 0.10 + 200 * 0.50) / 1e6)
    assert not gen.cached


def test_second_identical_call_is_served_from_cache_for_free(tmp_path):
    sdk = FakeSdk()
    client = _client(tmp_path, sdk)
    client.generate(MESSAGES)
    again = client.generate(MESSAGES)
    assert len(sdk.requests) == 1
    assert again.cached and again.cost_usd == 0.0
    assert again.text == "Answer [1]."


def test_truncated_answer_is_not_cached(tmp_path):
    sdk = FakeSdk(stop_reason="max_tokens")
    client = _client(tmp_path, sdk)
    client.generate(MESSAGES)
    client.generate(MESSAGES)
    assert len(sdk.requests) == 2


def test_budget_is_enforced_and_persisted(tmp_path):
    sdk = FakeSdk(tokens=(1_000_000, 0))  # 0.10 USD per call
    client = _client(tmp_path, sdk, budget=0.15)
    client.generate(MESSAGES)
    client.generate([*MESSAGES[:1], Message(role="user", content="other")])  # 0.20 spent
    with pytest.raises(BudgetExceeded):
        client.generate([*MESSAGES[:1], Message(role="user", content="third")])
    # A new client (next run) sees the same ledger.
    with pytest.raises(BudgetExceeded):
        _client(tmp_path, sdk, budget=0.15).generate(
            [*MESSAGES[:1], Message(role="user", content="fourth")]
        )
    assert len(sdk.requests) == 2


def test_zero_budget_allows_no_paid_call_but_serves_the_cache(tmp_path):
    _client(tmp_path, FakeSdk(), budget=1.0).generate(MESSAGES)
    sdk = FakeSdk()
    zero = _client(tmp_path, sdk, budget=0.0)
    assert zero.generate(MESSAGES).cached
    with pytest.raises(BudgetExceeded):
        zero.generate([Message(role="user", content="new question")])
    assert sdk.requests == []


def test_refusal_is_raised_and_billed(tmp_path):
    client = _client(tmp_path, FakeSdk(stop_reason="refusal"))
    with pytest.raises(LLMRefusal):
        client.generate(MESSAGES)
    assert client.ledger.spent() > 0


def test_refusal_becomes_a_refused_answer(tmp_path):
    chunk = RetrievedChunk(
        chunk_id="c1",
        doc_id="dora-en",
        doc_title="DORA",
        source=SourceKind.MANIFEST,
        regulation="DORA",
        article="Art. 30",
        language="en",
        source_url="https://example.org",
        text="DORA Art. 30\n\nContracts shall include...",
        rrf_score=0.1,
    )
    client = _client(tmp_path, FakeSdk(stop_reason="refusal"))
    answer, generation = answer_question("What must contracts include?", [chunk], client)
    assert answer.status is AnswerStatus.REFUSED
    assert generation is None


def test_cost_counts_cache_writes_and_reads():
    usage = SimpleNamespace(
        input_tokens=1000,
        output_tokens=100,
        cache_creation_input_tokens=2000,
        cache_read_input_tokens=10000,
    )
    expected = (1000 * 1.0 + 2000 * 1.25 + 10000 * 0.1 + 100 * 5.0) / 1e6
    assert cost_usd(usage, 1.0, 5.0) == pytest.approx(expected)


def test_split_system_requires_a_user_turn_first():
    with pytest.raises(ValueError):
        split_system([Message(role="system", content="x")])
    with pytest.raises(ValueError):
        split_system([Message(role="assistant", content="x")])
