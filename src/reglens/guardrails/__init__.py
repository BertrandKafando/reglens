"""Guardrails: deterministic checks around the agent, written in-house and unit-tested.

- injection: a question that tries to override the assistant's instructions is blocked
  before routing; a retrieved chunk that carries instructions (indirect injection, e.g.
  a booby-trapped Drive document) is dropped before it reaches the model.
- grounding: every number in an answer (deadlines, article numbers, amounts) must appear
  in the sources the sentence cites; otherwise the answer is rejected.
- pii: e-mails, IBANs, phone, card and French social-security numbers are masked in the
  question before any model sees it, and in everything sent to the tracing backend.

Each check returns `GuardrailEvent`s (rule + action + non-sensitive detail) shown in the
API response, counted in /metrics and tagged on the trace. Events never carry the
matched personal data itself.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Action = Literal["blocked", "dropped_source", "rejected_answer", "redacted"]


@dataclass(frozen=True)
class GuardrailEvent:
    rule: str  # "injection.question", "injection.source", "grounding.number", "pii.email"…
    action: Action
    detail: str = ""  # never personal data: a rule name, a chunk id, a number


@dataclass(frozen=True)
class GuardrailSettings:
    injection: bool = True
    grounding: bool = True
    pii: bool = True
