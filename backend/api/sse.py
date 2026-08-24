"""Server-Sent Events helpers for job progress streaming."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from backend.jobs import job_store


async def event_stream(job_id: str) -> AsyncIterator[str]:
    """Yield SSE-formatted messages for a job until it completes or fails."""
    queue = await job_store.subscribe(job_id)
    try:
        while True:
            try:
                payload: dict[str, Any] = await asyncio.wait_for(queue.get(), timeout=15.0)
            except asyncio.TimeoutError:
                yield "event: ping\ndata: {}\n\n"
                job = await job_store.get(job_id)
                if job and job.status.value in {"completed", "failed", "cancelled"}:
                    break
                continue

            yield f"event: {payload.get('type', 'message')}\ndata: {json.dumps(payload)}\n\n"

            status = payload.get("status")
            # Keep the stream open while paused — only terminal states close it.
            if status in {"completed", "failed", "cancelled"} and payload.get("type") in {
                "snapshot",
                "progress",
                "log",
            }:
                job = await job_store.get(job_id)
                if job and job.status.value in {"completed", "failed", "cancelled"}:
                    await asyncio.sleep(0.05)
                    break
    finally:
        await job_store.unsubscribe(job_id, queue)
