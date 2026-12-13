import pytest

from reglens.eval.metrics import (
    article_key,
    citation_accuracy,
    leaked_chunks,
    mean,
    percentile,
    recall_at_k,
    reciprocal_rank,
    refusal_correct,
)
from reglens.schemas import AnswerStatus


def test_article_key_uses_regulation_or_doc_id():
    assert article_key("DORA", "dora-fr", "Art. 30") == "DORA Art. 30"
    assert article_key(None, "local:exit", "4. Testing") == "local:exit 4. Testing"


def test_recall_counts_articles_covered_by_the_first_k_chunks():
    ranked = [["DORA Art. 30"], ["DORA Art. 30"], ["DORA Art. 28", "DORA Art. 29"]]
    assert recall_at_k(["DORA Art. 28", "DORA Art. 29"], ranked, k=3) == 1.0
    assert recall_at_k(["DORA Art. 28", "DORA Art. 29"], ranked, k=2) == 0.0
    assert recall_at_k(["DORA Art. 30", "DORA Art. 28"], ranked, k=2) == 0.5
    assert recall_at_k(["AI_ACT Art. 5"], ranked, k=5) == 0.0


def test_a_window_spanning_two_articles_is_a_hit_for_both():
    ranked = [["BCEAO Art. 12", "BCEAO Art. 13"]]
    assert reciprocal_rank(["BCEAO Art. 13"], ranked) == 1.0
    assert recall_at_k(["BCEAO Art. 12", "BCEAO Art. 13"], ranked, k=1) == 1.0


def test_reciprocal_rank_is_the_rank_of_the_first_matching_chunk():
    ranked = [["DORA Art. 30"], ["DORA Art. 30"], ["DORA Art. 28"]]
    assert reciprocal_rank(["DORA Art. 28"], ranked) == pytest.approx(1 / 3)
    assert reciprocal_rank(["DORA Art. 30", "DORA Art. 28"], ranked) == 1.0
    assert reciprocal_rank(["GDPR Art. 6"], ranked) == 0.0


def test_retrieval_metrics_need_expected_articles():
    with pytest.raises(ValueError):
        recall_at_k([], [["DORA Art. 30"]], k=5)
    with pytest.raises(ValueError):
        reciprocal_rank([], [["DORA Art. 30"]])


def test_leak_detection_is_deny_by_default():
    acls = {
        "public": ["anyone"],
        "alice-only": ["user:alice@example.com"],
        "empty": [],
        "deleted": None,
    }
    principals = ["anyone", "user:bob@example.com"]
    assert leaked_chunks(acls, principals) == ["alice-only", "deleted", "empty"]
    assert leaked_chunks({"public": ["anyone"]}, principals) == []


def test_citation_accuracy():
    cited = [["DORA Art. 30"], ["DORA Art. 28"], ["DORA Art. 29", "DORA Art. 30"]]
    assert citation_accuracy(cited, ["DORA Art. 30"]) == pytest.approx(2 / 3)
    assert citation_accuracy([], ["DORA Art. 30"]) is None


def test_refusal_correct():
    assert refusal_correct(False, AnswerStatus.INSUFFICIENT_EVIDENCE)
    assert refusal_correct(False, AnswerStatus.REFUSED)
    assert not refusal_correct(False, AnswerStatus.ANSWERED)
    assert refusal_correct(True, AnswerStatus.ANSWERED)
    assert not refusal_correct(True, AnswerStatus.INSUFFICIENT_EVIDENCE)


def test_percentile_and_mean():
    assert percentile([], 50) is None
    assert percentile([3.0, 1.0, 2.0], 50) == 2.0
    assert percentile([1.0, 2.0, 3.0, 4.0], 95) == 4.0
    assert mean([1.0, None, 3.0]) == 2.0
    assert mean([None]) is None
