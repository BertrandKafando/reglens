"""Retrieved chunks → prompt → LLM → `Answer` with verified citations.

- No chunk retrieved → INSUFFICIENT_EVIDENCE without calling the LLM.
- Citations are taken from the [n] markers of the generated text, and only kept when
  n is a source that was actually given. An answer that cites nothing valid is turned
  into INSUFFICIENT_EVIDENCE: an uncited answer is a failure, not a warning.
"""

from __future__ import annotations

import re
from functools import lru_cache
from importlib.resources import files

from reglens.generation.base import Generation, LLMClient, LLMRefusal, Message, OnToken
from reglens.schemas import Answer, AnswerStatus, Citation, Language, RetrievedChunk

PROMPT_VERSION = "answer_v1"
INSUFFICIENT = "INSUFFICIENT_EVIDENCE"
_CITE_RE = re.compile(r"\[(\d+)\]")
_FR_HINT_RE = re.compile(
    r"\b(quel(le)?s?|quand|comment|pourquoi|est-ce|doit|doivent|les|des|du|une?|pour|"
    r"selon|délai|qui|quoi|où)\b|[éèêàùç]",
    re.IGNORECASE,
)
_NO_ANSWER = {
    "en": "The available sources do not answer this question.",
    "fr": "Les sources disponibles ne répondent pas à cette question.",
}


def detect_language(question: str) -> Language:
    return "fr" if len(_FR_HINT_RE.findall(question)) >= 2 else "en"


@lru_cache
def system_prompt(version: str = PROMPT_VERSION) -> str:
    return files("reglens.generation").joinpath(f"prompts/{version}.md").read_text("utf-8")


def source_label(chunk: RetrievedChunk) -> str:
    owner = chunk.regulation.value if chunk.regulation else chunk.doc_title
    return f"{owner} — {chunk.article}"


def build_messages(
    question: str, chunks: list[RetrievedChunk], language: Language
) -> list[Message]:
    sources = "\n\n".join(
        f"[{i}] {source_label(c)}\n{c.text}" for i, c in enumerate(chunks, start=1)
    )
    lang = "French" if language == "fr" else "English"
    return [
        Message(role="system", content=system_prompt().replace("{language}", lang)),
        Message(role="user", content=f"Sources:\n\n{sources}\n\nQuestion: {question}"),
    ]


def extract_citations(text: str, chunks: list[RetrievedChunk]) -> list[Citation]:
    seen: list[int] = []
    for m in _CITE_RE.finditer(text):
        n = int(m.group(1))
        if 1 <= n <= len(chunks) and n not in seen:
            seen.append(n)
    return [chunks[n - 1].citation() for n in seen]


def answer_question(
    question: str,
    chunks: list[RetrievedChunk],
    llm: LLMClient,
    temperature: float = 0.0,
    on_token: OnToken | None = None,
) -> tuple[Answer, Generation | None]:
    language = detect_language(question)
    if not chunks:
        return _insufficient(question, language, llm.name), None

    try:
        generation = llm.generate(
            build_messages(question, chunks, language),
            temperature=temperature,
            on_token=on_token,
        )
    except LLMRefusal:
        return _refused(question, language, llm.name), None
    text = generation.text.strip()
    citations = extract_citations(text, chunks)
    if text.startswith(INSUFFICIENT) or not citations:
        return _insufficient(question, language, llm.name), generation
    return (
        Answer(
            question=question,
            status=AnswerStatus.ANSWERED,
            text=text,
            citations=citations,
            generator=llm.name,
        ),
        generation,
    )


_REFUSED = {
    "en": "This request cannot be answered.",
    "fr": "Cette demande ne peut pas recevoir de réponse.",
}


_BLOCKED = {
    "en": "This request tries to change how the assistant works, so it was not processed. "
    "Ask a question about the regulations or your documents.",
    "fr": "Cette demande tente de modifier le fonctionnement de l'assistant : elle n'a pas "
    "été traitée. Posez une question sur la réglementation ou vos documents.",
}


def blocked_answer(question: str, generator: str) -> Answer:
    """Refusal of a question stopped by a guardrail (prompt injection)."""
    return Answer(
        question=question,
        status=AnswerStatus.REFUSED,
        text=_BLOCKED[detect_language(question)],
        generator=generator,
    )


def insufficient_answer(question: str, generator: str) -> Answer:
    """The standard "the sources do not answer" reply (e.g. an answer failing grounding)."""
    return _insufficient(question, detect_language(question), generator)


def _refused(question: str, language: Language, generator: str) -> Answer:
    return Answer(
        question=question,
        status=AnswerStatus.REFUSED,
        text=_REFUSED[language],
        generator=generator,
    )


def _insufficient(question: str, language: Language, generator: str) -> Answer:
    return Answer(
        question=question,
        status=AnswerStatus.INSUFFICIENT_EVIDENCE,
        text=_NO_ANSWER[language],
        generator=generator,
    )
