"""Re-ranking behind a small interface: a cross-encoder in production, a fake in tests."""

from __future__ import annotations

from typing import Protocol


class Reranker(Protocol):
    def score(self, query: str, texts: list[str]) -> list[float]: ...


class CrossEncoderReranker:
    """Multilingual cross-encoder (settings.reranker_model) on CPU. Loaded lazily, on first use.

    Returns raw logits: the default sigmoid saturates at 1.0 for relevant passages,
    which erases their order (measured on the first real query, 2026-12-10).
    """

    def __init__(self, model_name: str, max_length: int = 512) -> None:
        self.model_name = model_name
        self.max_length = max_length
        self._model = None

    def score(self, query: str, texts: list[str]) -> list[float]:
        if not texts:
            return []
        if self._model is None:
            from sentence_transformers import CrossEncoder

            self._model = CrossEncoder(self.model_name, device="cpu", max_length=self.max_length)
        import torch

        scores = self._model.predict(
            [(query, t) for t in texts], activation_fn=torch.nn.Identity(), batch_size=8
        )
        return [float(s) for s in scores]


class KeepOrderReranker:
    """No re-ranking: keeps the fused order (decreasing scores). For tests and ablations."""

    def score(self, query: str, texts: list[str]) -> list[float]:
        return [float(-i) for i in range(len(texts))]
