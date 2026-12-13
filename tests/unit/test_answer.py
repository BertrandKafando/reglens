"""Answer composition: citations must point at given sources, otherwise no answer."""

import pytest

from reglens.generation.answer import (
    answer_question,
    build_messages,
    detect_language,
    extract_citations,
)
from reglens.generation.base import Generation
from reglens.generation.fake import FakeClient, first_sentence
from reglens.schemas import AnswerStatus, Regulation, RetrievedChunk, SourceKind


def chunk(i: int, text: str = "Text.", regulation=Regulation.DORA) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=f"h:A:Art. {i}:0",
        doc_id="dora-en",
        doc_title="DORA",
        source=SourceKind.MANIFEST,
        regulation=regulation,
        article=f"Art. {i}",
        language="en",
        source_url="https://eur-lex.europa.eu/eli/reg/2022/2554/oj",
        text=text,
        rrf_score=0.1,
    )


class Scripted:
    name = "scripted"

    def __init__(self, text: str) -> None:
        self.text = text
        self.calls = 0

    def generate(self, messages, *, temperature=0.0, max_tokens=512, on_token=None):
        self.calls += 1
        return Generation(text=self.text, model="scripted")


def test_citations_follow_markers_and_ignore_unknown_numbers():
    chunks = [chunk(28), chunk(30)]
    cites = extract_citations("A [2]. B [1][2]. C [7].", chunks)
    assert [c.article for c in cites] == ["Art. 30", "Art. 28"]


def test_answer_with_valid_citation():
    answer, gen = answer_question("What does Art. 28 say?", [chunk(28)], Scripted("Rule [1]."))
    assert answer.status is AnswerStatus.ANSWERED
    assert answer.citations[0].regulation is Regulation.DORA
    assert gen is not None


@pytest.mark.parametrize(
    "text", ["No citation at all.", "Cites a ghost [9].", "INSUFFICIENT_EVIDENCE"]
)
def test_uncited_or_refused_answer_becomes_insufficient(text):
    answer, _ = answer_question("What does Art. 28 say?", [chunk(28)], Scripted(text))
    assert answer.status is AnswerStatus.INSUFFICIENT_EVIDENCE
    assert answer.citations == []


def test_no_chunk_means_no_llm_call():
    llm = Scripted("whatever [1]")
    answer, gen = answer_question("Quel est le délai de notification ?", [], llm)
    assert answer.status is AnswerStatus.INSUFFICIENT_EVIDENCE
    assert answer.text.startswith("Les sources")
    assert llm.calls == 0 and gen is None


def test_prompt_numbers_sources_and_sets_language():
    msgs = build_messages("Quels sont les délais ?", [chunk(19, "Body.")], "fr")
    assert "Answer in French" in msgs[0].content
    assert "[1] DORA — Art. 19\nBody." in msgs[1].content


def test_internal_document_label_uses_title():
    c = chunk(1, regulation=None).model_copy(
        update={"doc_title": "Exit Plan Standard", "source": SourceKind.GDRIVE}
    )
    assert "[1] Exit Plan Standard — Art. 1" in build_messages("q", [c], "en")[1].content


@pytest.mark.parametrize(
    ("q", "lang"),
    [
        ("Quels sont les délais de notification ?", "fr"),
        ("Comment tester un plan de sortie", "fr"),
        ("What are the notification deadlines?", "en"),
        ("DORA Article 28", "en"),
    ],
)
def test_detect_language(q, lang):
    assert detect_language(q) == lang


def test_fake_client_end_to_end():
    answer, _ = answer_question(
        "What is required?", [chunk(28, "Entities shall manage ICT risk. More text.")], FakeClient()
    )
    assert answer.status is AnswerStatus.ANSWERED
    assert answer.text == "Entities shall manage ICT risk. [1]"
    assert answer.disclaimer


def test_fake_client_skips_the_chunk_header():
    text = (
        "DORA Art. 30 — Key contractual provisions\n\nThe rights shall be set out in writing. More."
    )
    answer, _ = answer_question("What is required?", [chunk(30, text)], FakeClient())
    assert answer.text == "The rights shall be set out in writing. [1]"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1. In the case of a breach, notify. Then more.", "1. In the case of a breach, notify."),
        ("(a) see Art. 30 of DORA. Next.", "(a) see Art. 30 of DORA."),
        ("No sentence end", "No sentence end"),
    ],
)
def test_first_sentence_ignores_numbering_and_abbreviations(text, expected):
    assert first_sentence(text) == expected
