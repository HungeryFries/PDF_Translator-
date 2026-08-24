"""Top-to-bottom page reflow planner (never reuses original y)."""

from __future__ import annotations

from dataclasses import dataclass, field

import fitz

from config.settings import LayoutSettings, Settings, get_settings
from layout.metrics import load_font, measure_wrapped_height, split_text_to_height
from models.pdf_models import BBox, ExtractedDocument, ImageRegion, TextBlock
from utils.logging_setup import get_logger

logger = get_logger(__name__)


@dataclass
class PlacedBlock:
    """A text block assigned a final draw rectangle after reflow."""

    text: str
    page_index: int  # index into output page list (source + continuations)
    source_page_index: int
    bbox: BBox
    font_size: float
    color: int = 0
    is_bold: bool = False
    is_italic: bool = False
    block_type: str = "paragraph"
    align: int = 0  # fitz.TEXT_ALIGN_LEFT


@dataclass
class ReflowPage:
    """One output page: either a copy of a source page or a blank continuation."""

    source_page_index: int | None  # None => blank continuation
    width: float
    height: float
    is_continuation: bool = False


@dataclass
class ReflowPlan:
    pages: list[ReflowPage] = field(default_factory=list)
    placed: list[PlacedBlock] = field(default_factory=list)


def plan_reflow(
    document: ExtractedDocument,
    settings: Settings | None = None,
    font_path: str | None = None,
) -> ReflowPlan:
    """Compute placed textboxes with a running vertical cursor per page flow."""
    settings = settings or get_settings()
    layout_cfg = settings.layout
    font = load_font(font_path)
    plan = ReflowPlan()

    # Map: source page index -> list of output page indices that belong to it
    # (first is the original page copy, rest are continuations).
    for page in document.pages:
        top = page.height * layout_cfg.top_margin_ratio
        bottom = page.height * (1.0 - layout_cfg.bottom_margin_ratio)
        # Prefer content bounds from body text if present.
        body = [
            b
            for b in page.text_blocks
            if b.block_type not in {"header", "footer"} and not b.do_not_translate
        ]
        if body:
            top = min(top, min(b.bbox.y0 for b in body))
            # Keep a floor so we don't start under the header too aggressively.
            top = max(page.height * 0.06, top)

        out_page_idx = len(plan.pages)
        plan.pages.append(
            ReflowPage(
                source_page_index=page.page_index,
                width=page.width,
                height=page.height,
                is_continuation=False,
            )
        )

        reserved = _reserved_rects(page.images, page.text_blocks)
        # Fixed-position headers/footers (and equations) drawn at original coords.
        for block in page.text_blocks:
            if block.block_type in {"header", "footer"} or block.do_not_translate:
                text = (block.translated_text or block.text or "").strip()
                if not text and block.do_not_translate:
                    continue
                if block.do_not_translate:
                    # Equations stay visually as original glyphs (not redrawn).
                    continue
                plan.placed.append(
                    PlacedBlock(
                        text=text,
                        page_index=out_page_idx,
                        source_page_index=page.page_index,
                        bbox=block.bbox.model_copy(),
                        font_size=block.font_size,
                        color=block.color,
                        is_bold=block.is_bold,
                        is_italic=block.is_italic,
                        block_type=block.block_type,
                        align=fitz.TEXT_ALIGN_CENTER
                        if block.block_type == "heading"
                        else fitz.TEXT_ALIGN_LEFT,
                    )
                )

        flow_blocks = [
            b
            for b in page.text_blocks
            if b.block_type not in {"header", "footer"} and not b.do_not_translate
        ]
        flow_blocks.sort(key=lambda b: (b.bbox.y0, b.bbox.x0))

        current_y = top
        active_page_idx = out_page_idx
        content_bottom = bottom

        for block in flow_blocks:
            text = (block.translated_text or block.text or "").strip()
            if not text:
                continue

            fontsize = max(block.font_size * layout_cfg.min_font_scale, 8.0)
            x0 = block.bbox.x0
            width = max(block.bbox.width, fontsize * 4)
            # Clamp width to page margins.
            max_x1 = page.width * (1.0 - layout_cfg.side_margin_ratio)
            if x0 + width > max_x1:
                width = max(fontsize * 4, max_x1 - x0)
            x0 = max(page.width * layout_cfg.side_margin_ratio, x0)

            remaining = text
            while remaining:
                available = content_bottom - current_y
                spacing = _spacing_after(block.block_type, layout_cfg)

                if available < fontsize * 1.5:
                    # New continuation page.
                    active_page_idx = _open_continuation(plan, page)
                    current_y = page.height * layout_cfg.top_margin_ratio
                    content_bottom = page.height * (1.0 - layout_cfg.bottom_margin_ratio)
                    available = content_bottom - current_y

                height = measure_wrapped_height(
                    remaining, font, fontsize, width, layout_cfg.line_gap_factor
                )
                rect = fitz.Rect(x0, current_y, x0 + width, current_y + height)

                # Jump below reserved regions (images / equations) until clear.
                guard = 0
                while guard < 20:
                    bumped = _avoid_reserved(
                        rect, reserved, spacing=layout_cfg.overflow_line_gap
                    )
                    if bumped is None:
                        break
                    current_y = bumped
                    if current_y >= content_bottom - fontsize:
                        active_page_idx = _open_continuation(plan, page)
                        current_y = page.height * layout_cfg.top_margin_ratio
                        content_bottom = page.height * (1.0 - layout_cfg.bottom_margin_ratio)
                    height = measure_wrapped_height(
                        remaining, font, fontsize, width, layout_cfg.line_gap_factor
                    )
                    rect = fitz.Rect(x0, current_y, x0 + width, current_y + height)
                    available = content_bottom - current_y
                    guard += 1

                available = content_bottom - current_y

                if height > available + 0.5:
                    head, tail = split_text_to_height(
                        remaining,
                        font,
                        fontsize,
                        width,
                        max(available, fontsize * 1.5),
                        layout_cfg.line_gap_factor,
                    )
                    if not head:
                        active_page_idx = _open_continuation(plan, page)
                        current_y = page.height * layout_cfg.top_margin_ratio
                        content_bottom = page.height * (1.0 - layout_cfg.bottom_margin_ratio)
                        continue
                    draw_h = measure_wrapped_height(
                        head, font, fontsize, width, layout_cfg.line_gap_factor
                    )
                    place_rect = BBox(
                        x0=x0,
                        y0=current_y,
                        x1=x0 + width,
                        y1=min(content_bottom, current_y + draw_h),
                    )
                    plan.placed.append(
                        _make_placed(block, head, active_page_idx, place_rect, fontsize)
                    )
                    remaining = tail
                    current_y = place_rect.y1 + spacing
                    if remaining:
                        active_page_idx = _open_continuation(plan, page)
                        current_y = page.height * layout_cfg.top_margin_ratio
                        content_bottom = page.height * (1.0 - layout_cfg.bottom_margin_ratio)
                    continue

                place_rect = BBox(x0=rect.x0, y0=rect.y0, x1=rect.x1, y1=rect.y1)
                plan.placed.append(
                    _make_placed(block, remaining, active_page_idx, place_rect, fontsize)
                )
                current_y = place_rect.y1 + spacing
                remaining = ""

    return plan


