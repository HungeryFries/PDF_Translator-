"""In-memory job store with async event fan-out for SSE clients."""

from __future__ import annotations

import asyncio
from typing import Any

from backend.persistence import recover_completed_job, save_job
from models.job import (
    PAUSABLE_STATUSES,
    JobProgress,
    JobStatus,
    LogEvent,
    TranslationDirection,
    TranslationJob,
)
from utils.logging_setup import get_logger

logger = get_logger(__name__)


class JobStore:
    """In-memory job store with disk persistence for reload survival."""

    def __init__(self) -> None:
        self._jobs: dict[str, TranslationJob] = {}
        self._subscribers: dict[str, list[asyncio.Queue[dict[str, Any]]]] = {}
        # Event is set when the job may proceed; cleared while paused.
        self._run_gates: dict[str, asyncio.Event] = {}
        self._lock = asyncio.Lock()

    def _ensure_gate(self, job_id: str) -> asyncio.Event:
        gate = self._run_gates.get(job_id)
        if gate is None:
            gate = asyncio.Event()
            gate.set()
            self._run_gates[job_id] = gate
        return gate

    async def create(
        self,
        direction: TranslationDirection,
        source_filename: str = "",
    ) -> TranslationJob:
        job = TranslationJob(direction=direction, source_filename=source_filename)
        async with self._lock:
            self._jobs[job.id] = job
            self._subscribers[job.id] = []
            self._ensure_gate(job.id)
        job.add_log(f"Job created for {source_filename or 'pending upload'}.")
        save_job(job)
        await self._publish(job.id, self._snapshot(job))
        return job

    async def get(self, job_id: str) -> TranslationJob | None:
        job = self._jobs.get(job_id)
        if job is not None:
            return job
        # Survive uvicorn --reload / process restart.
        recovered = recover_completed_job(job_id)
        if recovered is not None:
            self._jobs[job_id] = recovered
            self._ensure_gate(job_id)
            return recovered
        return None

    async def list_jobs(self) -> list[TranslationJob]:
        return list(self._jobs.values())

    async def update(self, job: TranslationJob) -> TranslationJob:
        self._jobs[job.id] = job
        save_job(job)
        await self._publish(job.id, self._snapshot(job))
        return job
    async def set_status(self, job_id: str, status: JobStatus) -> TranslationJob | None:
        job = self._jobs.get(job_id)
        if not job:
            return None
        job.status = status
        return await self.update(job)

    async def request_pause(self, job_id: str) -> TranslationJob:
        """Mark the job paused; pipeline stops at the next checkpoint."""
        job = self._jobs.get(job_id)
        if not job:
            raise KeyError(job_id)
        if job.status == JobStatus.PAUSED:
            return job
        if job.status not in PAUSABLE_STATUSES:
            raise ValueError(f"Cannot pause job in status '{job.status.value}'")

        job.resume_status = job.status
        job.status = JobStatus.PAUSED
        self._ensure_gate(job_id).clear()
        await self.update(job)
        await self.log(job_id, "Paused. Will stop at the next safe checkpoint. Click Resume to continue.")
        await self.progress(job_id, job.progress.percent, "paused", "Paused")
        return job

    async def resume(self, job_id: str) -> TranslationJob:
        """Resume a paused job from the next checkpoint."""
        job = self._jobs.get(job_id)
        if not job:
            raise KeyError(job_id)
        if job.status != JobStatus.PAUSED:
            raise ValueError(f"Job is not paused (status '{job.status.value}')")

        restored = job.resume_status or JobStatus.TRANSLATING
        job.status = restored
        job.resume_status = None
        self._ensure_gate(job_id).set()
        await self.progress(
            job_id,
            job.progress.percent,
            restored.value,
            f"Resumed ({restored.value})",
        )
        await self.update(job)
        await self.log(job_id, "Resumed.")
        return job

    async def wait_while_paused(self, job_id: str) -> None:
        """Block the pipeline while the job is paused; no-op if running."""
        gate = self._ensure_gate(job_id)
        if gate.is_set():
            return
        job = self._jobs.get(job_id)
        if job and job.status == JobStatus.PAUSED:
            # Ensure UI shows paused while we wait.
            await self.progress(
                job_id,
                job.progress.percent,
                "paused",
                "Paused — waiting to resume...",
            )
        await gate.wait()

    async def log(self, job_id: str, message: str, level: str = "INFO") -> LogEvent | None:
        job = self._jobs.get(job_id)
        if not job:
            return None
        event = job.add_log(message, level=level)
        logger.log(getattr(__import__("logging"), level, 20), f"[{job_id[:8]}] {message}")
        await self._publish(
            job_id,
            {
                "type": "log",
                "job_id": job_id,
                "event": event.model_dump(mode="json"),
                "progress": job.progress.model_dump(mode="json"),
                "status": job.status.value,
            },
        )
        return event

    async def progress(
        self,
        job_id: str,
        percent: float,
        stage: str,
        message: str = "",
        eta_seconds: float | None = None,
    ) -> JobProgress | None:
        job = self._jobs.get(job_id)
        if not job:
            return None
        progress = job.set_progress(percent, stage, message, eta_seconds)
        await self._publish(
            job_id,
            {
                "type": "progress",
                "job_id": job_id,
                "progress": progress.model_dump(mode="json"),
                "status": job.status.value,
            },
        )
        return progress

    async def subscribe(self, job_id: str) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        async with self._lock:
            if job_id not in self._subscribers:
                self._subscribers[job_id] = []
            self._subscribers[job_id].append(queue)
        job = self._jobs.get(job_id)
        if job:
            await queue.put(self._snapshot(job))
        return queue

    async def unsubscribe(self, job_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        async with self._lock:
            subs = self._subscribers.get(job_id, [])
            if queue in subs:
                subs.remove(queue)

    async def _publish(self, job_id: str, payload: dict[str, Any]) -> None:
        for queue in list(self._subscribers.get(job_id, [])):
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                try:
                    _ = queue.get_nowait()
                    queue.put_nowait(payload)
                except Exception:
                    pass

    @staticmethod
    def _snapshot(job: TranslationJob) -> dict[str, Any]:
        return {
            "type": "snapshot",
            "job_id": job.id,
            "status": job.status.value,
            "progress": job.progress.model_dump(mode="json"),
            "logs": [event.model_dump(mode="json") for event in job.logs[-100:]],
            "page_count": job.page_count,
            "chapter_count": job.chapter_count,
            "output_path": job.output_path,
            "error": job.error,
            "source_filename": job.source_filename,
        }


job_store = JobStore()
