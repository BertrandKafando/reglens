"""Run the golden set through retrieval + generation and write the results as CSV.

    python -m reglens.eval.run_eval                         # strategies A and B, re-ranker on
    python -m reglens.eval.run_eval --strategy A --no-rerank
    python -m reglens.eval.run_eval --ids dora-01 perm-01-bob   # a subset

Callers are the placeholder users of config/groups.yaml, matched against the ACLs of
corpus/internal/acl.yaml (`make ingest-internal`): reproducible, no real address.

Outputs (benchmarks/, committed: every number in the README comes from here):
- eval_summary.csv: one row per (run, strategy), appended;
- eval/<run_id>-items.csv: one row per item, to inspect failures.

The permission leak check does not trust the SQL filter: it re-reads the ACL of every
retrieved chunk from the index and compares it with the caller's principals.

Answer correctness and faithfulness need an LLM judge: they come with the API client
(Day 5). With GENERATOR=fake, the answer columns measure the pipeline, not a model.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import logging
import os
import platform
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from reglens.config import Settings, get_settings
from reglens.eval.metrics import (
    article_key,
    chunk_keys,
    citation_accuracy,
    leaked_chunks,
    mean,
    percentile,
    ranked_keys,
    recall_at_k,
    reciprocal_rank,
    refusal_correct,
)
from reglens.retrieval.access import caller_principals, load_directory
from reglens.schemas import ChunkStrategy, EvalItem

log = logging.getLogger("reglens.eval")

K = 5


def load_golden(path: Path) -> list[EvalItem]:
    items = [
        EvalItem.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    ids = [i.id for i in items]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{path}: duplicate item ids")
    return items


def indexed_keys(conn, strategy: ChunkStrategy) -> set[str]:
    rows = conn.execute(
        "SELECT DISTINCT regulation, doc_id, unnest(CASE WHEN cardinality(articles) = 0 "
        "THEN ARRAY[article] ELSE articles END) FROM chunks WHERE strategy = %s",
        (strategy.value,),
    )
    return {article_key(reg, doc_id, art) for reg, doc_id, art in rows}


def stored_acls(conn, chunk_ids: list[str]) -> dict[str, list[str] | None]:
    rows = conn.execute(
        "SELECT chunk_id, allowed_principals FROM chunks WHERE chunk_id = ANY(%s)",
        (chunk_ids,),
    )
    acls: dict[str, list[str] | None] = dict.fromkeys(chunk_ids)
    acls.update({cid: list(acl) for cid, acl in rows})
    return acls


def run_item(item, strategy, retriever, llm, directory, conn) -> dict:
    from reglens.generation.answer import answer_question

    principals = caller_principals(item.user, directory)
    t0 = time.perf_counter()
    result = retriever.retrieve(item.question, principals, strategy, K)
    t1 = time.perf_counter()
    answer, generation = answer_question(item.question, result.chunks, llm)
    t2 = time.perf_counter()

    keys = ranked_keys(result.chunks)
    by_id = {c.chunk_id: chunk_keys(c) for c in result.chunks}
    cited = [by_id[c.chunk_id] for c in answer.citations if c.chunk_id in by_id]
    leaks = leaked_chunks(stored_acls(conn, list(by_id)), principals)
    row = {
        "id": item.id,
        "strategy": strategy.value,
        "user": item.user or "anonymous",
        "language": item.language,
        "answerable": item.answerable,
        "expected": " | ".join(item.expected_articles),
        "retrieved": " | ".join("+".join(k) for k in keys),
        "recall_at_5": recall_at_k(item.expected_articles, keys, K) if item.answerable else None,
        "rr": reciprocal_rank(item.expected_articles, keys) if item.answerable else None,
        "leaked_chunks": " ".join(leaks),
        "status": answer.status.value,
        "refusal_correct": refusal_correct(item.answerable, answer.status),
        "cited": " | ".join("+".join(k) for k in cited),
        "citation_accuracy": (
            citation_accuracy(cited, item.expected_articles) if item.answerable else None
        ),
        "retrieval_ms": round((t1 - t0) * 1000, 1),
        "generation_ms": round((t2 - t1) * 1000, 1),
        "total_ms": round((t2 - t0) * 1000, 1),
        "input_tokens": generation.input_tokens if generation else 0,
        "output_tokens": generation.output_tokens if generation else 0,
        "cost_usd": (generation.cost_usd or 0.0) if generation else 0.0,
        "answer": answer.text[:300],
    }
    for stage, ms in result.timings_ms.items():
        row[f"{stage}_ms"] = ms
    return row


def summarize(rows: list[dict]) -> dict:
    answerable = [r for r in rows if r["answerable"]]
    unanswerable = [r for r in rows if not r["answerable"]]
    cost = sum(r["cost_usd"] for r in rows)

    def r4(x):
        return None if x is None else round(x, 4)

    return {
        "n_items": len(rows),
        "n_answerable": len(answerable),
        "recall_at_5": r4(mean(r["recall_at_5"] for r in answerable)),
        "mrr": r4(mean(r["rr"] for r in answerable)),
        "citation_accuracy": r4(mean(r["citation_accuracy"] for r in answerable)),
        "answer_rate": r4(mean(float(r["status"] == "answered") for r in answerable)),
        "refusal_accuracy": r4(mean(float(r["refusal_correct"]) for r in unanswerable)),
        "permission_leak_rate": r4(mean(float(bool(r["leaked_chunks"])) for r in rows)),
        "retrieval_p50_ms": percentile([r["retrieval_ms"] for r in rows], 50),
        "retrieval_p95_ms": percentile([r["retrieval_ms"] for r in rows], 95),
        "rerank_p50_ms": percentile([r.get("rerank_ms", 0.0) for r in rows], 50),
        "total_p50_ms": percentile([r["total_ms"] for r in rows], 50),
        "total_p95_ms": percentile([r["total_ms"] for r in rows], 95),
        "cost_per_1000_usd": round(cost / len(rows) * 1000, 4) if rows else None,
    }


def write_csv(path: Path, rows: list[dict], append: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(dict.fromkeys(k for r in rows for k in r))
    exists = append and path.exists()
    if exists:
        with path.open(encoding="utf-8", newline="") as f:
            header = next(csv.reader(f), [])
        if header != fields:
            raise SystemExit(f"{path}: columns changed; write to a new file instead")
    with path.open("a" if append else "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        if not exists:
            writer.writeheader()
        writer.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--golden", default="eval/golden_v2.jsonl")
    parser.add_argument("--directory", default="config/groups.yaml", help="demo users")
    parser.add_argument("--strategy", nargs="+", choices=["A", "B"], default=["A", "B"])
    parser.add_argument("--no-rerank", action="store_true", help="keep the RRF order")
    parser.add_argument("--ids", nargs="+", help="only these item ids")
    parser.add_argument("--out", default="benchmarks")
    parser.add_argument("--note", default="", help="free text stored with the summary")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    for noisy in ("httpx", "sentence_transformers", "huggingface_hub"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    settings: Settings = get_settings()
    os.environ.setdefault("HF_HOME", str(Path(settings.hf_home).resolve()))

    from pgvector.psycopg import register_vector

    from reglens.api.services import build_llm
    from reglens.ingest import index
    from reglens.ingest.embed import SentenceTransformerEmbedder
    from reglens.retrieval.rerank import CrossEncoderReranker, KeepOrderReranker
    from reglens.retrieval.retriever import Retriever

    golden_path = Path(args.golden)
    items = load_golden(golden_path)
    if args.ids:
        unknown = set(args.ids) - {i.id for i in items}
        if unknown:
            raise SystemExit(f"unknown item ids: {sorted(unknown)}")
        items = [i for i in items if i.id in set(args.ids)]
    directory = load_directory(args.directory)
    embedder = SentenceTransformerEmbedder(
        settings.embedding_model, settings.embedding_dim, settings.embedding_batch_size
    )
    reranker = (
        KeepOrderReranker() if args.no_rerank else CrossEncoderReranker(settings.reranker_model)
    )
    llm = build_llm(settings)
    # Load the models before timing anything: latencies are those of a warm server.
    embedder.embed(["warm-up"])
    reranker.score("warm-up", ["warm-up"])

    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    meta = {
        "run_id": run_id,
        "date": datetime.now(UTC).date().isoformat(),
        "golden": golden_path.name,
        "golden_sha256": hashlib.sha256(golden_path.read_bytes()).hexdigest()[:12],
        "human_verified": f"{sum(i.human_verified for i in items)}/{len(items)}",
        "embedding_model": settings.embedding_model,
        "reranker": "none" if args.no_rerank else settings.reranker_model,
        "rerank_candidates": 0 if args.no_rerank else settings.rerank_candidates,
        "generator": llm.name,
        "hardware": f"{platform.processor() or platform.machine()} ({os.cpu_count()} threads)",
        "note": args.note,
    }

    out = Path(args.out)
    items_csv = out / "eval" / f"{run_id}-items.csv"
    summary_csv = out / "eval_summary.csv"
    strategies = [ChunkStrategy(s) for s in args.strategy]
    summaries: list[dict] = []
    with index.connect(settings.database_url) as conn:
        register_vector(conn)
        # Check every strategy before spending an hour on the first one.
        for strategy in strategies:
            missing = {a for i in items for a in i.expected_articles} - indexed_keys(conn, strategy)
            if missing:
                raise SystemExit(
                    f"[{strategy.value}] expected articles not in the index: {sorted(missing)}"
                    " (run make ingest / make ingest-internal / --backfill-articles)"
                )
        retriever = Retriever(conn, embedder, reranker, settings)
        for strategy in strategies:
            rows = []
            for n, item in enumerate(items, start=1):
                row = run_item(item, strategy, retriever, llm, directory, conn)
                rows.append(row)
                log.info(
                    "[%s %d/%d] %-16s recall=%s rr=%s %s leak=%s %.1fs",
                    strategy.value,
                    n,
                    len(items),
                    item.id,
                    row["recall_at_5"],
                    row["rr"],
                    row["status"],
                    bool(row["leaked_chunks"]),
                    row["total_ms"] / 1000,
                )
            summary = {**meta, "strategy": strategy.value, **summarize(rows)}
            summaries.append(summary)
            # Written per strategy: a crash in B keeps the results of A.
            write_csv(items_csv, [{"run_id": run_id, **r} for r in rows], append=True)
            write_csv(summary_csv, [summary], append=True)
            log.info("[%s] %s", strategy.value, {k: summary[k] for k in list(summary)[-14:]})

    print(f"run {run_id}: {summary_csv}, {items_csv}")
    leaks = [s for s in summaries if s["permission_leak_rate"]]
    if leaks:
        print("PERMISSION LEAK: see leaked_chunks in the items CSV", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