def _make_placed(
    block: TextBlock,
    text: str,
    page_index: int,
    bbox: BBox,
    fontsize: float,
) -> PlacedBlock:
    align = fitz.TEXT_ALIGN_LEFT
    if block.block_type == "heading" and len(text) < 80:
        align = fitz.TEXT_ALIGN_CENTER
    return PlacedBlock(
        text=text,
        page_index=page_index,
        source_page_index=block.page_index,
        bbox=bbox,
        font_size=fontsize,
        color=block.color,
        is_bold=block.is_bold,
        is_italic=block.is_italic,
        block_type=block.block_type,
        align=align,
    )


def _open_continuation(plan: ReflowPlan, page) -> int:
    plan.pages.append(
        ReflowPage(
            source_page_index=None,
            width=page.width,
            height=page.height,
            is_continuation=True,
        )
    )
    return len(plan.pages) - 1


def _reserved_rects(
    images: list[ImageRegion],
    blocks: list[TextBlock],
) -> list[fitz.Rect]:
    rects = [fitz.Rect(img.bbox.as_tuple()) for img in images]
    for block in blocks:
        if block.do_not_translate or block.block_type == "equation":
            rects.append(fitz.Rect(block.bbox.as_tuple()))
    return rects


def _avoid_reserved(
    rect: fitz.Rect,
    reserved: list[fitz.Rect],
    spacing: float,
) -> float | None:
    """If rect hits a reserved region, return a new y0 below it; else None."""
    for r in reserved:
        if rect.intersects(r):
            return r.y1 + spacing
    return None


def _spacing_after(block_type: str, cfg: LayoutSettings) -> float:
    if block_type == "heading":
        return cfg.heading_spacing_after
    if block_type == "caption":
        return cfg.paragraph_spacing * 0.75
    return cfg.paragraph_spacing
