"""Unit tests for dictionary, equations, chapters, and API health."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_load_dictionaries(tmp_path: Path) -> None:
    from dictionary.loader import load_dictionaries

    (tmp_path / "sample.txt").write_text(
        "# comment\nHello\t你好\nAPI=API\nfoo => bar\n",
        encoding="utf-8",
    )
    glossary = load_dictionaries(tmp_path)
    assert glossary["Hello"] == "你好"
    assert glossary["API"] == "API"
    assert glossary["foo"] == "bar"


def test_load_dictionaries_missing_dir(tmp_path: Path) -> None:
    from dictionary.loader import load_dictionaries

    assert load_dictionaries(tmp_path / "missing") == {}


def test_looks_like_equation() -> None:
    from pdf.equations import looks_like_equation

    assert looks_like_equation("E = mc^2", "CMMI10")
    assert looks_like_equation(r"\sum_{i=1}^n x_i", "")
    assert not looks_like_equation("Once upon a time in a quiet village.", "Times-Roman")


def test_detect_chapters_from_bookmarks() -> None:
    from layout.chapters import detect_chapters
    from models.pdf_models import BBox, ExtractedDocument, PageLayout, TextBlock

    doc = ExtractedDocument(
        filename="book.pdf",
        page_count=4,
        bookmarks=[
            {"level": 1, "title": "Intro", "page": 0},
            {"level": 1, "title": "Chapter Two", "page": 2},
        ],
        pages=[
            PageLayout(
                page_index=i,
                width=612,
                height=792,
                text_blocks=[
                    TextBlock(
                        id=f"b{i}",
                        page_index=i,
                        text=f"Page {i} body text " * 5,
                        bbox=BBox(x0=72, y0=72, x1=500, y1=200),
                        font_size=11,
                    )
                ],
            )
            for i in range(4)
        ],
    )
    chapters = detect_chapters(doc)
    assert len(chapters) == 2
    assert chapters[0].title == "Intro"
    assert chapters[0].end_page == 1
    assert chapters[1].title == "Chapter Two"
    assert chapters[1].source_text


def test_progress_tracker_eta() -> None:
    from utils.progress import ProgressTracker

    tracker = ProgressTracker(total_units=100)
    tracker.update(0)
    assert tracker.eta_seconds() is None
    tracker.update(50)
    eta = tracker.eta_seconds()
    assert eta is None or eta >= 0


@pytest.mark.asyncio
async def test_health_endpoint() -> None:
    from httpx import ASGITransport, AsyncClient

    from backend.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert "features" in payload


@pytest.mark.asyncio
async def test_create_job_and_demo_progress() -> None:
    from httpx import ASGITransport, AsyncClient

    from backend.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post("/api/jobs", json={"direction": "en_to_zh"})
        assert created.status_code == 200
        job_id = created.json()["id"]

        got = await client.get(f"/api/jobs/{job_id}")
        assert got.status_code == 200
        assert got.json()["status"] == "pending"
