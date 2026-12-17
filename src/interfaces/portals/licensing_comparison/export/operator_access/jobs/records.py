"""Keep export job ownership separate from browser response data."""

from __future__ import annotations

from concurrent.futures import Future
from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True, slots=True)
class ExportTaskResult:
    """Keep the worker's sanitized result and HTTP status together."""

    body: dict[str, Any]
    status: int


@dataclass(slots=True)
class JobTimes:
    """Record UTC job transitions without storing credentials."""

    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    cancelled_at: datetime | None = None


@dataclass(slots=True)
class ExportJob:
    """Bind one bounded task to an opaque browser-session digest."""

    identifier: str
    owner: str
    organization_count: int
    times: JobTimes
    future: Future[ExportTaskResult] | None = None
