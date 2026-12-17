"""Schedule export tasks with bounded capacity and owner-only status reads."""

from __future__ import annotations

import logging
import secrets
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from functools import partial
from threading import RLock
from typing import Any

from src.interfaces.portals.licensing_comparison.export.operator_access.jobs.records import (
    ExportJob,
    ExportTaskResult,
    JobTimes,
)

logger = logging.getLogger(__name__)


class JobRetention:
    """Remove only expired job metadata, never shared files."""

    @staticmethod
    def prune(jobs: dict[str, ExportJob]) -> None:
        """Bound completed status records to the documented retention window."""
        cutoff = datetime.now(UTC) - timedelta(seconds=900)
        expired = [
            identifier
            for identifier, job in jobs.items()
            if job.times.finished_at is not None and job.times.finished_at < cutoff
        ]
        for identifier in expired:
            del jobs[identifier]


class JobExecution:
    """Convert worker completion into safe, credential-free job states."""

    @staticmethod
    def run(job: ExportJob, operation: Callable[[], ExportTaskResult]) -> ExportTaskResult:
        """Start the worker operation outside the HTTP request thread."""
        job.times.started_at = datetime.now(UTC)
        logger.info("Starting a browser-owned licensing export job.")
        return operation()

    @staticmethod
    def finished(job: ExportJob, future: Future[ExportTaskResult]) -> None:
        """Record completion without logging worker exception text."""
        job.times.finished_at = datetime.now(UTC)
        if not future.cancelled() and future.exception() is not None:
            logger.error("A licensing export job ended with a worker exception.")
        logger.debug("Ended a licensing export job.")

    @classmethod
    def present(cls, job: ExportJob) -> dict[str, Any]:
        """Return status metadata without exposing the owner's digest."""
        status, result = cls._outcome(job)
        return {
            **result,
            "job_id": job.identifier,
            "status": status,
            "organization_count": job.organization_count,
            "created_at": job.times.created_at.isoformat(),
            "finished_at": job.times.finished_at.isoformat() if job.times.finished_at else None,
        }

    @staticmethod
    def _outcome(job: ExportJob) -> tuple[str, dict[str, Any]]:
        """Never publish files from failed, cancelled, or unfinished work."""
        future = job.future
        if future is None:
            return "queued", {"files": []}
        if job.times.cancelled_at is not None or future.cancelled():
            return "cancelled", {"reason": "job_cancelled", "files": []}
        if not future.done():
            return ("running" if future.running() else "queued"), {"files": []}
        if future.exception() is not None:
            return "failed", {"reason": "worker_unavailable", "files": []}
        result = future.result()
        if not 200 <= result.status < 300:
            return "failed", {"reason": JobExecution._failed_reason(result.body), "files": []}
        if not isinstance(result.body.get("files"), list) or not result.body["files"]:
            logger.error("A licensing export job returned no valid file list.")
            return "failed", {"reason": "export_incomplete", "files": []}
        return "complete", {"files": result.body["files"], "reason": None}

    @staticmethod
    def _failed_reason(body: dict[str, Any]) -> str:
        """Return a fixed failure code without copying worker-provided text."""
        reason = body.get("reason")
        allowed = (
            "export_incomplete",
            "handoff_too_large",
            "upstream_error",
            "worker_unavailable",
            "timeout",
            "job_deadline_exceeded",
            "job_cancelled",
        )
        return reason if isinstance(reason, str) and reason in allowed else "export_incomplete"


class OperatorExportJobs:
    """Keep at most ten active jobs and one active job per browser session."""

    def __init__(self) -> None:
        """Use two background threads without an unbounded submission queue."""
        self._jobs: dict[str, ExportJob] = {}
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="licensing-export")
        self._lock = RLock()

    def submit(
        self, owner: str, organization_count: int, operation: Callable[[], ExportTaskResult]
    ) -> tuple[dict[str, Any] | None, str | None]:
        """Reserve capacity before the executor receives a task."""
        with self._lock:
            JobRetention.prune(self._jobs)
            active = [job for job in self._jobs.values() if job.future is not None and not job.future.done()]
            if any(job.owner == owner for job in active):
                return None, "job_in_progress"
            if len(active) >= 10 or len(self._jobs) >= 100:
                logger.warning("The licensing export job capacity is full.")
                return None, "export_capacity"
            job = ExportJob(secrets.token_hex(16), owner, organization_count, JobTimes(datetime.now(UTC)))
            self._jobs[job.identifier] = job
            job.future = self._executor.submit(JobExecution.run, job, operation)
            job.future.add_done_callback(partial(JobExecution.finished, job))
            return {"job_id": job.identifier, "status": "queued"}, None

    def get(self, owner: str, identifier: str) -> dict[str, Any] | None:
        """Return no existence hint for another browser's job identifier."""
        with self._lock:
            JobRetention.prune(self._jobs)
            job = self._jobs.get(identifier)
            return JobExecution.present(job) if job is not None and job.owner == owner else None

    def cancel(self, owner: str) -> None:
        """Cancel queued tasks and hide every result for an ended session."""
        logger.info("Cancelling export jobs for an ended operator session.")
        with self._lock:
            for job in list(self._jobs.values()):
                if job.owner == owner:
                    if job.future is not None and job.future.done():
                        del self._jobs[job.identifier]
                        continue
                    job.times.cancelled_at = datetime.now(UTC)
                    if job.future is not None:
                        job.future.cancel()
        logger.debug("Cancelled the licensing export jobs for an ended session.")

    def close(self) -> None:
        """Release executor threads after the owning application stops its workers."""
        self._executor.shutdown(wait=True, cancel_futures=True)
