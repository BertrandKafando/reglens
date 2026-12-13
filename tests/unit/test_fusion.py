import pytest

from reglens.retrieval.fusion import rrf


def test_item_found_by_both_retrievers_wins():
    fused = rrf([["a", "b", "c"], ["c", "d"]], k=60)
    assert fused[0][0] == "c"
    assert fused[0][1] == pytest.approx(1 / 63 + 1 / 61)


def test_scores_and_deterministic_ties():
    fused = rrf([["x"], ["y"]], k=1)
    assert fused == [("x", 0.5), ("y", 0.5)]


def test_duplicates_in_one_list_count_once():
    assert rrf([["a", "a", "b"]], k=60) == [("a", 1 / 61), ("b", 1 / 63)]


def test_empty_lists():
    assert rrf([[], []]) == []


def test_k_must_be_positive():
    with pytest.raises(ValueError):
        rrf([["a"]], k=0)
