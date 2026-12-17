"""Self-hosted generator: an open model served by vLLM (OpenAI-compatible HTTP API).

The data-sovereignty option: prompts and documents never leave the bank's own GPU.
Plain HTTP with httpx (`POST {VLLM_BASE_URL}/chat/completions`): no vendor SDK, and
vLLM itself is only installed on the GPU host (extra `[gpu]`).

Like ApiClient:
- disk cache keyed by model + settings + messages: eval runs are reproducible and only
  complete answers (finish_reason "stop") are cached;
- cost: a self-hosted model has no price per token. Each call is charged its share of
  the GPU time, latency x VLLM_GPU_USD_PER_HOUR / 3600 (0 when the price is not set),
  so the cost per 1,000 questions is comparable with the API's. The price used is
  stated with every benchmark.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

import httpx

from reglens.generation.base import Generation, Message, OnToken


class VLLMUnavailable(RuntimeError):
    """The vLLM server cannot be reached or answered with an error."""


class VLLMClient:
    name = "vllm"

    def __init__(
        self,
        model: str,
        *,
        base_url: str,
        cache_dir: str | Path,
        gpu_usd_per_hour: float = 0.0,
        api_key: str | None = None,
        timeout_s: float = 300.0,
        http: httpx.Client | None = None,
    ) -> None:
        if not model:
            raise ValueError("VLLM_MODEL is empty: set the model the vLLM server serves")
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.cache_dir = Path(cache_dir)
        self.gpu_usd_per_hour = gpu_usd_per_hour
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._http = http or httpx.Client(headers=headers, timeout=timeout_s)

    def _key(self, messages: list[dict[str, str]], temperature: float, max_tokens: int) -> str:
        payload = json.dumps(
            ["vllm", self.model, temperature, max_tokens, messages], ensure_ascii=False
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def generate(
        self,
        messages: list[Message],
        *,
        temperature: float = 0.0,
        max_tokens: int = 1024,
        on_token: OnToken | None = None,
    ) -> Generation:
        turns = [{"role": m.role, "content": m.content} for m in messages]
        path = self.cache_dir / f"{self._key(turns, temperature, max_tokens)}.json"
        if path.exists():
            cached = Generation.model_validate_json(path.read_text(encoding="utf-8"))
            if on_token:
                on_token(cached.text)
            return cached.model_copy(update={"cached": True, "cost_usd": 0.0, "latency_ms": 0.0})

        body: dict[str, Any] = {
            "model": self.model,
            "messages": turns,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        t0 = time.perf_counter()
        try:
            if on_token:
                text, finish, usage, model = self._stream(body, on_token)
            else:
                text, finish, usage, model = self._complete(body)
        except httpx.HTTPError as e:
            raise VLLMUnavailable(f"vLLM server at {self.base_url}: {e}") from e
        latency = round((time.perf_counter() - t0) * 1000, 1)

        generation = Generation(
            text=text.strip(),
            model=model or self.model,
            input_tokens=int(usage.get("prompt_tokens", 0)),
            output_tokens=int(usage.get("completion_tokens", 0)),
            latency_ms=latency,
            cost_usd=round(latency / 1000 * self.gpu_usd_per_hour / 3600, 6),
        )
        if finish == "stop":  # a truncated answer would be replayed forever
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".part")
            tmp.write_text(generation.model_dump_json(), encoding="utf-8")
            tmp.replace(path)
        return generation

    def _complete(self, body: dict[str, Any]) -> tuple[str, str | None, dict, str | None]:
        response = self._http.post(f"{self.base_url}/chat/completions", json=body)
        response.raise_for_status()
        data = response.json()
        choice = data["choices"][0]
        return (
            choice["message"].get("content") or "",
            choice.get("finish_reason"),
            data.get("usage") or {},
            data.get("model"),
        )

    def _stream(
        self, body: dict[str, Any], on_token: OnToken
    ) -> tuple[str, str | None, dict, str | None]:
        body = {**body, "stream": True, "stream_options": {"include_usage": True}}
        parts: list[str] = []
        finish: str | None = None
        usage: dict = {}
        model: str | None = None
        with self._http.stream("POST", f"{self.base_url}/chat/completions", json=body) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                chunk = json.loads(data)
                model = chunk.get("model", model)
                usage = chunk.get("usage") or usage
                for choice in chunk.get("choices") or []:
                    delta = (choice.get("delta") or {}).get("content")
                    if delta:
                        parts.append(delta)
                        on_token(delta)
                    finish = choice.get("finish_reason") or finish
        return "".join(parts), finish, usage, model
