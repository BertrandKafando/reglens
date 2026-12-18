"""The golden files: v1 stays frozen, v2 is the human-verified version the eval uses."""

import hashlib
from pathlib import Path

from reglens.eval.run_eval import load_golden

EVAL = Path(__file__).resolve().parents[2] / "eval"
V1_SHA256_PREFIX = "4e3eaef154f4"  # as recorded in benchmarks/eval_summary.csv


def test_v1_is_frozen():
    digest = hashlib.sha256((EVAL / "golden_v1.jsonl").read_bytes()).hexdigest()
    assert digest.startswith(V1_SHA256_PREFIX)


def test_v2_is_fully_human_verified():
    items = load_golden(EVAL / "golden_v2.jsonl")
    assert len(items) == 58
    assert all(item.human_verified for item in items)


def test_v2_keeps_the_v1_questions_and_expectations():
    v1 = {i.id: i for i in load_golden(EVAL / "golden_v1.jsonl")}
    v2 = {i.id: i for i in load_golden(EVAL / "golden_v2.jsonl")}
    assert v1.keys() == v2.keys()
    for item_id, new in v2.items():
        old = v1[item_id]
        assert (new.question, new.expected_articles, new.user, new.answerable) == (
            old.question,
            old.expected_articles,
            old.user,
            old.answerable,
        ), item_id
