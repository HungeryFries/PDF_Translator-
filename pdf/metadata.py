"""PDF metadata and bookmark inspection."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import fitz  # PyMuPDF

from utils.logging_setup import get_logger

logger = get_logger(__name__)


@dataclass
class PdfInfo:
    page_count: int
    title: str = ""
    author: str = ""
    bookmarks: list[dict] = field(default_factory=list)


def inspect_pdf(path: Path | str) -> PdfInfo:
    """Open a PDF and return lightweight metadata without full extraction."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"PDF not found: {path}")

    try:
        doc = fitz.open(path)
    except Exception as exc:
        raise ValueError(f"Unable to open PDF: {exc}") from exc

    try:
        meta = doc.metadata or {}
        bookmarks = _parse_toc(doc.get_toc(simple=True))
        return PdfInfo(
            page_count=doc.page_count,
            title=(meta.get("title") or "").strip(),
            author=(meta.get("author") or "").strip(),
            bookmarks=bookmarks,
        )
    finally:
        doc.close()


def _parse_toc(toc: list) -> list[dict]:
    """Convert PyMuPDF TOC rows [level, title, page] into dicts."""
    result: list[dict] = []
    for row in toc or []:
        if len(row) < 3:
            continue
        level, title, page = row[0], row[1], row[2]
        result.append(
            {
                "level": int(level),
                "title": str(title).strip(),
                # PyMuPDF TOC pages are 1-based
                "page": max(0, int(page) - 1),
            }
        )
    return result
