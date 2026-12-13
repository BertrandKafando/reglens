"""Embeddings behind a small interface: bge-m3 in production, a hash embedder in tests."""

from __future__ import annotations

import hashlib
import math
from typing import Protocol


class Embedder(Protocol):
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class SentenceTransformerEmbedder:
    """Dense bge-m3 embeddings (multilingual FR/EN), L2-normalised, on CPU."""

    def __init__(self, model_name: str, dim: int, batch_size: int = 16) -> None:
        self.model_name = model_name
        self.dim = dim
        self.batch_size = batch_size
        self._model = None

    def _load(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name, device="cpu")
        return self._model

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors = self._load().encode(
            texts,
            batch_size=self.batch_size,
            normalize_embeddings=True,
            show_progress_bar=len(texts) > 64,
        )
        if vectors.shape[1] != self.dim:
            raise ValueError(
                f"{self.model_name} returned dim {vectors.shape[1]}, expected {self.dim}"
            )
        return vectors.tolist()


class HashEmbedder:
    """Deterministic, offline, meaningless vectors: for tests only."""

    def __init__(self, dim: int = 8) -> None:
        self.dim = dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            digest = hashlib.sha256(t.encode("utf-8")).digest()
            v = [digest[i % len(digest)] - 127.5 for i in range(self.dim)]
            norm = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / norm for x in v])
        return out
