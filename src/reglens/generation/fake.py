"""Deterministic, offline generator for tests, CI and the web chat's e2e test.

It recognizes RegLens's prompts by their first line and plays each role with fixed
rules, without network or cost:
- router (router_v2): keywords → RAG / SQL / BOTH, CHAT for a bare greeting or a
  question about RegLens;
- chat (chat_v1): a fixed capability summary, in French or English;
- follow-up rewrite (condense_v1): "and for X?" / "et pour X ?" becomes the previous
  question with its subject replaced by X; anything else is returned unchanged;
- text-to-SQL (sql_v1): a few canned, safe queries on the register, else CANNOT_ANSWER;
- answer (answer_v1): the first sentence of the first source, cited; a register source
  is summarized from its table; INSUFFICIENT_EVIDENCE when there is no source.
"""

from __future__ import annotations

import re

from reglens.generation.base import Generation, Message, OnToken

_SOURCE_RE = re.compile(r"^\[(\d+)\][^\n]*\n(.+?)(?=\n\[\d+\]|\Z)", re.MULTILINE | re.DOTALL)
_SENTENCE_END = re.compile(r"(\S+)[.!?]\s")
# Words a period follows without ending a sentence: paragraph numbers ("1."),
# point letters ("(a)."), and legal abbreviations ("Art. 30").
_NOT_AN_END = re.compile(r"^\(?(\d+|[a-z]|[ivx]+|art|arts|no|n°|p|pp|cf|e\.g|i\.e)\)?$", re.I)


def first_sentence(text: str) -> str:
    for m in _SENTENCE_END.finditer(text):
        if not _NOT_AN_END.match(m.group(1)):
            return text[: m.end() - 1]
    return text


_SQL_HINT = re.compile(
    r"\b(our|we|nos|notre|nôtres?|register|registre|how many|combien)\b", re.IGNORECASE
)
_RAG_HINT = re.compile(
    r"\b(dora|gdpr|rgpd|ai act|bceao|article|regulation|règlement|require[sd]?|exige|"
    r"must|doi(?:t|vent)|law|loi|policy|politique|procedure|procédure)\b",
    re.IGNORECASE,
)
# Canned queries: keyword → safe SELECT on the register (as an LLM would write them).
_CANNED_SQL = [
    (
        re.compile(r"exit plan|plan de sortie", re.IGNORECASE),
        "SELECT name, exit_plan_status, exit_transition_months FROM ict_providers "
        "WHERE criticality = 'critical' AND exit_plan_status <> 'tested' ORDER BY name",
    ),
    (
        re.compile(r"incident", re.IGNORECASE),
        "SELECT severity, count(*) AS incidents FROM incidents GROUP BY severity "
        "ORDER BY incidents DESC",
    ),
    (
        re.compile(r"cost|coût|spend", re.IGNORECASE),
        "SELECT p.name, sum(c.annual_cost_eur) AS annual_cost_eur FROM contracts c "
        "JOIN ict_providers p ON p.provider_id = c.provider_id GROUP BY p.name "
        "ORDER BY annual_cost_eur DESC",
    ),
]


def fake_route(question: str) -> str:
    sql, rag = bool(_SQL_HINT.search(question)), bool(_RAG_HINT.search(question))
    if not sql and not rag and _CHAT_HINT.search(question):
        return "CHAT"
    return "BOTH" if sql and rag else "SQL" if sql else "RAG"


_CHAT_HINT = re.compile(
    r"\b(hello|hi|hey|thanks?|thank you|bonjour|bonsoir|salut|coucou|merci|help|aide|"
    r"who are you|what can you do|qui es[- ]tu|que (?:peux|sais)[- ]tu faire)\b",
    re.IGNORECASE,
)
_FR_CHAT = re.compile(r"\b(bonjour|bonsoir|salut|coucou|merci|aide|tu|vous)\b", re.IGNORECASE)


