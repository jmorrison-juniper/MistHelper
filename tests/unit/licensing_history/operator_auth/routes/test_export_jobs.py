"""Verify bounded background work and owner-only licensing job results."""

from threading import Event

import pytest

from src.interfaces.portals.licensing_comparison.export.operator_access.jobs.records import ExportTaskResult
from src.interfaces.portals.licensing_comparison.export.operator_access.jobs.registry import OperatorExportJobs


def test_export_submission_does_not_wait_and_hides_other_owners() -> None:
    """Keep HTTP requests free while preventing cross-browser status access."""
    jobs = OperatorExportJobs()
    release = Event()
    try:
        submitted, error = jobs.submit(
            "owner-a", 51, lambda: (release.wait(5), ExportTaskResult({"files": [{"filename": "owned.json"}]}, 200))[1]
        )
        assert error is None
        assert isinstance(submitted, dict)
        assert submitted["status"] == "queued"
        assert len(submitted["job_id"]) == 32
        identifier = submitted["job_id"]
        assert jobs.get("owner-b", identifier) is None
        assert jobs.get("owner-a", identifier)["status"] in ("queued", "running")
        repeated, reason = jobs.submit("owner-a", 51, lambda: ExportTaskResult({}, 200))
        assert repeated is None
        assert reason == "job_in_progress"
    finally:
        release.set()
        jobs.close()
    result = jobs.get("owner-a", identifier)
    assert result["status"] == "complete"
    assert result["organization_count"] == 51
    assert "owner" not in result


@pytest.mark.parametrize("status", [400, 503])
@pytest.mark.parametrize("reason", ["timeout", "synthetic-secret-marker", {"unexpected": "shape"}])
def test_failed_job_never_publishes_files(status: int, reason: object) -> None:
    """Discard download metadata when validation or a worker request fails."""
    jobs = OperatorExportJobs()
    submitted, error = jobs.submit(
        "owner-a", 1, lambda: ExportTaskResult({"reason": reason, "files": [{"filename": "partial.json"}]}, status)
    )
    jobs.close()
    assert error is None
    result = jobs.get("owner-a", submitted["job_id"])
    assert result["status"] == "failed"
    assert result["files"] == []
    assert result["reason"] == ("timeout" if reason == "timeout" else "export_incomplete")


def test_worker_exception_text_never_enters_status_or_logs(caplog: pytest.LogCaptureFixture) -> None:
    """Keep a worker's exception payload outside the browser and the log."""
    jobs = OperatorExportJobs()

    def failed_worker() -> ExportTaskResult:
        """Model a failing worker without a real SDK connection."""
        raise RuntimeError("synthetic-secret-marker")

    submitted, error = jobs.submit("owner-a", 1, failed_worker)
    jobs.close()
    assert error is None
    result = jobs.get("owner-a", submitted["job_id"])
    assert result["reason"] == "worker_unavailable"
    assert "synthetic-secret-marker" not in str(result)
    assert "synthetic-secret-marker" not in caplog.text


def test_logout_cancellation_hides_completed_downloads() -> None:
    """End file visibility even when the worker finished just before logout."""
    jobs = OperatorExportJobs()
    submitted, error = jobs.submit("owner-a", 1, lambda: ExportTaskResult({"files": [{"filename": "owned.json"}]}, 200))
    jobs.close()
    jobs.cancel("owner-a")
    assert error is None
    result = jobs.get("owner-a", submitted["job_id"])
    assert result is None


def test_global_capacity_rejects_work_before_the_queue_grows() -> None:
    """Bound pending work across all browsers, not only running threads."""
    jobs = OperatorExportJobs()
    release = Event()
    try:
        for number in range(10):
            submitted, error = jobs.submit(
                f"owner-{number}", 1, lambda: (release.wait(5), ExportTaskResult({"files": []}, 500))[1]
            )
            assert isinstance(submitted, dict)
            assert submitted["status"] == "queued"
            assert jobs.get(f"owner-{number}", submitted["job_id"])["organization_count"] == 1
            assert error is None
        submitted, error = jobs.submit("another-owner", 1, lambda: ExportTaskResult({}, 200))
        assert submitted is None
        assert error == "export_capacity"
    finally:
        release.set()
        jobs.close()
