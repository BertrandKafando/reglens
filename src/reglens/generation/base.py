"""The generator interface. Every LLM call in RegLens goes through an `LLMClient`.

No code outside `generation/` imports a vendor SDK or vLLM: switching generator is a
config change (`GENERATOR=fake|api|vllm`).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal, Protocol

from pydantic import BaseModel


class BudgetExceeded(RuntimeError):
    """The paid API budget (LLM_BUDGET_USD) is spent: no new call is made."""


class LLMRefusal(RuntimeError):
    """The model declined the request (a safety refusal): answered as REFUSED."""


class Message(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class Generation(BaseModel):
    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0
    cost_usd: float = 0.0
    cached: bool = False


# Receives the answer text as it is generated (streaming); the final Generation is
# still returned and is what counts.
OnToken = Callable[[str], None]


class LLMClient(Protocol):
    name: str

    def generate(
        self,
        messages: list[Message],
        *,
        temperature: float = 0.0,
        max_tokens: int = 512,
        on_token: OnToken | None = None,
    ) -> Generation: ...
