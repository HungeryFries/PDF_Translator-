"""Tests for job persistence and download recovery after restart."""

from __future__ import annotations

import sys
from pathlib import Path

import fitz
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _make_pdf(path: Path) -> None:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Hello translated")
    doc.save(path)
    doc.close()


def test_find_output_pdf(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from backend import persistence
    from config.settings import Settings

    settings = Settings()
    out = tmp_path / "output"
    out.mkdir()
    monkeypatch.setattr(persistence, "get_settings", lambda: settings)
    monkeypatch.setattr(settings.paths, "output_dir", str(out))

    job_id = "abcdef12-3456-7890-abcd-ef1234567890"
    pdf_path = out / f"{job_id[:8]}_sample_translated.pdf"
    _make_pdf(pdf_path)

    found = persistence.find_output_pdf(job_id)
    assert found is not None
    assert found.name == pdf_path.name


def test_save_and_load_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from backend import persistence
    from config.settings import Settings
    from models.job import JobStatus, TranslationDirection, TranslationJob

    settings = Settings()
    monkeypatch.setattr(persistence, "get_settings", lambda: settings)
    monkeypatch.setattr(settings.paths, "temp_dir", str(tmp_path))

    job = TranslationJob(
        direction=TranslationDirection.EN_TO_ZH,
        status=JobStatus.COMPLETED,
        source_filename="book.pdf",
        output_path=str(tmp_path / "out.pdf"),
    )
    persistence.save_job(job)
    loaded = persistence.load_job(job.id)
    assert loaded is not None
    assert loaded.status == JobStatus.COMPLETED
    assert loaded.source_filename == "book.pdf"


@pytest.mark.asyncio
async def test_download_after_store_cleared(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Simulate uvicorn reload: memory empty, PDF still on disk."""
    from backend import persistence
    from backend.jobs import JobStore
    from config.settings import Settings
    from httpx import ASGITransport, AsyncClient
    import backend.jobs as jobs_mod
    from backend.main import app

    settings = Settings()
    out = tmp_path / "output"
    out.mkdir()
    monkeypatch.setattr(persistence, "get_settings", lambda: settings)
    monkeypatch.setattr(settings.paths, "output_dir", str(out))
    monkeypatch.setattr(settings.paths, "temp_dir", str(tmp_path))

    job_id = "abcdef12-3456-7890-abcd-ef1234567890"
    pdf_path = out / f"{job_id[:8]}_sample_translated.pdf"
    _make_pdf(pdf_path)

    jobs_mod.job_store = JobStore()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get(f"/api/jobs/{job_id}/download")
        assert res.status_code == 200, res.text
        assert "pdf" in res.headers.get("content-type", "")
        assert len(res.content) > 50

        latest = await client.get("/api/outputs/latest")
        assert latest.status_code == 200
