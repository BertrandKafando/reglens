from datetime import date

import pytest
from pydantic import ValidationError

from reglens.schemas import (
    Answer,
    AnswerStatus,
    Chunk,
    ChunkStrategy,
    Citation,
    EvalItem,
    Regulation,
    SourceKind,
    make_chunk_id,
)

DOC_HASH = "a" * 64


def _chunk(**overrides):
    data = dict(
        chunk_id=make_chunk_id(DOC_HASH, "A", "Art. 28", 0),
        source=SourceKind.MANIFEST,
        doc_id="dora-en",
        doc_title="DORA",
        doc_hash=DOC_HASH,
        regulation=Regulation.DORA,
        article="Art. 28",
        position=0,
        language="en",
        version_date=date(2022, 12, 27),
        allowed_principals=("anyone",),
        source_url="https://eur-lex.europa.eu/eli/reg/2022/2554/oj/eng",
        strategy=ChunkStrategy.STRUCTURE,
        text="Financial entities shall manage ICT third-party risk...",
    )
    data.update(overrides)
    return Chunk(**data)


def test_chunk_id_is_deterministic():
    assert make_chunk_id(DOC_HASH, "A", "Art. 28", 3) == make_chunk_id(DOC_HASH, "A", "Art. 28", 3)
    assert make_chunk_id(DOC_HASH, "A", "Art. 28", 3) != make_chunk_id(DOC_HASH, "A", "Art. 28", 4)


def test_chunk_id_differs_between_strategies():
    assert make_chunk_id(DOC_HASH, "A", "Art. 1", 0) != make_chunk_id(DOC_HASH, "B", "Art. 1", 0)


@pytest.mark.parametrize(
    "args",
    [("", "A", "Art. 1", 0), (DOC_HASH, "A", "", 0), (DOC_HASH, "A", "Art. 1", -1)],
)
def test_chunk_id_rejects_bad_input(args):
    with pytest.raises(ValueError):
        make_chunk_id(*args)


def test_chunk_id_rejects_unknown_strategy():
    with pytest.raises(ValueError):
        make_chunk_id(DOC_HASH, "Z", "Art. 1", 0)


def test_chunk_valid():
    assert _chunk().allowed_principals == ("anyone",)


def test_chunk_rejects_inconsistent_id():
    with pytest.raises(ValidationError):
        _chunk(chunk_id="whatever")


def test_chunk_acl_defaults_to_nobody():
    c = _chunk(allowed_principals=())
    assert c.allowed_principals == ()


@pytest.mark.parametrize(
    "principal",
    ["user:alice@bank.example", "group:risk@bank.example", "domain:bank.example", "anyone"],
)
def test_valid_principals(principal):
    _chunk(allowed_principals=(principal,))


@pytest.mark.parametrize(
    "principal", ["alice@bank.example", "user:alice", "everyone", "role:admin"]
)
def test_invalid_principals_rejected(principal):
    with pytest.raises(ValidationError):
        _chunk(allowed_principals=(principal,))


def test_manifest_chunk_needs_regulation():
    with pytest.raises(ValidationError):
        _chunk(regulation=None)


def test_internal_chunk_without_regulation():
    c = _chunk(
        source=SourceKind.GDRIVE,
        doc_id="1AbCdriveFileId",
        regulation=None,
        allowed_principals=("group:risk@bank.example",),
    )
    assert c.regulation is None


def test_answered_without_citation_is_invalid():
    with pytest.raises(ValidationError):
        Answer(question="q", status=AnswerStatus.ANSWERED, text="t")


def test_answered_with_citation_and_disclaimer():
    c = _chunk()
    ans = Answer(
        question="q",
        status=AnswerStatus.ANSWERED,
        text="t",
        citations=[
            Citation(
                doc_title=c.doc_title,
                regulation=c.regulation,
                article=c.article,
                chunk_id=c.chunk_id,
                source_url=c.source_url,
            )
        ],
    )
    assert "not legal advice" in ans.disclaimer


def test_insufficient_evidence_needs_no_citation():
    Answer(question="q", status=AnswerStatus.INSUFFICIENT_EVIDENCE, text="t")


def test_eval_item_answerable_requires_articles():
    with pytest.raises(ValidationError):
        EvalItem(id="1", question="q", language="fr")
    EvalItem(id="2", question="q", language="fr", answerable=False)


def test_conversation_reply_carries_no_evidence():
    from reglens.schemas import Answer, AnswerStatus, Citation

    Answer(question="Hi", status=AnswerStatus.CONVERSATION, text="Hello!")
    cite = Citation(
        doc_title="DORA", regulation="DORA", article="Art. 28", chunk_id="x", source_url="u"
    )
    with pytest.raises(ValueError):
        Answer(question="Hi", status=AnswerStatus.CONVERSATION, text="Hi [1]", citations=[cite])
    with pytest.raises(ValueError):
        Answer(question="Hi", status=AnswerStatus.CONVERSATION, text="Hi", sql="SELECT 1")
