"""PDF extract/rebuild smoke tests using a tiny synthetic PDF."""

from __future__ import annotations

import sys
from pathlib import Path

import fitz
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture
def sample_pdf(tmp_path: Path) -> Path:
    path = tmp_path / "sample.pdf"
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    page.insert_text((72, 72), "Chapter 1", fontsize=18)
    page.insert_text((72, 120), "Hello world. This is a test paragraph.", fontsize=11)
    page2 = doc.new_page(width=612, height=792)
    page2.insert_text((72, 72), "Chapter 2", fontsize=18)
    page2.insert_text((72, 120), "Another page of content for translation.", fontsize=11)
    doc.set_toc([[1, "Chapter 1", 1], [1, "Chapter 2", 2]])
    doc.save(path)
    doc.close()
    return path


def test_inspect_and_extract(sample_pdf: Path) -> None:
    from config.settings import get_settings
    from layout.chapters import detect_chapters
    from pdf.extractor import extract_document
    from pdf.metadata import inspect_pdf

    info = inspect_pdf(sample_pdf)
    assert info.page_count == 2
    assert len(info.bookmarks) == 2

    settings = get_settings()
    document = extract_document(sample_pdf, settings)
    assert document.page_count == 2
    assert sum(len(p.text_blocks) for p in document.pages) >= 2

    chapters = detect_chapters(document, settings)
    assert len(chapters) >= 1


def test_rebuild_with_translated_text(sample_pdf: Path, tmp_path: Path) -> None:
    from config.settings import get_settings
    from layout.chapters import detect_chapters
    from pdf.extractor import extract_document
    from pdf.rebuild import rebuild_translated_pdf

    settings = get_settings()
    document = extract_document(sample_pdf, settings)
    document.chapters = detect_chapters(document, settings)

    for page in document.pages:
        for block in page.text_blocks:
            if not block.do_not_translate:
                block.translated_text = f"[ZH] {block.text}"

    out = tmp_path / "out.pdf"
    rebuild_translated_pdf(sample_pdf, document, out, settings)
    assert out.exists()
    assert out.stat().st_size > 0

    result = fitz.open(out)
    try:
        assert result.page_count >= 2
        text = "".join(page.get_text() for page in result)
        assert "[ZH]" in text or "Hello" in text or "Chapter" in text
    finally:
        result.close()
