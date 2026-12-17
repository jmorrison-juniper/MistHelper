"""Verify cancellation races and bounded retention without a real SDK process."""

from concurrent.futures import Future
from datetime import UTC, datetime, timedelta
from threading import Event
from types import SimpleNamespace

import pytest

from src.interfaces.portals.licensing_comparison.export.operator_access.jobs import registry
from src.interfaces.portals.licensing_comparison.export.operator_access.jobs.records import ExportTaskResult
from src.interfaces.portals.licensing_comparison.export.operator_access.jobs.registry import OperatorExportJobs


def test_running_job_stays_cancelled_after_late_worker_completion() -> None:
    """Prevent a result arriving after logout from restoring download visibility."""
    jobs = OperatorExportJobs()
    entered, release = Event(), Event()

    def operation() -> ExportTaskResult:
        """Hold an active task until the test ends its owner session."""
        entered.set()
        release.wait(5)
        return ExportTaskResult({"files": [{"filename": "late.json"}]}, 200)

    try:
        submitted, error = jobs.submit("owner-a", 1, operation)
        assert error is None
        assert entered.wait(5)
        jobs.cancel("owner-a")
        result = jobs.get("owner-a", submitted["job_id"])
        assert result["status"] == "cancelled"
        assert result["files"] == []
    finally:
        release.set()
        jobs.close()
    result = jobs.get("owner-a", submitted["job_id"])
    assert result["status"] == "cancelled"
    assert result["files"] == []


def test_finished_metadata_expires_without_another_submission(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove stale status records when browsers poll an old identifier."""
    jobs = OperatorExportJobs()
    submitted, error = jobs.submit("owner-a", 1, lambda: ExportTaskResult({"files": [{"filename": "old.json"}]}, 200))
    jobs.close()
    assert error is None
    assert jobs.get("owner-a", submitted["job_id"])["status"] == "complete"
    later = datetime.now(UTC) + timedelta(seconds=901)
    monkeypatch.setattr(registry, "datetime", SimpleNamespace(now=lambda _zone: later))
    assert jobs.get("owner-a", submitted["job_id"]) is None


@pytest.mark.parametrize("files", [None, [], "not-a-list"])
def test_success_without_files_is_an_explicit_failure(files: object) -> None:
    """Reject a success-shaped worker result that cannot provide a download."""
    jobs = OperatorExportJobs()
    submitted, error = jobs.submit("owner-a", 1, lambda: ExportTaskResult({"files": files}, 200))
    jobs.close()
    assert error is None
    result = jobs.get("owner-a", submitted["job_id"])
    assert result["status"] == "failed"
    assert result["reason"] == "export_incomplete"
    assert result["files"] == []


@pytest.mark.parametrize("status", [200, 503])
def test_terminal_job_releases_its_owner_for_another_export(monkeypatch: pytest.MonkeyPatch, status: int) -> None:
    """Success and failure both release owner capacity without requiring logout."""
    jobs = OperatorExportJobs()
    completed: Future[ExportTaskResult] = Future()
    pending: Future[ExportTaskResult] = Future()
    monkeypatch.setattr(jobs._executor, "submit", lambda *_arguments: completed)
    try:
        first, error = jobs.submit("owner-a", 1, lambda: ExportTaskResult({}, 200))
        assert error is None
        completed.set_result(ExportTaskResult({"files": [{"filename": "owned.json"}]}, status))
        assert jobs.get("owner-a", first["job_id"])["status"] == ("complete" if status == 200 else "failed")
        monkeypatch.setattr(jobs._executor, "submit", lambda *_arguments: pending)
        following, error = jobs.submit("owner-a", 1, lambda: ExportTaskResult({}, 200))
        assert error is None
        assert following is not None and following["job_id"] != first["job_id"]
    finally:
        pending.cancel()
        jobs.close()