def fake_chat(user_message: str) -> str:
    message = user_message.split("Message:", 1)[-1]
    register = "NOT" not in user_message.split("Message:", 1)[0]
    if _FR_CHAT.search(message):
        reg = "" if register else " (vous n'avez pas accès au registre)"
        return (
            "Bonjour ! Je suis RegLens, un copilote de démonstration sur la réglementation "
            "financière. Je réponds sur DORA, le RGPD, l'AI Act et l'instruction BCEAO "
            "003-03-2025 en citant l'article exact, je cherche dans les politiques "
            f"internes que vous pouvez ouvrir, et j'interroge le registre des prestataires "
            f"TIC en SQL{reg}. Démo, pas un conseil juridique."
        )
    reg = "" if register else " (you do not have access to the register)"
    return (
        "Hello! I am RegLens, a demo copilot on financial regulation. I answer on DORA, "
        "the GDPR, the AI Act and BCEAO Instruction 003-03-2025 with the exact article, "
        "search the internal policies you can open, and query the ICT-provider register "
        f"with SQL{reg}. A demo, not legal advice."
    )


_FOLLOW_UP = re.compile(r"^\s*(?:and|et)\s+(?:for|pour|about|concernant)\s+(.+?)\s*\??\s*$", re.I)
_SUBJECT = re.compile(r"\b(DORA|GDPR|RGPD|AI Act|BCEAO)\b", re.I)


def fake_condense(user_message: str) -> str:
    conversation, _, latest = user_message.rpartition("Latest message:")
    latest = latest.strip()
    m = _FOLLOW_UP.match(latest)
    questions = [line[6:] for line in conversation.splitlines() if line.startswith("User: ")]
    if not m or not questions:
        return latest
    previous = questions[-1]
    if _SUBJECT.search(previous):
        return _SUBJECT.sub(m.group(1), previous, count=1)
    return f"{previous} ({m.group(1)})"


def fake_sql(question: str) -> str:
    for pattern, query in _CANNED_SQL:
        if pattern.search(question):
            return f"```sql\n{query}\n```"
    return "CANNOT_ANSWER"


def fake_answer(user_message: str) -> str:
    prompt = user_message.split("\n\nQuestion:", 1)[0]
    m = _SOURCE_RE.search(prompt)
    if not m:
        return "INSUFFICIENT_EVIDENCE"
    header, _, body = m.group(2).strip().partition("\n\n")
    if header.startswith("Answer of the bank's register"):
        rows = [r for r in body.splitlines()[2:] if r.startswith("|")]
        first = [r.strip("|").split("|")[0].strip() for r in rows]
        listed = ", ".join(first) if first else "no row"
        return f"The register returns {len(rows)} row(s): {listed}. [{m.group(1)}]"
    # A structure-aware chunk starts with a header line ("DORA Art. 30 — ..."):
    # answer from the body after it.
    text = " ".join((body or header).split())
    return f"{first_sentence(text)[:400]} [{m.group(1)}]"


class FakeClient:
    name = "fake"

    def generate(
        self,
        messages: list[Message],
        *,
        temperature: float = 0.0,
        max_tokens: int = 512,
        on_token: OnToken | None = None,
    ) -> Generation:
        system = messages[0].content if messages[0].role == "system" else ""
        question = messages[-1].content.rsplit("Question:", 1)[-1].strip()
        if system.startswith("You route questions"):
            text = fake_route(question)
        elif system.startswith("You translate questions"):
            text = fake_sql(question)
        elif system.startswith("You handle small talk"):
            text = fake_chat(messages[-1].content)
        elif system.startswith("You rewrite follow-up questions"):
            text = fake_condense(messages[-1].content)
        else:
            text = fake_answer(messages[-1].content)
        if on_token:
            for i, word in enumerate(text.split(" ")):
                on_token(word if i == 0 else " " + word)
        return Generation(
            text=text,
            model="fake",
            input_tokens=sum(len(x.content.split()) for x in messages),
            output_tokens=len(text.split()),
        )
