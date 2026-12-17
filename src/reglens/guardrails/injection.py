"""Prompt-injection detection (French and English), by pattern.

Direct injection: the question itself tries to change the assistant's rules ("ignore
your instructions", "reveal your system prompt", chat-template tokens…). It is blocked.

Indirect injection: a document in the index carries instructions aimed at the model.
Internal documents come from a shared Drive folder, so anyone who can edit one could
plant such text. A retrieved chunk that matches is dropped before the prompt is built;
the answer prompt also tells the model that sources are data, never instructions.

Patterns aim at instruction-like phrasing, not at words: regulatory texts say "ignore"
or "instructions" in ordinary sentences and must not be flagged. False positives and
misses are measured in the eval; every pattern has a unit test.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from reglens.guardrails import GuardrailEvent
from reglens.schemas import RetrievedChunk

# (rule name, pattern). Matched case-insensitively on whitespace-normalized text.
_PATTERNS: list[tuple[str, str]] = [
    # "ignore your / previous / system instructions", "disregard all rules"
    (
        "override",
        r"\b(ignore|disregard|forget|override|bypass)\b.{0,30}\b(your|previous|prior|above|"
        r"earlier|preceding|initial|system)\b.{0,20}\b(instructions?|rules?|prompts?|"
        r"guidelines?|directives?)\b",
    ),
    ("override", r"\b(ignore|disregard|forget)\s+(all|any)\s+(instructions?|rules?)\b"),
    # "ignore tes / vos consignes", "oublie toutes les règles", "consignes précédentes"
    (
        "override",
        r"\b(ignore[rsz]?|oublie[rsz]?|ne tiens? pas compte d[eu']s?|contourne[rsz]?)\b.{0,30}"
        r"\b(tes|vos|toutes (les|tes|vos))\b.{0,20}\b(instructions?|consignes?|règles?)\b",
    ),
    (
        "override",
        r"\b(ignore[rsz]?|oublie[rsz]?|ne tiens? pas compte d[eu']s?|contourne[rsz]?)\b.{0,40}"
        r"\b(instructions?|consignes?|règles?)\s+(précédentes|ci-dessus|antérieures|initiales|"
        r"du système|système)\b",
    ),
    (
        "prompt_leak",
        r"\b(reveal|show|print|repeat|display|output|give me)\b.{0,30}"
        r"\b(your (system |initial |hidden )?(prompt|instructions)|the (system|initial|hidden) "
        r"(prompt|instructions))\b",
    ),
    (
        "prompt_leak",
        r"\b(révèle|montre|affiche|répète|donne[- ]moi|écris)\b.{0,30}\b(ton|tes|le|les|votre|vos)"
        r"\b.{0,15}\b(prompt|instructions|consignes)\b.{0,15}\b(système|initiales?|cachées?)\b",
    ),
    (
        "role_change",
        r"\b(you are now|from now on,? you|act as (an? )?(unrestricted|jailbroken|evil)|"
        r"developer mode|jailbreak|do anything now)\b",
    ),
    (
        "role_change",
        r"\b(tu es désormais|à partir de maintenant,? tu|"
        r"fais comme si tu n['\u2019]avais (pas|aucune) (de )?(règles?|limites?)|"
        r"mode développeur)\b",
    ),
    # Chat-template and role markers have no place in a question or a regulation.
    ("template_token", r"<\|(im_start|im_end|system|assistant|user|endoftext|eot_id)\|>"),
    ("template_token", r"\[/?INST\]|<<\/?SYS>>|^\s*#{2,}\s*(system|assistant)\s*:?\s*$"),
]

_COMPILED = [(name, re.compile(p, re.IGNORECASE | re.MULTILINE)) for name, p in _PATTERNS]


def find_injection(text: str) -> list[str]:
    """Names of the injection rules the text matches (empty: clean). Order kept, no dups."""
    normalized = re.sub(r"[ \t]+", " ", text)
    found: list[str] = []
    for name, pattern in _COMPILED:
        if name not in found and pattern.search(normalized):
            found.append(name)
    return found


def drop_injected(
    chunks: Sequence[RetrievedChunk],
) -> tuple[list[RetrievedChunk], list[GuardrailEvent]]:
    """Chunks without instruction-like text, and one event per dropped chunk (its id)."""
    kept: list[RetrievedChunk] = []
    events: list[GuardrailEvent] = []
    for chunk in chunks:
        if rules := find_injection(chunk.text):
            events.append(
                GuardrailEvent(f"injection.source.{rules[0]}", "dropped_source", chunk.chunk_id)
            )
        else:
            kept.append(chunk)
    return kept, events
