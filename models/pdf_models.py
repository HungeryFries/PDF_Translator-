"""PDF extraction and layout domain models."""

from __future__ import annotations

from pydantic import BaseModel, Field


class BBox(BaseModel):
    """Axis-aligned bounding box in PDF page coordinates (points)."""

    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def width(self) -> float:
        return max(0.0, self.x1 - self.x0)

    @property
    def height(self) -> float:
        return max(0.0, self.y1 - self.y0)

    def as_tuple(self) -> tuple[float, float, float, float]:
        return (self.x0, self.y0, self.x1, self.y1)


class TextBlock(BaseModel):
    id: str
    page_index: int
    text: str
    bbox: BBox
    font_name: str = ""
    font_size: float = 11.0
    color: int = 0
    is_bold: bool = False
    is_italic: bool = False
    do_not_translate: bool = False
    block_type: str = "paragraph"  # paragraph | heading | caption | footer | header
    translated_text: str | None = None
    chapter_id: str | None = None


class ImageRegion(BaseModel):
    id: str
    page_index: int
    bbox: BBox
    xref: int | None = None
    width: int = 0
    height: int = 0


class PageLayout(BaseModel):
    page_index: int
    width: float
    height: float
    text_blocks: list[TextBlock] = Field(default_factory=list)
    images: list[ImageRegion] = Field(default_factory=list)


class Chapter(BaseModel):
    id: str
    title: str
    start_page: int
    end_page: int
    block_ids: list[str] = Field(default_factory=list)
    source_text: str = ""
    translated_text: str | None = None


class ExtractedDocument(BaseModel):
    filename: str
    page_count: int
    title: str = ""
    author: str = ""
    bookmarks: list[dict] = Field(default_factory=list)
    pages: list[PageLayout] = Field(default_factory=list)
    chapters: list[Chapter] = Field(default_factory=list)

    def blocks_by_id(self) -> dict[str, TextBlock]:
        return {
            block.id: block
            for page in self.pages
            for block in page.text_blocks
        }
