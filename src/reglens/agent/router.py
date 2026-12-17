"""Route a question to RAG (texts), SQL (register), both, or CHAT (greeting, thanks,
questions about RegLens itself), with one short LLM call."""

from __future__ import annotations

import re
from enum import StrEnum

from reglens.generation.answer import system_prompt
from reglens.generation.base import Generation, LLMClient, LLMRefusal, Message

PROMPT_VERSION = "router_v2"
_WORD = re.compile(r"\b(RAG|SQL|BOTH|CHAT)\b", re.IGNORECASE)


class Route(StrEnum):
    RAG = "rag"
    SQL = "sql"
    BOTH = "both"
    CHAT = "chat"  # no tool: reply from the capability description only
    # Set by a guardrail before routing (prompt injection), never by the router's model.
    BLOCKED = "blocked"


def parse_route(text: str) -> Route:
    """First RAG / SQL / BOTH / CHAT word of the reply. Anything else → RAG: the texts are the
    default tool, and RAG alone never touches the register."""
    m = _WORD.search(text)
    return Route(m.group(1).lower()) if m else Route.RAG


def route_question(question: str, llm: LLMClient) -> tuple[Route, Generation | None]:
    messages = [
        Message(role="system", content=system_prompt(PROMPT_VERSION)),
        Message(role="user", content=f"Question: {question}"),
    ]
    try:
        generation = llm.generate(messages, max_tokens=1024)
    except LLMRefusal:
        return Route.RAG, None
    return parse_route(generation.text), generation
