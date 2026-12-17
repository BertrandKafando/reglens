"""Grounding check: the numbers of an answer must come from the sources it cites.

In regulation, the costly hallucinations are numbers: a deadline (72 hours), an article
or paragraph (Art. 28(8)), an amount, a percentage, a date. The check is deterministic
and language-independent (a French answer citing an English source keeps its digits):

- the answer is split into segments, each ending with its citation markers [n];
- every number of two digits or more in a segment must appear among the numbers of
  the sources that segment cites, of the question, or of the regulation identifiers;
- a segment without a marker is checked against all the sources given.

Single digits are not checked ("3 conditions" when a source lists (a), (b), (c) is a
fair reading). List markers ("1. ") and citation markers are ignored. One unsupported
number rejects the answer: it becomes INSUFFICIENT_EVIDENCE, like an uncited answer.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from reglens.schemas import RetrievedChunk

_CITE = re.compile(r"\[(\d+)\]")
_NUMBER = re.compile(r"\d+")
_LIST_MARKER = re.compile(r"^\s*\d+[.)]\s", re.MULTILINE)
# A segment ends after its citation markers, or at a sentence end / line break.
_SEGMENT = re.compile(r".+?(?:(?:\s*\[\d+\])+[.;:!?]?|[.!?](?=\s)|\n|$)", re.DOTALL)
# Official identifiers of the corpus: a model may name them without a source quoting them.
REGULATION_IDS = "2022/2554 2016/679 2024/1689 003-03-2025"


def _numbers(text: str) -> set[str]:
    return {n.lstrip("0") or "0" for n in _NUMBER.findall(text)}


def unsupported_numbers(
    answer: str, sources: Sequence[RetrievedChunk], question: str = ""
) -> list[str]:
    """Numbers of the answer that none of the cited sources contains (empty: grounded)."""
    allowed_everywhere = _numbers(question) | _numbers(REGULATION_IDS)
    per_source = [_numbers(f"{s.article}\n{s.text}") for s in sources]
    all_sources = set().union(*per_source) if per_source else set()
    missing: list[str] = []
    for segment in _SEGMENT.findall(_LIST_MARKER.sub("", answer)):
        cited = [int(n) for n in _CITE.findall(segment) if 1 <= int(n) <= len(sources)]
        support = set().union(*(per_source[n - 1] for n in cited)) if cited else all_sources
        for number in _numbers(_CITE.sub("", segment)):
            known = number in support or number in allowed_everywhere
            if len(number) >= 2 and not known and number not in missing:
                missing.append(number)
    return missing
