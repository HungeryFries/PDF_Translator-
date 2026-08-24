"""Extract text blocks, images, and equation candidates from PDFs."""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import fitz

from config.settings import Settings, get_settings
from layout.paragraphs import merge_paragraphs
from models.pdf_models import BBox, ExtractedDocument, ImageRegion, PageLayout, TextBlock
from ocr.fallback import ocr_page_if_needed
from pdf.equations import looks_like_equation
from utils.logging_setup import get_logger

logger = get_logger(__name__)


def extract_document(path: Path | str, settings: Settings | None = None) -> ExtractedDocument:
    """Extract layout-aware text and image regions from a PDF."""
    settings = settings or get_settings()
    path = Path(path)
    doc = fitz.open(path)
    try:
        meta = doc.metadata or {}
        bookmarks = []
        try:
            from pdf.metadata import _parse_toc

            bookmarks = _parse_toc(doc.get_toc(simple=True))
        except Exception:
            bookmarks = []

        pages: list[PageLayout] = []
        for page_index in range(doc.page_count):
            page = doc[page_index]
            layout = _extract_page(page, page_index, settings)
            # Merge consecutive lines into logical paragraphs before translate/reflow.
            layout.text_blocks = merge_paragraphs(layout.text_blocks)
            pages.append(layout)

        return ExtractedDocument(
            filename=path.name,
            page_count=doc.page_count,
            title=(meta.get("title") or "").strip(),
            author=(meta.get("author") or "").strip(),
            bookmarks=bookmarks,
            pages=pages,
        )
    finally:
        doc.close()


def _extract_page(page: fitz.Page, page_index: int, settings: Settings) -> PageLayout:
    rect = page.rect
    text_blocks: list[TextBlock] = []
    images: list[ImageRegion] = []

    for img_index, img in enumerate(page.get_images(full=True)):
        xref = img[0]
        try:
            rects = page.get_image_rects(xref)
        except Exception:
            rects = []
        for rect_index, irect in enumerate(rects or []):
            images.append(
                ImageRegion(
                    id=f"img-{page_index}-{img_index}-{rect_index}",
                    page_index=page_index,
                    bbox=BBox(x0=irect.x0, y0=irect.y0, x1=irect.x1, y1=irect.y1),
                    xref=xref,
                    width=int(irect.width),
                    height=int(irect.height),
                )
            )

    raw = page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE)
    for block in raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        lines_text: list[str] = []
        font_name = ""
        font_size = 11.0
        is_bold = False
        is_italic = False
        color = 0
        x0 = y0 = x1 = y1 = None

        for line in block.get("lines", []):
            line_parts: list[str] = []
            for span in line.get("spans", []):
                span_text = span.get("text") or ""
                if not span_text:
                    continue
                line_parts.append(span_text)
                font_name = span.get("font") or font_name
                font_size = float(span.get("size") or font_size)
                color = int(span.get("color") or color)
                flags = int(span.get("flags") or 0)
                is_bold = is_bold or bool(flags & (2**4))
                is_italic = is_italic or bool(flags & (2**1))
                sx0, sy0, sx1, sy1 = span.get("bbox", (0, 0, 0, 0))
                x0 = sx0 if x0 is None else min(x0, sx0)
                y0 = sy0 if y0 is None else min(y0, sy0)
                x1 = sx1 if x1 is None else max(x1, sx1)
                y1 = sy1 if y1 is None else max(y1, sy1)
            if line_parts:
                lines_text.append("".join(line_parts))

        text = "\n".join(lines_text).strip()
        if not text or x0 is None:
            continue

        bbox = BBox(x0=x0, y0=y0, x1=x1, y1=y1)
        block_type = _classify_block(text, font_size, bbox, rect.height)
        equation = looks_like_equation(text, font_name)

        text_blocks.append(
            TextBlock(
                id=f"blk-{page_index}-{uuid4().hex[:8]}",
                page_index=page_index,
                text=text,
                bbox=bbox,
                font_name=font_name,
                font_size=font_size,
                color=color,
                is_bold=is_bold,
                is_italic=is_italic,
                do_not_translate=equation,
                block_type="equation" if equation else block_type,
            )
        )

    if settings.features.ocr_enabled and len(text_blocks) == 0:
        ocr_blocks = ocr_page_if_needed(page, page_index, settings)
        text_blocks.extend(ocr_blocks)

    return PageLayout(
        page_index=page_index,
        width=float(rect.width),
        height=float(rect.height),
        text_blocks=text_blocks,
        images=images,
    )


def _classify_block(text: str, font_size: float, bbox: BBox, page_height: float) -> str:
    if bbox.y1 < page_height * 0.08:
        return "header"
    if bbox.y0 > page_height * 0.92:
        return "footer"
    if font_size >= 14 and len(text) < 120:
        return "heading"
    if text.lower().startswith(("figure", "fig.", "table", "图", "表")):
        return "caption"
    return "paragraph"
