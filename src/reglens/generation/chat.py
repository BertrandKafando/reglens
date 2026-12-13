"""Replies to greetings and questions about RegLens itself (route CHAT).

No retrieval and no SQL: the prompt holds the capability description, and the caller's
own access (register or not) is passed as a fact. The reply is an Answer with status
CONVERSATION, which by contract carries no citation: it must not state what a text says.
"""

from __future__ import annotations

from reglens.generation.answer import _refused, detect_language, system_prompt
from reglens.generation.base import Generation, LLMClient, LLMRefusal, Message, OnToken
from reglens.schemas import Answer, AnswerStatus

PROMPT_VERSION = "chat_v1"


def build_messages(message: str, register_allowed: bool) -> list[Message]:
    access = (
        "This user may query the register."
        if register_allowed
        else "This user may NOT query the register; they can still ask about the texts."
    )
    return [
        Message(role="system", content=system_prompt(PROMPT_VERSION)),
        Message(role="user", content=f"About this user: {access}\n\nMessage: {message}"),
    ]


def answer_chat(
    message: str,
    llm: LLMClient,
    *,
    register_allowed: bool,
    temperature: float = 0.0,
    on_token: OnToken | None = None,
) -> tuple[Answer, Generation | None]:
    language = detect_language(message)
    try:
        generation = llm.generate(
            build_messages(message, register_allowed),
            temperature=temperature,
            max_tokens=1024,
            on_token=on_token,
        )
    except LLMRefusal:
        return _refused(message, language, llm.name), None
    return (
        Answer(
            question=message,
            status=AnswerStatus.CONVERSATION,
            text=generation.text.strip(),
            generator=llm.name,
        ),
        generation,
    )
