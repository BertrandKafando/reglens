"""Follow-up questions: rewrite the latest message into a standalone question, using
the last turns of the conversation, before routing and retrieval.

Only the search query changes: the permission filter, the router and the citation check
apply to the rewritten question as to any other. The rewrite sees the conversation's
earlier questions and answers, which the caller already saw.
"""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel

from reglens.generation.answer import system_prompt
from reglens.generation.base import Generation, LLMClient, LLMRefusal, Message

PROMPT_VERSION = "condense_v1"
MAX_ANSWER_CHARS = 600  # earlier answers are cut: enough to resolve references


class HistoryTurn(BaseModel):
    question: str
    answer: str


def build_messages(question: str, history: Sequence[HistoryTurn]) -> list[Message]:
    turns = "\n\n".join(
        f"User: {t.question}\nRegLens: {t.answer[:MAX_ANSWER_CHARS]}" for t in history
    )
    return [
        Message(role="system", content=system_prompt(PROMPT_VERSION)),
        Message(
            role="user",
            content=f"Conversation:\n\n{turns}\n\nLatest message: {question}",
        ),
    ]


def standalone_question(
    question: str, history: Sequence[HistoryTurn], llm: LLMClient
) -> tuple[str, Generation | None]:
    """The question to search with. Unchanged without history, or if the rewrite fails."""
    if not history:
        return question, None
    try:
        generation = llm.generate(build_messages(question, history), max_tokens=512)
    except LLMRefusal:
        return question, None
    rewritten = generation.text.strip().strip('"').strip()
    # An empty or runaway rewrite is worse than the original: keep the original.
    if not rewritten or len(rewritten) > 4 * len(question) + 400:
        return question, generation
    return rewritten, generation
