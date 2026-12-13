"""Docling parsing (HTML / PDF / DOCX → Markdown), with OCR fallback and a disk cache.

The cache key is the file's SHA-256: an unchanged document is never parsed twice.
OCR runs only when a PDF looks scanned (too few characters per page without OCR).
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ParsedDocument:
    markdown: str
    used_ocr: bool
    pages: int | None


def needs_ocr(text: str, pages: int | None, min_chars_per_page: int) -> bool:
    """A PDF whose text layer is (almost) empty is treated as scanned."""
    if not pages:
        return False
    return len(text.strip()) / pages < min_chars_per_page


def _convert(path: Path, do_ocr: bool) -> tuple[str, int | None]:
    # Imported lazily: Docling pulls torch and is slow to import.
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import EasyOcrOptions, PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    pdf_options = PdfPipelineOptions(do_ocr=do_ocr, do_table_structure=True)
    if do_ocr:
        pdf_options.ocr_options = EasyOcrOptions(lang=["fr", "en"], force_full_page_ocr=True)
    converter = DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pdf_options)}
    )
    result = converter.convert(path)
    doc = result.document
    pages = doc.num_pages() if path.suffix.lower() == ".pdf" else None
    return doc.export_to_markdown(), pages


def parse_document(path: Path, cache_dir: Path, min_chars_per_page: int) -> ParsedDocument:
    if path.suffix.lower() == ".md":
        # Already Markdown (synthetic internal documents): nothing to convert.
        return ParsedDocument(path.read_text(encoding="utf-8"), False, None)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached = cache_dir / f"{digest}.md"
    meta = cache_dir / f"{digest}.ocr"
    if cached.exists():
        return ParsedDocument(cached.read_text(encoding="utf-8"), meta.exists(), None)

    text, pages = _convert(path, do_ocr=False)
    used_ocr = False
    if path.suffix.lower() == ".pdf" and needs_ocr(text, pages, min_chars_per_page):
        log.info("%s looks scanned (%s pages, %d chars): running OCR", path, pages, len(text))
        text, pages = _convert(path, do_ocr=True)
        used_ocr = True
        meta.touch()

    cached.write_text(text, encoding="utf-8")
    return ParsedDocument(text, used_ocr, pages)
