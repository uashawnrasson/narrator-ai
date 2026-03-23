"""Dashboard data models."""

from __future__ import annotations

import enum
from dataclasses import dataclass, field


class RunStatus(enum.Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class RunLog:
    timestamp: str
    message: str
    level: str = "info"


@dataclass
class Run:
    id: str
    status: RunStatus
    started_at: str
    files: list[str] = field(default_factory=list)
    completed_at: str | None = None
    logs: list[RunLog] = field(default_factory=list)
    results: list[dict] = field(default_factory=list)
