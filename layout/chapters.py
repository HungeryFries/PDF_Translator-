"""Chapter boundary detection from bookmarks or heading heuristics."""

from __future__ import annotations

from uuid import uuid4

from config.settings import Settings, get_settings
from models.pdf_models import Chapter, ExtractedDocument, TextBlock
from utils.logging_setup import get_logger

logger = get_logger(__name__)


def detect_chapters(
    document: ExtractedDocument,
    settings: Settings | None = None,
) -> list[Chapter]:
    """Detect chapters via TOC/bookmarks first, else heading-size heuristics."""
    settings = settings or get_settings()

    if document.bookmarks:
        chapters = _from_bookmarks(document)
        if chapters:
            _assign_blocks_and_text(document, chapters)
            return chapters

    chapters = _from_headings(document, settings)
    _assign_blocks_and_text(document, chapters)
    return chapters


def _from_bookmarks(document: ExtractedDocument) -> list[Chapter]:
    # Prefer top-level bookmarks as chapter starts.
    tops = [b for b in document.bookmarks if int(b.get("level", 1)) == 1]
    if not tops:
        tops = list(document.bookmarks)
    if not tops:
        return []

    chapters: list[Chapter] = []
    for index, bookmark in enumerate(tops):
        start = int(bookmark.get("page", 0))
        end = (
            int(tops[index + 1]["page"]) - 1
            if index + 1 < len(tops)
            else document.page_count - 1
        )
        end = max(start, min(end, document.page_count - 1))
        chapters.append(
            Chapter(
                id=f"ch-{uuid4().hex[:8]}",
                title=str(bookmark.get("title") or f"Chapter {index + 1}"),
                start_page=start,
                end_page=end,
            )
        )
    return chapters


def _from_headings(document: ExtractedDocument, settings: Settings) -> list[Chapter]:
    sizes = [
        block.font_size
        for page in document.pages
        for block in page.text_blocks
        if block.block_type == "paragraph" and len(block.text) > 40
    ]
    median = sorted(sizes)[len(sizes) // 2] if sizes else 11.0
    threshold = median * settings.layout.heading_size_ratio

    heading_pages: list[tuple[int, str]] = []
    for page in document.pages:
        for block in page.text_blocks:
            if block.block_type in {"header", "footer", "equation"}:
                continue
            if block.font_size >= threshold and len(block.text) < 160:
                heading_pages.append((page.page_index, block.text.split("\n", 1)[0][:80]))
                break

    if not heading_pages:
        return [
            Chapter(
                id=f"ch-{uuid4().hex[:8]}",
                title="Full Document",
                start_page=0,
                end_page=max(0, document.page_count - 1),
            )
        ]

    chapters: list[Chapter] = []
    for index, (start, title) in enumerate(heading_pages):
        end = (
            heading_pages[index + 1][0] - 1
            if index + 1 < len(heading_pages)
            else document.page_count - 1
        )
        chapters.append(
            Chapter(
                id=f"ch-{uuid4().hex[:8]}",
                title=title or f"Chapter {index + 1}",
                start_page=start,
                end_page=max(start, end),
            )
        )
    return chapters


def _assign_blocks_and_text(document: ExtractedDocument, chapters: list[Chapter]) -> None:
    for chapter in chapters:
        block_ids: list[str] = []
        parts: list[str] = []
        for page in document.pages:
            if page.page_index < chapter.start_page or page.page_index > chapter.end_page:
                continue
            for block in page.text_blocks:
                block.chapter_id = chapter.id
                block_ids.append(block.id)
                if block.do_not_translate:
                    continue
                if block.text.strip():
                    parts.append(block.text.strip())
        chapter.block_ids = block_ids
        chapter.source_text = "\n\n".join(parts)
