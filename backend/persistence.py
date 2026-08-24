"""Persist translation jobs to disk so downloads survive server reloads."""

from __future__ import annotations

import json
from pathlib import Path

from config.settings import PROJECT_ROOT, get_settings
from models.job import TranslationJob
from utils.logging_setup import get_logger

logger = get_logger(__name__)


def jobs_dir() -> Path:
    path = get_settings().temp_path / "jobs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def job_path(job_id: str) -> Path:
    return jobs_dir() / f"{job_id}.json"


def progress_path(job_id: str) -> Path:
    return jobs_dir() / f"{job_id}_progress.json"


def save_chapter_progress(
    job_id: str,
    *,
    source_path: str,
    fingerprint: str,
    chapters: dict[str, dict | str],
) -> None:
    """Persist finished chapter translations so resume can skip them."""
    try:
        path = progress_path(job_id)
        payload = {
            "source_path": source_path,
            "fingerprint": fingerprint,
            "chapters": chapters,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except Exception as exc:
        logger.warning("Failed to persist chapter progress for %s: %s", job_id[:8], exc)


def load_chapter_progress(job_id: str) -> dict | None:
    path = progress_path(job_id)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception as exc:
        logger.warning("Failed to load chapter progress for %s: %s", job_id[:8], exc)
        return None


def save_job(job: TranslationJob) -> None:
    try:
        path = job_path(job.id)
        path.write_text(job.model_dump_json(), encoding="utf-8")
    except Exception as exc:
        logger.warning("Failed to persist job %s: %s", job.id[:8], exc)


def load_job(job_id: str) -> TranslationJob | None:
    path = job_path(job_id)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return TranslationJob.model_validate(data)
    except Exception as exc:
        logger.warning("Failed to load job %s: %s", job_id[:8], exc)
        return None


def find_output_pdf(job_id: str) -> Path | None:
    """Find a completed PDF in output/ by job-id prefix (first 8 chars)."""
    prefix = job_id[:8]
    output = get_settings().output_path
    if not output.exists():
        return None
    matches = sorted(
        output.glob(f"{prefix}_*.pdf"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return matches[0] if matches else None


def recover_completed_job(job_id: str) -> TranslationJob | None:
    """Rebuild a completed job record from disk persistence and/or output PDF."""
    job = load_job(job_id)
    pdf = find_output_pdf(job_id)
    if job is None and pdf is None:
        return None

    if job is None:
        from models.job import JobStatus
        from models.job import JobProgress

        job = TranslationJob(
            id=job_id,
            status=JobStatus.COMPLETED,
            source_filename=pdf.name if pdf else "",
            output_path=str(pdf) if pdf else None,
            progress=JobProgress(percent=100.0, stage="completed", message="Finished."),
        )
        job.add_log("Recovered completed job from output file after server restart.")
    else:
        if pdf is not None:
            job.output_path = str(pdf)
            from models.job import JobStatus

            job.status = JobStatus.COMPLETED
            job.progress.percent = 100.0
            job.progress.stage = "completed"
            job.progress.message = "Finished."
    return job
