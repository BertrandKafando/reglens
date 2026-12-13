"""API generator: Claude through the official Anthropic SDK (only module that imports it).

Model: `LLM_MODEL` (default claude-haiku-5-5, the lightest current Claude model, chosen
for cost). Every call goes through three guards:

- disk cache: same model + messages + settings → same answer, no new call. This is what
  makes eval runs reproducible and cheap: Claude Haiku 5.5 rejects a non-default
  `temperature`, so determinism comes from the cache, not from temperature 0;
- budget: the spend of every paid call is recorded in `.cache/llm/spend.json`, and a
  call is refused once `LLM_BUDGET_USD` is reached (default 0: no paid call at all);
- cost: computed from the token usage and the prices in config (USD per million tokens).

Credentials: `LLM_API_KEY` if set, otherwise the SDK's own resolution
(ANTHROPIC_API_KEY or an `ant auth login` profile). Never logged.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Any

from reglens.generation.base import BudgetExceeded, Generation, LLMRefusal, Message, OnToken


class SpendLedger:
    """Paid API spend, persisted across runs. One file, guarded by a lock."""

    def __init__(self, path: Path, budget_usd: float) -> None:
        self.path = path
        self.budget_usd = budget_usd
        self._lock = threading.Lock()

    def spent(self) -> float:
        if not self.path.exists():
            return 0.0
        return float(json.loads(self.path.read_text(encoding="utf-8")).get("spent_usd", 0.0))

    def check(self) -> None:
        spent = self.spent()
        if spent >= self.budget_usd:
            raise BudgetExceeded(
                f"LLM budget reached: spent {spent:.4f} USD of {self.budget_usd:.2f} "
                "(LLM_BUDGET_USD). Cached answers still work."
            )

    def add(self, cost_usd: float) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            total = self.spent() + cost_usd
            self.path.write_text(
                json.dumps({"spent_usd": round(total, 6)}, indent=1), encoding="utf-8"
            )


def cost_usd(usage: Any, input_per_mtok: float, output_per_mtok: float) -> float:
    """Cost of one call from its usage. Cache writes cost 1.25x input, cache reads 0.1x."""
    written = getattr(usage, "cache_creation_input_tokens", 0) or 0
    read = getattr(usage, "cache_read_input_tokens", 0) or 0
    return (
        usage.input_tokens * input_per_mtok
        + written * input_per_mtok * 1.25
        + read * input_per_mtok * 0.1
        + usage.output_tokens * output_per_mtok
    ) / 1_000_000


def split_system(messages: list[Message]) -> tuple[str, list[dict[str, str]]]:
    """System messages go to the top-level `system` field, the rest to `messages`."""
    system = "\n\n".join(m.content for m in messages if m.role == "system")
    turns = [{"role": m.role, "content": m.content} for m in messages if m.role != "system"]
    if not turns or turns[0]["role"] != "user":
        raise ValueError("the first non-system message must come from the user")
    return system, turns


class ApiClient:
    name = "api"

    def __init__(
        self,
        model: str,
        *,
        cache_dir: str | Path,
        budget_usd: float,
        input_per_mtok: float,
        output_per_mtok: float,
        effort: str = "low",
        api_key: str | None = None,
        client: Any = None,
    ) -> None:
        if not model:
            raise ValueError("LLM_MODEL is empty")
        self.model = model
        self.effort = effort
        self.input_per_mtok = input_per_mtok
        self.output_per_mtok = output_per_mtok
        self.cache_dir = Path(cache_dir)
        self.ledger = SpendLedger(self.cache_dir / "spend.json", budget_usd)
        if client is None:
            import anthropic

            client = anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()
        self._client = client

    def _key(self, system: str, turns: list[dict[str, str]], max_tokens: int) -> str:
        payload = json.dumps(
            [self.model, self.effort, max_tokens, system, turns], ensure_ascii=False
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def generate(
        self,
        messages: list[Message],
        *,
        temperature: float = 0.0,
        max_tokens: int = 2048,
        on_token: OnToken | None = None,
    ) -> Generation:
        # max_tokens includes the model's thinking (on by default on Claude Haiku 5.5).
        # `temperature` is part of the LLMClient contract but not sent: Claude Haiku 5.5
        # (and API version 2026-10-21 on every model) rejects sampling parameters.
        system, turns = split_system(messages)
        key = self._key(system, turns, max_tokens)
        path = self.cache_dir / f"{key}.json"
        if path.exists():
            cached = Generation.model_validate_json(path.read_text(encoding="utf-8"))
            if on_token:
                on_token(cached.text)
            return cached.model_copy(update={"cached": True, "cost_usd": 0.0, "latency_ms": 0.0})

        self.ledger.check()
        t0 = time.perf_counter()
        request: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "messages": turns,
            "output_config": {"effort": self.effort},
        }
        if system:
            request["system"] = system
        if on_token:
            with self._client.messages.stream(**request) as stream:
                for text in stream.text_stream:
                    on_token(text)
                response = stream.get_final_message()
        else:
            response = self._client.messages.create(**request)
        latency = (time.perf_counter() - t0) * 1000
        cost = cost_usd(response.usage, self.input_per_mtok, self.output_per_mtok)
        self.ledger.add(cost)  # a refusal is billed too
        if response.stop_reason == "refusal":
            raise LLMRefusal(f"the model declined the request ({self.model})")

        text = "".join(b.text for b in response.content if b.type == "text").strip()
        generation = Generation(
            text=text,
            model=response.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            latency_ms=round(latency, 1),
            cost_usd=round(cost, 6),
        )
        # Cache only complete answers: a truncated one would be replayed forever.
        if response.stop_reason == "end_turn":
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".part")
            tmp.write_text(generation.model_dump_json(), encoding="utf-8")
            tmp.replace(path)
        return generation
