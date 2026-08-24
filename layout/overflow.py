"""Deprecated char-count overflow planner — reflow engine is authoritative.

Kept as a thin re-export so older imports do not break.
"""

from __future__ import annotations

from config.settings import Settings
from layout.reflow import plan_reflow
from models.pdf_models import ExtractedDocument
from pdf.fonts import resolve_text_font
from utils.logging_setup import get_logger

logger = get_logger(__name__)


def plan_overflow_pages(document: ExtractedDocument, settings: Settings) -> dict:
    """Compatibility shim. Prefer ``layout.reflow.plan_reflow`` directly.

    Returns an empty dict; rebuild now uses the reflow planner exclusively.
    """
    logger.debug(
        "plan_overflow_pages is deprecated; rebuild uses plan_reflow "
        "(%s pages)",
        document.page_count,
    )
    font_path, _ = resolve_text_font(settings, prefer_cjk=True)
    _ = plan_reflow(document, settings=settings, font_path=font_path)
    return {}
