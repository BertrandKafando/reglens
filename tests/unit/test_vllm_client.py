"""VLLMClient against a fake OpenAI-compatible server (httpx.MockTransport): offline."""

import json

import httpx
import pytest

from reglens.generation.base import Message
from reglens.generation.vllm import VLLMClient, VLLMUnavailable

MESSAGES = [Message(role="system", content="Be brief."), Message(role="user", content="Hi")]


def server(calls, *, finish="stop", status=200):
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append((request, body))
        if status != 200:
            return httpx.Response(status, json={"error": "boom"})
        if body.get("stream"):
            chunks = [
                {"model": "qwen", "choices": [{"delta": {"content": "Hel"}}]},
                {"model": "qwen", "choices": [{"delta": {"content": "lo [1]"}}]},
                {"model": "qwen", "choices": [{"delta": {}, "finish_reason": finish}]},
                {
                    "model": "qwen",
                    "choices": [],
                    "usage": {"prompt_tokens": 7, "completion_tokens": 3},
                },
            ]
            sse = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
            return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})
        return httpx.Response(
            200,
            json={
                "model": "qwen",
                "choices": [{"message": {"content": " Hello [1] "}, "finish_reason": finish}],
                "usage": {"prompt_tokens": 7, "completion_tokens": 3},
            },
        )

    return handler


def client(tmp_path, calls, **kw):
    transport = httpx.MockTransport(
        server(calls, **{k: kw.pop(k) for k in ("finish", "status") if k in kw})
    )
    return VLLMClient(
        "qwen",
        base_url="http://gpu:8000/v1/",
        cache_dir=tmp_path,
        http=httpx.Client(transport=transport),
        **kw,
    )


def test_sends_an_openai_chat_request_and_reads_usage(tmp_path):
    calls = []
    gen = client(tmp_path, calls).generate(MESSAGES, temperature=0.0, max_tokens=64)
    request, body = calls[0]
    assert str(request.url) == "http://gpu:8000/v1/chat/completions"
    assert body["messages"][0] == {"role": "system", "content": "Be brief."}
    assert body["temperature"] == 0.0 and body["max_tokens"] == 64
    assert (gen.text, gen.model, gen.input_tokens, gen.output_tokens) == ("Hello [1]", "qwen", 7, 3)


def test_streams_tokens_and_returns_the_same_generation(tmp_path):
    calls, tokens = [], []
    gen = client(tmp_path, calls).generate(MESSAGES, on_token=tokens.append)
    assert calls[0][1]["stream"] is True
    assert tokens == ["Hel", "lo [1]"]
    assert gen.text == "Hello [1]" and gen.output_tokens == 3


def test_complete_answers_are_cached_truncated_ones_are_not(tmp_path):
    calls = []
    c = client(tmp_path, calls)
    c.generate(MESSAGES)
    again = c.generate(MESSAGES)
    assert len(calls) == 1 and again.cached and again.cost_usd == 0.0

    calls2 = []
    t = client(tmp_path / "t", calls2, finish="length")
    t.generate(MESSAGES)
    t.generate(MESSAGES)
    assert len(calls2) == 2


def test_cost_is_the_share_of_gpu_time(tmp_path):
    gen = client(tmp_path, [], gpu_usd_per_hour=3600.0).generate(MESSAGES)
    assert gen.cost_usd == pytest.approx(gen.latency_ms / 1000, rel=0.01, abs=1e-6)
    assert client(tmp_path / "free", []).generate(MESSAGES).cost_usd == 0.0


def test_server_error_is_reported_clearly(tmp_path):
    with pytest.raises(VLLMUnavailable, match="gpu:8000"):
        client(tmp_path, [], status=500).generate(MESSAGES)


def test_needs_a_model_name(tmp_path):
    with pytest.raises(ValueError, match="VLLM_MODEL"):
        VLLMClient("", base_url="http://x", cache_dir=tmp_path)
