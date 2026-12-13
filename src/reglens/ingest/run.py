"""Ingestion entry point: sync a source into the index, for chunking strategies A and B.

    python -m reglens.ingest.run                      # manifest source, strategies A and B
    python -m reglens.ingest.run --strategy A
    python -m reglens.ingest.run --source gdrive      # = make sync (Google Drive folder)
    python -m reglens.ingest.run --source local       # = make ingest-internal (eval, CI)

Idempotent: a second run on unchanged sources does nothing and prints the same
fingerprint (chunk count + hash of sorted chunk IDs).
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from pathlib import Path

from reglens.config import Settings, get_settings
from reglens.ingest import index
from reglens.ingest.chunk import chunk_fixed, chunk_structure
from reglens.ingest.embed import Embedder, SentenceTransformerEmbedder
from reglens.ingest.parse import parse_document
from reglens.ingest.structure import count_articles, split_articles, split_sections
from reglens.ingest.sync import plan_sync
from reglens.schemas import Chunk, ChunkStrategy
from reglens.sources.base import DocumentSource, SourceDocument
from reglens.sources.gdrive import GoogleApiDriveClient, GoogleDriveSource
from reglens.sources.local import LocalFolderSource
from reglens.sources.manifest import ManifestSource, sha256_file

log = logging.getLogger("reglens.ingest")


class ArticleCountMismatch(RuntimeError):
    pass


def build_chunks(
    doc: SourceDocument, path: Path, strategy: ChunkStrategy, settings: Settings
) -> tuple[list[Chunk], bool]:
    parsed = parse_document(path, Path(settings.parse_cache_dir), settings.ocr_min_chars_per_page)
    if doc.regulation is None:
        # Internal document (policy, procedure): sections, not articles.
        segments = split_sections(parsed.markdown)
    else:
        segments = split_articles(parsed.markdown)
        found = count_articles(segments)
        if doc.expected_articles is not None and found != doc.expected_articles:
            raise ArticleCountMismatch(
                f"{doc.doc_id}: parsed {found} articles, expected {doc.expected_articles}"
            )
    doc_hash = sha256_file(path)
    if strategy is ChunkStrategy.STRUCTURE:
        chunks = chunk_structure(doc, doc_hash, segments, settings.chunk_max_words)
    else:
        chunks = chunk_fixed(
            doc, doc_hash, segments, settings.chunk_size_words, settings.chunk_overlap_words
        )
    return chunks, parsed.used_ocr


def ingest_source(
    conn,
    source: DocumentSource,
    strategies: list[ChunkStrategy],
    embedder: Embedder,
    settings: Settings,
) -> None:
    listing = source.list_documents()
    for strategy in strategies:
        plan = plan_sync(listing, index.indexed_documents(conn, source.kind.value, strategy))
        log.info(
            "[%s/%s] new=%d changed=%d acl_only=%d deleted=%d unchanged=%d",
            source.kind.value,
            strategy.value,
            len(plan.new),
            len(plan.changed),
            len(plan.acl_only),
            len(plan.deleted),
            len(plan.unchanged),
        )
        for doc in plan.to_index:
            t0 = time.perf_counter()
            chunks, used_ocr = build_chunks(doc, source.fetch(doc), strategy, settings)
            embeddings = embedder.embed([c.text for c in chunks])
            index.replace_document(conn, doc, strategy, chunks, embeddings, used_ocr)
            log.info(
                "  indexed %s: %d chunks%s in %.1fs",
                doc.doc_id,
                len(chunks),
                " (OCR)" if used_ocr else "",
                time.perf_counter() - t0,
            )
        for doc in plan.acl_only:
            index.update_acl(conn, doc)
            log.info("  ACL updated %s -> %s", doc.doc_id, list(doc.allowed_principals))
        for doc_id in plan.deleted:
            index.delete_document(conn, doc_id)
            log.info("  deleted %s (removed at source)", doc_id)


def backfill_articles(
    conn, source: DocumentSource, strategies: list[ChunkStrategy], settings: Settings
) -> None:
    """Fill the `articles` column of chunks indexed before it existed. Rebuilds the chunks
    (parsing is cached) and updates them only if their IDs are exactly the indexed ones;
    no re-embedding. A document whose chunks differ is left to the normal sync."""
    listing = {d.doc_id: d for d in source.list_documents()}
    for strategy in strategies:
        for doc_id in sorted(index.missing_articles(conn, source.kind.value, strategy)):
            doc = listing.get(doc_id)
            if doc is None:
                log.warning("  %s/%s: not at the source any more, skipped", doc_id, strategy.value)
                continue
            chunks, _ = build_chunks(doc, source.fetch(doc), strategy, settings)
            if {c.chunk_id for c in chunks} != index.chunk_ids(conn, doc_id, strategy):
                log.warning("  %s/%s: chunks differ, skipped", doc_id, strategy.value)
                continue
            index.set_articles(conn, chunks)
            log.info("  articles filled for %s/%s (%d chunks)", doc_id, strategy.value, len(chunks))


def make_source(name: str, settings: Settings) -> DocumentSource:
    if name == "manifest":
        return ManifestSource(settings.manifest_path, settings.corpus_dir)
    if name == "local":
        return LocalFolderSource(settings.internal_dir, settings.internal_acl_path)
    key = Path(settings.gdrive_service_account_file)
    if not key.is_file():
        raise SystemExit(f"service-account key not found: {key} (see docs/gdrive-setup.md)")
    client = GoogleApiDriveClient(key)
    return GoogleDriveSource(
        client,
        settings.gdrive_folder_id,
        settings.gdrive_cache_dir,
        settings.gdrive_default_language,
        connector_account=client.account_email,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        choices=["manifest", "gdrive", "local"],
        default="manifest",
        help="document source",
    )
    parser.add_argument(
        "--strategy", nargs="+", choices=["A", "B"], default=["A", "B"], help="chunking strategies"
    )
    parser.add_argument(
        "--backfill-articles",
        action="store_true",
        help="fill the articles column of already indexed chunks (no re-embedding)",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    settings = get_settings()
    # Before Docling / sentence-transformers are imported (both are imported lazily).
    os.environ.setdefault("HF_HOME", str(Path(settings.hf_home).resolve()))
    strategies = [ChunkStrategy(s) for s in args.strategy]
    embedder = SentenceTransformerEmbedder(
        settings.embedding_model, settings.embedding_dim, settings.embedding_batch_size
    )
    source = make_source(args.source, settings)

    t0 = time.perf_counter()
    with index.connect(settings.database_url) as conn:
        index.ensure_schema(conn, settings.embedding_dim)
        try:
            if args.backfill_articles:
                backfill_articles(conn, source, strategies, settings)
            else:
                ingest_source(conn, source, strategies, embedder, settings)
        except ArticleCountMismatch as e:
            log.error("parsing quality check failed: %s", e)
            return 1
        count, digest = index.index_fingerprint(conn)
    print(f"sync of {args.source} done in {time.perf_counter() - t0:.1f}s")
    print(f"index fingerprint: chunks={count} ids_sha256={digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
