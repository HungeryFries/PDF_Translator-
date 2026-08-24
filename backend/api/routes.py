"""FastAPI HTTP routes."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from backend.api.sse import event_stream
from backend.jobs import job_store
from backend.pipeline import run_translation_pipeline
from config.settings import get_settings
from models.job import JobStatus, TranslationDirection
from pdf.metadata import inspect_pdf
from utils.logging_setup import get_logger

logger = get_logger(__name__)
router = APIRouter()


class CreateJobRequest(BaseModel):
    direction: TranslationDirection = TranslationDirection.EN_TO_ZH


class JobResponse(BaseModel):
    id: str
    status: str
    direction: str
    source_filename: str
    page_count: int
    chapter_count: int
    progress: dict
    output_path: str | None
    error: str | None
    logs: list[dict]


def _job_to_response(job) -> JobResponse:
    return JobResponse(
        id=job.id,
        status=job.status.value,
        direction=job.direction.value,
        source_filename=job.source_filename,
        page_count=job.page_count,
        chapter_count=job.chapter_count,
        progress=job.progress.model_dump(mode="json"),
        output_path=job.output_path,
        error=job.error,
        logs=[event.model_dump(mode="json") for event in job.logs],
    )


@router.get("/health")
async def health() -> dict:
    settings = get_settings()
    return {
        "status": "ok",
        "app": settings.app.name,
        "gemini_configured": bool(settings.gemini_api_key),
        "features": settings.features.model_dump(),
    }


@router.post("/jobs", response_model=JobResponse)
async def create_job(body: CreateJobRequest) -> JobResponse:
    job = await job_store.create(direction=body.direction)
    return _job_to_response(job)


@router.get("/jobs/{job_id}", response_model=JobResponse)
async def get_job(job_id: str) -> JobResponse:
    job = await job_store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return _job_to_response(job)


@router.get("/jobs/{job_id}/events")
async def job_events(job_id: str) -> StreamingResponse:
    job = await job_store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return StreamingResponse(
        event_stream(job_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/jobs/{job_id}/upload", response_model=JobResponse)
async def upload_pdf(
    job_id: str,
    file: UploadFile = File(...),
    direction: str = Form(default="en_to_zh"),
) -> JobResponse:
    job = await job_store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported")

    try:
        job.direction = TranslationDirection(direction)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid translation direction") from exc

    settings = get_settings()
    settings.temp_path.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file.filename).name
    dest = settings.temp_path / f"{job_id}_{safe_name}"

    await job_store.set_status(job_id, JobStatus.UPLOADING)
    await job_store.log(job_id, f"Loading PDF: {safe_name}")
    await job_store.progress(job_id, 2.0, "uploading", "Uploading PDF...")

    try:
        content = await file.read()
        if not content:
            raise HTTPException(status_code=400, detail="Empty file")
        dest.write_bytes(content)

        info = inspect_pdf(dest)
        job.source_filename = safe_name
        job.source_path = str(dest)
        job.page_count = info.page_count
        job.metadata = {
            "title": info.title,
            "author": info.author,
            "bookmark_count": len(info.bookmarks),
        }
        await job_store.update(job)
        await job_store.log(job_id, f"Found {info.page_count} pages.")
        if info.bookmarks:
            await job_store.log(job_id, f"Found {len(info.bookmarks)} bookmarks.")
        await job_store.progress(job_id, 8.0, "uploaded", "PDF uploaded and inspected.")
        await job_store.set_status(job_id, JobStatus.PENDING)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Upload failed")
        job.error = str(exc)
        await job_store.set_status(job_id, JobStatus.FAILED)
        await job_store.log(job_id, f"Upload failed: {exc}", level="ERROR")
        raise HTTPException(status_code=400, detail=f"Invalid or corrupted PDF: {exc}") from exc

    return _job_to_response(job)


@router.post("/jobs/{job_id}/translate", response_model=JobResponse)
async def start_translation(job_id: str) -> JobResponse:
    job = await job_store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if not job.source_path or not Path(job.source_path).exists():
        raise HTTPException(status_code=400, detail="Upload a PDF before translating")
    if job.status == JobStatus.PAUSED:
        raise HTTPException(
            status_code=409,
            detail="Job is paused. Use Resume instead of Translate.",
        )
    if job.status in {
        JobStatus.EXTRACTING,
        JobStatus.DETECTING_CHAPTERS,
        JobStatus.TRANSLATING,
        JobStatus.REBUILDING,
        JobStatus.SAVING,
    }:
        raise HTTPException(status_code=409, detail="Translation already in progress")

    import asyncio

    asyncio.create_task(run_translation_pipeline(job_id))
    await job_store.log(job_id, "Translation started.")
    return _job_to_response(job)


@router.post("/jobs/{job_id}/pause", response_model=JobResponse)
async def pause_job(job_id: str) -> JobResponse:
    job = await job_store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    try:
        job = await job_store.request_pause(job_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _job_to_response(job)


@router.post("/jobs/{job_id}/resume", response_model=JobResponse)
async def resume_job(job_id: str) -> JobResponse:
    job = await job_store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    try:
        job = await job_store.resume(job_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    # Warm local Ollama so the first post-resume chunk avoids cold-load latency.
    _warm_ollama_async()
    return _job_to_response(job)


def _warm_ollama_async() -> None:
    """Fire-and-forget tiny Ollama generate so the model stays loaded."""
    import asyncio

    settings = get_settings()
    if not settings.features.ollama_enabled:
        return

    async def _ping() -> None:
        try:
            import httpx

            cfg = settings.ollama
            url = f"{cfg.base_url.rstrip('/')}/api/generate"
            payload = {
                "model": cfg.model,
                "prompt": "ok",
                "stream": False,
                "keep_alive": cfg.keep_alive,
                "think": False,
                "options": {"num_predict": 1},
            }
            async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=3.0)) as client:
                await client.post(url, json=payload)
        except Exception as exc:
            logger.debug("Ollama warm ping skipped: %s", exc)

    try:
        loop = asyncio.get_running_loop()
        loop.create_task(_ping())
    except RuntimeError:
        pass


@router.get("/jobs/{job_id}/download")
async def download_result(job_id: str) -> FileResponse:
    from backend.persistence import find_output_pdf

    job = await job_store.get(job_id)
    path: Path | None = None

    if job and job.output_path:
        candidate = Path(job.output_path)
        if candidate.exists():
            path = candidate

    if path is None:
        path = find_output_pdf(job_id)

    if path is None or not path.exists():
        if job is None:
            raise HTTPException(
                status_code=404,
                detail=(
                    "Job not found. The server may have restarted. "
                    "Check the output/ folder for your translated PDF."
                ),
            )
        raise HTTPException(status_code=404, detail="Translated PDF not found on disk")

    # If we found a file after a restart, treat the job as completed for the client.
    if job is not None and job.status != JobStatus.COMPLETED:
        job.status = JobStatus.COMPLETED
        job.output_path = str(path)
        await job_store.update(job)

    return FileResponse(
        path,
        media_type="application/pdf",
        filename=path.name,
        headers={"Content-Disposition": f'attachment; filename="{path.name}"'},
    )


@router.get("/outputs/latest")
async def download_latest_output() -> FileResponse:
    """Download the most recently written translated PDF (recovery helper)."""
    settings = get_settings()
    files = sorted(
        settings.output_path.glob("*_translated.pdf"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not files:
        # Also accept any pdf in output/
        files = sorted(
            [p for p in settings.output_path.glob("*.pdf")],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
    if not files:
        raise HTTPException(status_code=404, detail="No translated PDFs in output/")
    path = files[0]
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=path.name,
        headers={"Content-Disposition": f'attachment; filename="{path.name}"'},
    )


@router.post("/demo/progress")
async def demo_progress() -> JobResponse:
    """Stage-1 smoke endpoint: create a job and emit demo SSE progress."""
    import asyncio

    from backend.pipeline import run_demo_progress

    job = await job_store.create(direction=TranslationDirection.EN_TO_ZH, source_filename="demo.pdf")
    asyncio.create_task(run_demo_progress(job.id))
    return _job_to_response(job)
