"""Tests for job pause / resume controls."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.mark.asyncio
async def test_pause_and_resume_gate() -> None:
    from backend.jobs import JobStore
    from models.job import JobStatus, TranslationDirection

    store = JobStore()
    job = await store.create(TranslationDirection.EN_TO_ZH, "book.pdf")
    await store.set_status(job.id, JobStatus.TRANSLATING)

    await store.request_pause(job.id)
    paused = await store.get(job.id)
    assert paused is not None
    assert paused.status == JobStatus.PAUSED
    assert paused.resume_status == JobStatus.TRANSLATING

    # wait_while_paused should block until resume
    resumed = {"ok": False}

    async def waiter() -> None:
        await store.wait_while_paused(job.id)
        resumed["ok"] = True

    task = asyncio.create_task(waiter())
    await asyncio.sleep(0.05)
    assert not resumed["ok"]

    await store.resume(job.id)
    await asyncio.wait_for(task, timeout=2.0)
    assert resumed["ok"]

    after = await store.get(job.id)
    assert after is not None
    assert after.status == JobStatus.TRANSLATING


@pytest.mark.asyncio
async def test_pause_rejects_idle_job() -> None:
    from backend.jobs import JobStore
    from models.job import TranslationDirection

    store = JobStore()
    job = await store.create(TranslationDirection.EN_TO_ZH)
    with pytest.raises(ValueError, match="Cannot pause"):
        await store.request_pause(job.id)


@pytest.mark.asyncio
async def test_pause_resume_http_endpoints() -> None:
    from httpx import ASGITransport, AsyncClient

    from backend.jobs import job_store
    from backend.main import app
    from models.job import JobStatus, TranslationDirection

    job = await job_store.create(TranslationDirection.EN_TO_ZH, "demo.pdf")
    await job_store.set_status(job.id, JobStatus.TRANSLATING)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        paused = await client.post(f"/api/jobs/{job.id}/pause")
        assert paused.status_code == 200
        assert paused.json()["status"] == "paused"

        resumed = await client.post(f"/api/jobs/{job.id}/resume")
        assert resumed.status_code == 200
        assert resumed.json()["status"] == "translating"
