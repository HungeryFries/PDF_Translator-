"""Time estimation helpers for long-running translation jobs."""

from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class ProgressTracker:
    """Track stage timings to estimate remaining work."""

    total_units: float = 100.0
    completed_units: float = 0.0
    started_at: float = field(default_factory=time.monotonic)
    last_update_at: float = field(default_factory=time.monotonic)

    def update(self, completed_units: float) -> None:
        self.completed_units = max(0.0, min(self.total_units, completed_units))
        self.last_update_at = time.monotonic()

    def advance(self, delta: float) -> None:
        self.update(self.completed_units + delta)

    @property
    def percent(self) -> float:
        if self.total_units <= 0:
            return 0.0
        return (self.completed_units / self.total_units) * 100.0

    def eta_seconds(self) -> float | None:
        elapsed = time.monotonic() - self.started_at
        if self.completed_units <= 0 or elapsed <= 0:
            return None
        rate = self.completed_units / elapsed
        remaining = self.total_units - self.completed_units
        if rate <= 0:
            return None
        return remaining / rate

    def format_eta(self) -> str:
        eta = self.eta_seconds()
        if eta is None:
            return "estimating..."
        if eta < 60:
            return f"~{int(eta)}s remaining"
        minutes = int(eta // 60)
        seconds = int(eta % 60)
        return f"~{minutes}m {seconds}s remaining"
