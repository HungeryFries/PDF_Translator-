"""PDF size (font embed) and chapter-skip resume tests."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import fitz
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _count_large_font_streams(pdf_path: Path, min_bytes: int = 50_000) -> int:
    """Count unique large stream objects (typical of embedded font files)."""
    doc = fitz.open(pdf_path)
    try:
        seen: set[int] = set()
        for xref in range(1, doc.xref_length()):
            try:
                raw = doc.xref_stream(xref)
            except Exception:
                continue
            if raw and len(raw) >= min_bytes:
                seen.add(xref)
        return len(seen)
    finally:
        doc.close()


@pytest.fixture
def multipage_pdf(tmp_path: Path) -> Path:
    path = tmp_path / "multi.pdf"
    doc = fitz.open()
    for i in range(6):
        page = doc.new_page(width=612, height=792)
        page.insert_text((72, 72), f"Chapter page {i + 1}", fontsize=16)
        page.insert_text(
            (72, 120),
            f"Body paragraph number {i + 1}. " * 8,
            fontsize=11,
        )
    doc.save(path)
    doc.close()
    return path


def test_en_direction_uses_helv_no_external_font(multipage_pdf: Path, tmp_path: Path) -> None:
    from config.settings import get_settings
    from models.job import TranslationDirection
    from pdf.extractor import extract_document
    from pdf.fonts import resolve_text_font
    from pdf.rebuild import rebuild_translated_pdf

    settings = get_settings()
    font_path, fontname = resolve_text_font(
        settings, direction=TranslationDirection.ZH_TO_EN
    )
    assert font_path is None
    assert fontname == "helv"

    document = extract_document(multipage_pdf, settings)
    for page in document.pages:
        for block in page.text_blocks:
            if not block.do_not_translate:
                block.translated_text = f"EN {block.text}"

    logs: list[str] = []
    out = tmp_path / "en_out.pdf"
    rebuild_translated_pdf(
        multipage_pdf,
        document,
        out,
        settings,
        log=logs.append,
        direction=TranslationDirection.ZH_TO_EN,
    )
    assert out.exists()
    assert any("helv" in msg for msg in logs)
    # No large embedded font streams expected for Helvetica-only output.
    assert _count_large_font_streams(out, min_bytes=100_000) == 0


def test_cjk_font_streams_far_below_page_count(
    multipage_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from config.settings import get_settings
    from models.job import TranslationDirection
    from pdf.extractor import extract_document
    from pdf.rebuild import rebuild_translated_pdf

    # Prefer a real Windows CJK face if present; otherwise skip.
    candidates = [
        Path(r"C:\Windows\Fonts\simhei.ttf"),
        Path(r"C:\Windows\Fonts\msyh.ttc"),
    ]
    font = next((p for p in candidates if p.exists()), None)
    if font is None:
        pytest.skip("No CJK font available for embed-size test")

    settings = get_settings()
    monkeypatch.setattr(settings.paths, "cjk_font_path", str(font))

    document = extract_document(multipage_pdf, settings)
    for page in document.pages:
        for block in page.text_blocks:
            if not block.do_not_translate:
                block.translated_text = f"中文 {block.text}"

    out = tmp_path / "zh_out.pdf"
    rebuild_translated_pdf(
        multipage_pdf,
        document,
        out,
        settings,
        direction=TranslationDirection.EN_TO_ZH,
    )
    assert out.exists()
    page_count = fitz.open(out).page_count
    large_streams = _count_large_font_streams(out, min_bytes=50_000)
    # Deduped embed: unique large streams must be << page count (ideally 1).
    assert large_streams < page_count
    assert large_streams <= 3
    size_mb = out.stat().st_size / (1024 * 1024)
    # 6 pages should not approach GB-scale bloat.
    assert size_mb < 40


@pytest.mark.asyncio
async def test_chapter_skip_on_resume(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.jobs import JobStore
    from backend.persistence import save_chapter_progress
    from backend import pipeline as pipeline_mod
    from models.job import JobStatus, TranslationDirection
    from models.pdf_models import Chapter, ExtractedDocument, PageLayout, TextBlock
    from models.pdf_models import BBox

    store = JobStore()
    monkeypatch.setattr(pipeline_mod, "job_store", store)

    source = tmp_path / "book.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Hello chapter one", fontsize=12)
    doc.save(source)
    doc.close()

    job = await store.create(TranslationDirection.EN_TO_ZH, source.name)
    job.source_path = str(source)
    await store.update(job)

    chapter1 = Chapter(
        id="ch1",
        title="One",
        start_page=0,
        end_page=0,
        block_ids=["b1"],
        source_text="Hello chapter one",
        translated_text=None,
    )
    chapter2 = Chapter(
        id="ch2",
        title="Two",
        start_page=0,
        end_page=0,
        block_ids=["b2"],
        source_text="Hello chapter two",
        translated_text=None,
    )
    block1 = TextBlock(
        id="b1",
        page_index=0,
        text="Hello chapter one",
        bbox=BBox(x0=72, y0=60, x1=400, y1=80),
        font_size=12,
    )
    block2 = TextBlock(
        id="b2",
        page_index=0,
        text="Hello chapter two",
        bbox=BBox(x0=72, y0=100, x1=400, y1=120),
        font_size=12,
    )
    extracted = ExtractedDocument(
        filename=source.name,
        page_count=1,
        pages=[
            PageLayout(
                page_index=0,
                width=612,
                height=792,
                text_blocks=[block1, block2],
            )
        ],
        chapters=[chapter1, chapter2],
    )

    fingerprint = pipeline_mod._source_fingerprint(source, 1, 2)
    save_chapter_progress(
        job.id,
        source_path=str(source),
        fingerprint=fingerprint,
        chapters={
            "ch1": {"title": "One", "translated_text": "已翻译第一章"},
        },
    )

    translate_calls: list[str] = []

    class FakeTranslator:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def translate_chapter(self, chapter_text, direction, glossary, chapter_title):
            translate_calls.append(chapter_title)
            return f"TR:{chapter_text}"

    def fake_rebuild(*args, **kwargs):
        out = Path(args[2])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"%PDF-1.4 fake")
        return out

    monkeypatch.setattr(pipeline_mod, "extract_document", lambda *a, **k: extracted)
    monkeypatch.setattr(pipeline_mod, "detect_chapters", lambda doc, settings: doc.chapters)
    monkeypatch.setattr(pipeline_mod, "load_dictionaries", lambda *a, **k: {})
    monkeypatch.setattr(pipeline_mod, "TranslationService", FakeTranslator)
    monkeypatch.setattr(pipeline_mod, "rebuild_translated_pdf", fake_rebuild)

    await store.set_status(job.id, JobStatus.PENDING)
    await pipeline_mod.run_translation_pipeline(job.id)

    assert "One" not in translate_calls
    assert "Two" in translate_calls

    final = await store.get(job.id)
    assert final is not None
    assert final.status == JobStatus.COMPLETED
    logs = " ".join(entry.message for entry in final.logs)
    assert "Skipping Chapter 1" in logs
