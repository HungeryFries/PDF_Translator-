"""Rebuild a translated PDF using top-to-bottom reflow (not y-overlay)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import fitz

from config.settings import Settings, get_settings
from layout.reflow import plan_reflow
from models.job import TranslationDirection
from models.pdf_models import ExtractedDocument
from pdf.fonts import resolve_text_font
from utils.logging_setup import get_logger

logger = get_logger(__name__)
LogFn = Callable[[str], None]


def rebuild_translated_pdf(
    source_path: Path | str,
    document: ExtractedDocument,
    output_path: Path | str,
    settings: Settings | None = None,
    log: LogFn | None = None,
    direction: TranslationDirection | None = None,
) -> Path:
    """Redact original text, reflow translations, preserve images/equations."""
    settings = settings or get_settings()
    source_path = Path(source_path)
    output_path = Path(output_path)
    log = log or (lambda msg: logger.info(msg))

    font_path, fontname = resolve_text_font(settings, direction=direction)
    if font_path:
        log(f"Font strategy: CJK '{fontname}' from {font_path} (no per-textbox re-embed)")
    else:
        log(f"Font strategy: built-in '{fontname}' (no file embed)")

    plan = plan_reflow(document, settings=settings, font_path=font_path)
    log(f"Reflow planned {len(plan.placed)} text boxes across {len(plan.pages)} pages.")

    src = fitz.open(source_path)
    out = fitz.open()
    try:
        font_registered_pages = 0
        for page_spec in plan.pages:
            if page_spec.is_continuation or page_spec.source_page_index is None:
                page = out.new_page(width=page_spec.width, height=page_spec.height)
            else:
                out.insert_pdf(
                    src,
                    from_page=page_spec.source_page_index,
                    to_page=page_spec.source_page_index,
                )
                page = out[-1]
                _redact_all_translatable_text(page, document, page_spec.source_page_index)

            # Register font name on each page so insert_textbox can resolve it.
            # Pass fontfile ONLY here — never on insert_textbox (that re-embeds
            # a full copy per text box and can balloon the PDF to multiple GB).
            # garbage=4 at save deduplicates identical font streams.
            if font_path:
                try:
                    page.insert_font(fontname=fontname, fontfile=font_path)
                    font_registered_pages += 1
                except Exception as exc:
                    if font_registered_pages == 0:
                        log(f"Font register failed ({exc}).")

        if font_path and font_registered_pages:
            log(
                f"Registered font '{fontname}' on {font_registered_pages} pages "
                "(single shared stream after save compaction)."
            )

        by_page: dict[int, list] = {}
        for placed in plan.placed:
            by_page.setdefault(placed.page_index, []).append(placed)

        for page_index, blocks in by_page.items():
            if page_index >= out.page_count:
                continue
            page = out[page_index]
            log(f"Drawing reflowed text on output page {page_index + 1}...")
            for block in blocks:
                _draw_textbox(page, block, fontname, use_named_font=bool(font_path))

        try:
            toc = src.get_toc(simple=True)
            if toc:
                out.set_toc(toc)
        except Exception as exc:
            log(f"Could not copy bookmarks: {exc}")

        output_path.parent.mkdir(parents=True, exist_ok=True)
        out.save(output_path, deflate=True, garbage=4, clean=True)
        size_mb = output_path.stat().st_size / (1024 * 1024)
        log(f"Wrote {output_path.name} ({size_mb:.1f} MB)")
        max_mb = settings.layout.max_output_mb
        if size_mb > max_mb:
            log(
                f"WARNING: output size {size_mb:.1f} MB exceeds max_output_mb={max_mb}. "
                "Check for accidental font re-embedding."
            )
        return output_path
    finally:
        out.close()
        src.close()


def _redact_all_translatable_text(
    page: fitz.Page,
    document: ExtractedDocument,
    source_page_index: int,
) -> None:
    """White-out original glyphs for blocks that will be reflowed elsewhere."""
    if source_page_index >= len(document.pages):
        return
    layout = document.pages[source_page_index]
    for block in layout.text_blocks:
        if block.do_not_translate or block.block_type == "equation":
            continue
        page.add_redact_annot(fitz.Rect(block.bbox.as_tuple()), fill=(1, 1, 1))
    if layout.text_blocks:
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE)


def _draw_textbox(page: fitz.Page, block, fontname: str, use_named_font: bool) -> None:
    """Draw with insert_textbox only — never pass fontfile (prevents multi-GB re-embeds)."""
    rect = fitz.Rect(block.bbox.as_tuple())
    if rect.height < 2 or rect.width < 2:
        return
    color = _int_to_rgb(block.color)
    kwargs: dict = {
        "fontname": fontname if use_named_font else "helv",
        "fontsize": block.font_size,
        "color": color,
        "align": block.align,
    }

    remaining = page.insert_textbox(rect, block.text, **kwargs)
    if remaining < 0:
        floor = max(8.0, block.font_size * 0.85)
        trial = block.font_size
        while remaining < 0 and trial > floor + 0.1:
            trial -= 0.5
            kwargs["fontsize"] = trial
            remaining = page.insert_textbox(rect, block.text, **kwargs)


def _int_to_rgb(value: int) -> tuple[float, float, float]:
    r = ((value >> 16) & 255) / 255.0
    g = ((value >> 8) & 255) / 255.0
    b = (value & 255) / 255.0
    return (r, g, b)
