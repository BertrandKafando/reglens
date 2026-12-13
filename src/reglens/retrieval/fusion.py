"""Reciprocal Rank Fusion: merge ranked lists without comparing their raw scores.

score(d) = sum over lists of 1 / (k + rank_in_list(d)), rank starting at 1.
Vector distances and ts_rank values live on different scales; RRF only uses ranks,
so it needs no score normalisation. k = 60 is the usual default (Cormack et al., 2009).
"""

from __future__ import annotations

from collections.abc import Sequence


def rrf(ranked_lists: Sequence[Sequence[str]], k: int = 60) -> list[tuple[str, float]]:
    """IDs sorted by fused score (desc), ties broken by ID for a deterministic order."""
    if k <= 0:
        raise ValueError("k must be positive")
    scores: dict[str, float] = {}
    for ranked in ranked_lists:
        seen: set[str] = set()
        for rank, item in enumerate(ranked, start=1):
            if item in seen:  # a duplicate inside one list counts once, at its best rank
                continue
            seen.add(item)
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
