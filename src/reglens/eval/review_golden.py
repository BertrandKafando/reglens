"""Review sheet for the human check of a golden set (Markdown, not committed).

    python -m reglens.eval.review_golden                 # → .cache/golden_review.md

For each item: question, caller, reference answer, and the indexed text of every expected
article, so a reviewer can check the item against the source without searching for it.
Once an item is checked, set "human_verified": true in the golden file (before freezing).
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from reglens.config import get_settings
from reglens.eval.metrics import article_key
from reglens.eval.run_eval import load_golden


def article_texts(conn, strategy: str = "A") -> dict[str, list[tuple[str, str]]]:
    """Article key → [(language, text)] of the structure-aware chunks, in order."""
    rows = conn.execute(
        "SELECT regulation, doc_id, article, language, text FROM chunks "
        "WHERE strategy = %s ORDER BY doc_id, chunk_id",
        (strategy,),
    )
    texts: dict[str, list[tuple[str, str]]] = {}
    for reg, doc_id, art, lang, text in rows:
        texts.setdefault(article_key(reg, doc_id, art), []).append((lang, text))
    return texts


def render(items, texts, max_chars: int) -> str:
    out = [
        "# Golden set review sheet",
        "",
        "Check each item against the source text below, then set `human_verified: true`.",
        "",
    ]
    for item in items:
        status = "verified" if item.human_verified else "**to verify**"
        out += [
            f"## {item.id} ({status})",
            "",
            f"- Question ({item.language}): {item.question}",
            f"- Caller: {item.user or 'anonymous'}",
            f"- Answerable: {item.answerable}",
        ]
        if not item.answerable:
            out += ["- Expected: refusal (not in the corpus, or not readable by this caller)", ""]
            continue
        out += [f"- Reference answer: {item.reference_answer}", ""]
        for key in item.expected_articles:
            out.append(f"### Source: {key}")
            for lang, text in texts.get(key, []):
                flat = re.sub(r"\s+", " ", text)
                cut = flat[:max_chars] + (" […]" if len(flat) > max_chars else "")
                out += ["", f"> ({lang}) {cut}"]
            if key not in texts:
                out += ["", "> NOT IN THE INDEX"]
            out.append("")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--golden", default="eval/golden_v1.jsonl")
    parser.add_argument("--out", default=".cache/golden_review.md")
    parser.add_argument("--max-chars", type=int, default=2500)
    args = parser.parse_args(argv)

    from reglens.ingest import index

    items = load_golden(Path(args.golden))
    with index.connect(get_settings().database_url) as conn:
        texts = article_texts(conn)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(items, texts, args.max_chars), encoding="utf-8")
    print(f"{out}: {len(items)} items, {sum(not i.human_verified for i in items)} to verify")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
