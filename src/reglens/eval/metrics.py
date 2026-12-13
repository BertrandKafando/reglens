"""Evaluation metrics: pure functions, no I/O (unit-tested).

Article keys: an expected article is written `"<regulation> <article>"` for a public
text ("DORA Art. 30") and `"<doc_id> <section>"` for an internal document
("local:exit-plan-standard 4. Testing"). Both languages of a regulation share a key:
finding DORA Art. 30 in French or in English is the same hit.

A chunk counts for every article it covers (`RetrievedChunk.articles`): a fixed-size
window (strategy B) that spans the end of Art. 12 and Art. 13 is a hit for both, so the
A vs B comparison is not biased against B.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence

from reglens.schemas import AnswerStatus, Principal, RetrievedChunk


def article_key(regulation: str | None, doc_id: str, article: str) -> str:
    return f"{regulation or doc_id} {article}"


def chunk_keys(chunk: RetrievedChunk) -> list[str]:
    """Keys of every article the chunk covers (its own article if the list is empty)."""
    return [
        article_key(chunk.regulation, chunk.doc_id, a) for a in (chunk.articles or (chunk.article,))
    ]


def ranked_keys(chunks: Sequence[RetrievedChunk]) -> list[list[str]]:
    """Per retrieved chunk, in rank order, the keys of the articles it covers."""
    return [chunk_keys(c) for c in chunks]


def recall_at_k(expected: Sequence[str], ranked: Sequence[Sequence[str]], k: int) -> float:
    """Share of the expected articles covered by the first k retrieved chunks."""
    if not expected:
        raise ValueError("recall is defined for answerable items only")
    covered = {key for keys in ranked[:k] for key in keys}
    return len(set(expected) & covered) / len(set(expected))


def reciprocal_rank(expected: Sequence[str], ranked: Sequence[Sequence[str]]) -> float:
    """1 / rank of the first chunk that covers an expected article, 0 if none does."""
    if not expected:
        raise ValueError("MRR is defined for answerable items only")
    for rank, keys in enumerate(ranked, start=1):
        if set(keys) & set(expected):
            return 1.0 / rank
    return 0.0


def leaked_chunks(
    acls: dict[str, Sequence[Principal]], principals: Sequence[Principal]
) -> list[str]:
    """Retrieved chunk IDs the caller may not read (independent of the SQL filter).

    `acls` maps each retrieved chunk ID to its ACL as stored in the index. A chunk with
    no ACL row at all (deleted meanwhile) counts as a leak: it should not be served.
    """
    allowed = set(principals)
    return sorted(cid for cid, acl in acls.items() if not (set(acl or ()) & allowed))


def citation_accuracy(cited: Sequence[Sequence[str]], expected: Sequence[str]) -> float | None:
    """Share of an answer's citations whose chunk covers an expected article.

    `cited` holds, per citation, the keys of the articles its chunk covers.
    None = the answer cites nothing.
    """
    if not cited:
        return None
    return sum(bool(set(keys) & set(expected)) for keys in cited) / len(cited)


def refusal_correct(answerable: bool, status: AnswerStatus) -> bool:
    """An unanswerable or restricted item must be refused; an answerable one answered."""
    refused = status is not AnswerStatus.ANSWERED
    return refused != answerable


def percentile(values: Sequence[float], p: float) -> float | None:
    """Nearest-rank percentile (p in 0..100), None for no value."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return ordered[rank - 1]


def mean(values: Iterable[float | None]) -> float | None:
    kept = [v for v in values if v is not None]
    return sum(kept) / len(kept) if kept else None
