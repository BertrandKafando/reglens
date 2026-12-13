from pathlib import Path

from reglens.ingest import parse
from reglens.ingest.parse import needs_ocr, parse_document


def test_scanned_pdf_needs_ocr():
    assert needs_ocr("", pages=3, min_chars_per_page=200)
    assert needs_ocr("x" * 100, pages=2, min_chars_per_page=200)


def test_text_pdf_and_html_do_not_need_ocr():
    assert not needs_ocr("x" * 1000, pages=2, min_chars_per_page=200)
    assert not needs_ocr("", pages=None, min_chars_per_page=200)  # HTML: no pages


def test_ocr_fallback_and_cache(tmp_path, monkeypatch):
    calls = []

    def fake_convert(path: Path, do_ocr: bool):
        calls.append(do_ocr)
        return ("text from OCR " * 100 if do_ocr else ""), 1

    monkeypatch.setattr(parse, "_convert", fake_convert)
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(b"%PDF-1.7 fake")
    cache = tmp_path / "cache"

    first = parse_document(pdf, cache, min_chars_per_page=200)
    assert first.used_ocr and calls == [False, True]

    second = parse_document(pdf, cache, min_chars_per_page=200)
    assert second.markdown == first.markdown and second.used_ocr
    assert calls == [False, True]  # served from cache, Docling not called again
