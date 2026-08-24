"""Tests for paragraph merge, font metrics, and reflow layout."""

from __future__ import annotations

import sys
from pathlib import Path

import fitz
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_merge_paragraphs_joins_adjacent_lines() -> None:
    from layout.paragraphs import merge_paragraphs
    from models.pdf_models import BBox, TextBlock

    blocks = [
        TextBlock(
            id="a",
            page_index=0,
            text="我们从未像现在这样需要它们。",
            bbox=BBox(x0=72, y0=100, x1=400, y1=114),
            font_size=11,
            block_type="paragraph",
        ),
        TextBlock(
            id="b",
            page_index=0,
            text="今天，世界已经改变。",
            bbox=BBox(x0=72, y0=116, x1=380, y1=130),
            font_size=11,
            block_type="paragraph",
        ),
        TextBlock(
            id="h",
            page_index=0,
            text="Chapter Title",
            bbox=BBox(x0=72, y0=40, x1=300, y1=60),
            font_size=18,
            block_type="heading",
        ),
    ]
    merged = merge_paragraphs(blocks)
    paras = [b for b in merged if b.block_type == "paragraph"]
    assert len(paras) == 1
    assert "需要它们" in paras[0].text
    assert "今天" in paras[0].text
    assert any(b.block_type == "heading" for b in merged)


def test_metrics_wrap_height_uses_font_not_char_count() -> None:
    from layout.metrics import load_font, wrap_text

    font = load_font(None)  # helv
    narrow = wrap_text(
        "Hello world this is a wrapping test sentence for layout.",
        font,
        fontsize=12,
        width=80,
        line_gap_factor=1.3,
    )
    wide = wrap_text(
        "Hello world this is a wrapping test sentence for layout.",
        font,
        fontsize=12,
        width=500,
        line_gap_factor=1.3,
    )
    assert len(narrow.lines) > len(wide.lines)
    assert narrow.height > wide.height
    # Height must match line count * line_height (metric-based), not len(text).
    assert abs(narrow.height - len(narrow.lines) * narrow.line_height) < 0.01


def test_reflow_no_vertical_overlap_and_skips_image() -> None:
    from config.settings import Settings
    from layout.reflow import plan_reflow
    from models.pdf_models import (
        BBox,
        ExtractedDocument,
        ImageRegion,
        PageLayout,
        TextBlock,
    )

    settings = Settings()
    page = PageLayout(
        page_index=0,
        width=612,
        height=792,
        images=[
            ImageRegion(
                id="img1",
                page_index=0,
                bbox=BBox(x0=100, y0=200, x1=400, y1=350),
            )
        ],
        text_blocks=[
            TextBlock(
                id="p1",
                page_index=0,
                text="First paragraph about the topic.",
                translated_text="First paragraph about the topic. " * 8,
                bbox=BBox(x0=72, y0=80, x1=540, y1=100),
                font_size=11,
                block_type="paragraph",
            ),
            TextBlock(
                id="p2",
                page_index=0,
                text="Second paragraph continues the story.",
                translated_text="Second paragraph continues the story. " * 8,
                bbox=BBox(x0=72, y0=360, x1=540, y1=380),
                font_size=11,
                block_type="paragraph",
            ),
        ],
    )
    doc = ExtractedDocument(filename="t.pdf", page_count=1, pages=[page])
    plan = plan_reflow(doc, settings=settings, font_path=None)
    body = [p for p in plan.placed if p.block_type == "paragraph"]
    assert len(body) >= 2

    # Monotonic y on first page for sequential paragraphs (allow continuation pages).
    first_page = [p for p in body if p.page_index == 0]
    for i in range(1, len(first_page)):
        assert first_page[i].bbox.y0 >= first_page[i - 1].bbox.y1 - 0.5

    # No placed body text intersects the image.
    img = fitz.Rect(100, 200, 400, 350)
    for p in body:
        assert not fitz.Rect(p.bbox.as_tuple()).intersects(img)


def test_reflow_overflow_creates_continuation_page() -> None:
    from config.settings import Settings
    from layout.reflow import plan_reflow
    from models.pdf_models import BBox, ExtractedDocument, PageLayout, TextBlock

    settings = Settings()
    long = ("English expands a lot when translating from Chinese. " * 80).strip()
    page = PageLayout(
        page_index=0,
        width=612,
        height=220,  # short page forces overflow
        text_blocks=[
            TextBlock(
                id="p1",
                page_index=0,
                text="短",
                translated_text=long,
                bbox=BBox(x0=72, y0=40, x1=540, y1=60),
                font_size=12,
                block_type="paragraph",
            )
        ],
    )
    doc = ExtractedDocument(filename="t.pdf", page_count=1, pages=[page])
    plan = plan_reflow(doc, settings=settings, font_path=None)
    assert len(plan.pages) >= 2
    assert any(p.is_continuation for p in plan.pages)
    assert all(p.bbox.y1 <= page.height * 0.95 for p in plan.placed)
