"""Merge consecutive PDF lines into logical paragraphs for translation/reflow."""

from __future__ import annotations

from uuid import uuid4

from models.pdf_models import BBox, TextBlock
from utils.logging_setup import get_logger

logger = get_logger(__name__)

_NON_MERGE_TYPES = frozenset({"heading", "caption", "header", "footer", "equation"})


def merge_paragraphs(
    blocks: list[TextBlock],
    *,
    indent_tolerance: float = 18.0,
    max_gap_factor: float = 1.35,
    font_size_tolerance: float = 1.0,
) -> list[TextBlock]:
    """Merge consecutive line-like blocks into paragraph blocks.

    Non-mergeable types (headings, captions, headers/footers, equations) are
    left as standalone blocks. Body lines that share indent, font size, and
    tight vertical spacing are joined.
    """
    if not blocks:
        return []

    ordered = sorted(blocks, key=lambda b: (b.page_index, b.bbox.y0, b.bbox.x0))
    merged: list[TextBlock] = []
    current: TextBlock | None = None

    for block in ordered:
        if block.block_type in _NON_MERGE_TYPES or block.do_not_translate:
            if current is not None:
                merged.append(current)
                current = None
            merged.append(block)
            continue

        if current is None:
            current = block.model_copy(deep=True)
            continue

        if _can_merge(current, block, indent_tolerance, max_gap_factor, font_size_tolerance):
            current = _combine(current, block)
        else:
            merged.append(current)
            current = block.model_copy(deep=True)

    if current is not None:
        merged.append(current)

    logger.debug("Merged %s line blocks into %s paragraphs", len(blocks), len(merged))
    return merged


def merge_document_pages(pages: list, settings=None) -> None:
    """In-place: replace each page's text_blocks with merged paragraphs."""
    for page in pages:
        page.text_blocks = merge_paragraphs(page.text_blocks)


def _can_merge(
    a: TextBlock,
    b: TextBlock,
    indent_tolerance: float,
    max_gap_factor: float,
    font_size_tolerance: float,
) -> bool:
    if a.page_index != b.page_index:
        return False
    if abs(a.font_size - b.font_size) > font_size_tolerance:
        return False
    if abs(a.bbox.x0 - b.bbox.x0) > indent_tolerance:
        return False
    gap = b.bbox.y0 - a.bbox.y1
    if gap < -1.0:
        return False
    max_gap = max(a.font_size, b.font_size) * max_gap_factor
    return gap <= max_gap


def _combine(a: TextBlock, b: TextBlock) -> TextBlock:
    joined = _join_text(a.text, b.text)
    return TextBlock(
        id=f"para-{a.page_index}-{uuid4().hex[:8]}",
        page_index=a.page_index,
        text=joined,
        bbox=BBox(
            x0=min(a.bbox.x0, b.bbox.x0),
            y0=min(a.bbox.y0, b.bbox.y0),
            x1=max(a.bbox.x1, b.bbox.x1),
            y1=max(a.bbox.y1, b.bbox.y1),
        ),
        font_name=a.font_name or b.font_name,
        font_size=a.font_size,
        color=a.color,
        is_bold=a.is_bold or b.is_bold,
        is_italic=a.is_italic or b.is_italic,
        do_not_translate=False,
        block_type="paragraph",
        translated_text=None,
        chapter_id=a.chapter_id or b.chapter_id,
    )


def _join_text(left: str, right: str) -> str:
    left = left.rstrip()
    right = right.lstrip()
    if not left:
        return right
    if not right:
        return left
    if _is_cjk_char(left[-1]) and _is_cjk_char(right[0]):
        return left + right
    if left.endswith(("-", "—")):
        return left[:-1] + right
    return f"{left} {right}"


def _is_cjk_char(ch: str) -> bool:
    code = ord(ch)
    return (
        0x4E00 <= code <= 0x9FFF
        or 0x3400 <= code <= 0x4DBF
        or 0xF900 <= code <= 0xFAFF
        or 0x3000 <= code <= 0x303F
    )
