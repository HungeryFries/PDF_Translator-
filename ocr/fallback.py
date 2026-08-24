"""OCR fallback using pytesseract when a page has no extractable text."""

from __future__ import annotations

from uuid import uuid4

import fitz

from config.settings import Settings
from models.pdf_models import BBox, TextBlock
from utils.logging_setup import get_logger

logger = get_logger(__name__)


def ocr_page_if_needed(
    page: fitz.Page,
    page_index: int,
    settings: Settings,
) -> list[TextBlock]:
    """Rasterize a page and OCR it. Returns [] if OCR is unavailable."""
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        logger.warning("pytesseract/Pillow not available; skipping OCR")
        return []

    try:
        zoom = settings.ocr.dpi / 72.0
        matrix = fitz.Matrix(zoom, zoom)
        pix = page.get_pixmap(matrix=matrix, alpha=False)
        image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        text = pytesseract.image_to_string(image, lang=settings.ocr.lang)
        text = (text or "").strip()
        if not text:
            return []

        rect = page.rect
        margin = min(rect.width, rect.height) * 0.08
        return [
            TextBlock(
                id=f"ocr-{page_index}-{uuid4().hex[:8]}",
                page_index=page_index,
                text=text,
                bbox=BBox(
                    x0=margin,
                    y0=margin,
                    x1=rect.width - margin,
                    y1=rect.height - margin,
                ),
                font_name="OCR",
                font_size=11.0,
                block_type="paragraph",
            )
        ]
    except Exception as exc:
        logger.warning("OCR failed on page %s: %s", page_index + 1, exc)
        return []
