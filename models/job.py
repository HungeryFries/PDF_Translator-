"""Job lifecycle models for translation workflows."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


class TranslationDirection(str, Enum):
    EN_TO_ZH = "en_to_zh"
    ZH_TO_EN = "zh_to_en"


class JobStatus(str, Enum):
    PENDING = "pending"
    UPLOADING = "uploading"
    EXTRACTING = "extracting"
    DETECTING_CHAPTERS = "detecting_chapters"
    TRANSLATING = "translating"
    REBUILDING = "rebuilding"
    SAVING = "saving"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


# Stages where pause is allowed (takes effect at the next safe checkpoint).
PAUSABLE_STATUSES = frozenset(
    {
        JobStatus.EXTRACTING,
        JobStatus.DETECTING_CHAPTERS,
        JobStatus.TRANSLATING,
        JobStatus.REBUILDING,
    }
)


class LogEvent(BaseModel):
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    level: str = "INFO"
    message: str


class JobProgress(BaseModel):
    percent: float = 0.0
    stage: str = "idle"
    message: str = ""
    eta_seconds: float | None = None


class TranslationJob(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    status: JobStatus = JobStatus.PENDING
    direction: TranslationDirection = TranslationDirection.EN_TO_ZH
    source_filename: str = ""
    source_path: str = ""
    output_path: str | None = None
    page_count: int = 0
    chapter_count: int = 0
    progress: JobProgress = Field(default_factory=JobProgress)
    logs: list[LogEvent] = Field(default_factory=list)
    error: str | None = None
    # Status to restore when resuming from PAUSED
    resume_status: JobStatus | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    def add_log(self, message: str, level: str = "INFO") -> LogEvent:
        event = LogEvent(level=level, message=message)
        self.logs.append(event)
        self.updated_at = datetime.now(timezone.utc)
        return event

    def set_progress(
        self,
        percent: float,
        stage: str,
        message: str = "",
        eta_seconds: float | None = None,
    ) -> JobProgress:
        self.progress = JobProgress(
            percent=max(0.0, min(100.0, percent)),
            stage=stage,
            message=message or stage,
            eta_seconds=eta_seconds,
        )
        self.updated_at = datetime.now(timezone.utc)
        return self.progress
