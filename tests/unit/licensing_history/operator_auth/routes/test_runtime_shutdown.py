"""Tests for the operator runtime shutdown order, idempotence, and failure logging.

The runtime stops the expiry sweep before it ends sessions, and it always releases the job
executor. Each test uses fake services and a short real sweep thread, so no Mist call runs.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any

import pytest

from src.interfaces.portals.licensing_comparison.export.operator_access.operator_routes import OperatorPortalRuntime
from src.mist.access.auth.operator.sessions.expiry_maintenance import (
    MIN_SWEEP_INTERVAL_SECONDS,
    SessionExpiryMaintenance,
)
from src.mist.access.auth.operator.sessions.session_store import OperatorCleanupError


class RecordingJobs:
    """Stand-in job registry that counts executor releases."""

    def __init__(self) -> None:
        """Start with no release recorded."""
        self.closed_count = 0  # Times the executor was released

    def close(self) -> None:
        """Record one executor release."""
        self.closed_count += 1  # Shutdown is expected to call this once


class RecordingService:
    """Stand-in session service that records the sweep state at each close."""

    def __init__(self, maintenance: SessionExpiryMaintenance | None, error: BaseException | None = None) -> None:
        """Keep the sweep to observe and the error to raise, if any."""
        self._maintenance = maintenance  # Sweep whose thread state is checked at close time
        self._error = error  # Optional failure raised by close_all
        self.close_all_count = 0  # Times sessions were ended
        self.sweep_running_at_close: list[bool] = []  # Sweep state seen by each close_all

    def close_all(self) -> int:
        """Record the sweep state, then raise the configured error, if any."""
        self.close_all_count += 1  # One more shutdown
        running = self._maintenance.is_running if self._maintenance is not None else False
        self.sweep_running_at_close.append(running)  # Must be False: the sweep stops first
        if self._error is not None:  # Simulated failure
            raise self._error  # Propagates unless the runtime handles it
        return 0  # No sessions were live


def _runtime(
    service: RecordingService, jobs: RecordingJobs, maintenance: SessionExpiryMaintenance | None
) -> OperatorPortalRuntime:
    """Build an operator-mode runtime around the fake service and job registry."""
    bridge = SimpleNamespace(service=service, jobs=jobs)  # Duck-typed bridge, the runtime reads two attributes
    return OperatorPortalRuntime(settings=object(), bridge=bridge, maintenance=maintenance)  # type: ignore[arg-type]


def test_close_stops_the_sweep_before_ending_sessions() -> None:
    """The sweep thread is gone when sessions are ended, so no expiry can race shutdown."""
    maintenance = SessionExpiryMaintenance(lambda: 0, interval_seconds=MIN_SWEEP_INTERVAL_SECONDS)
    maintenance.start()  # A live sweep thread before shutdown
    service = RecordingService(maintenance)  # Observes the sweep at close time
    jobs = RecordingJobs()  # Observes the executor release
    _runtime(service, jobs, maintenance).close()  # Shutdown
    assert service.sweep_running_at_close == [False]  # The sweep was already stopped
    assert maintenance.is_running is False  # No thread leaked
    assert jobs.closed_count == 1  # Executor released once


def test_repeated_close_does_nothing_the_second_time() -> None:
    """atexit and an explicit caller can both close the runtime, and the work runs once."""
    maintenance = SessionExpiryMaintenance(lambda: 0, interval_seconds=MIN_SWEEP_INTERVAL_SECONDS)
    maintenance.start()  # Live sweep
    service = RecordingService(maintenance)  # Counts shutdowns
    jobs = RecordingJobs()  # Counts releases
    runtime = _runtime(service, jobs, maintenance)  # One runtime
    runtime.close()  # First shutdown
    runtime.close()  # Second shutdown
    assert service.close_all_count == 1  # Sessions ended once
    assert jobs.closed_count == 1  # Executor released once


def test_job_executor_is_released_even_when_session_shutdown_raises() -> None:
    """An unexpected failure from close_all still releases the job executor, and it propagates."""
    service = RecordingService(None, error=RuntimeError("unexpected shutdown failure"))  # Unexpected error
    jobs = RecordingJobs()  # Must still be released
    runtime = _runtime(service, jobs, None)  # No sweep in this case
    with pytest.raises(RuntimeError):  # Not hidden as success
        runtime.close()
    assert jobs.closed_count == 1  # try/finally kept the release
    assert runtime.closed is True  # A later close does not repeat the work


def test_session_cleanup_failure_is_logged_and_the_executor_is_still_released(caplog: pytest.LogCaptureFixture) -> None:
    """A cleanup failure at shutdown is logged explicitly, and the job executor is still released."""
    service = RecordingService(None, error=OperatorCleanupError("operator session cleanup failed: private_directory"))
    jobs = RecordingJobs()  # Must still be released
    with caplog.at_level(logging.ERROR):  # Capture the explicit log line
        _runtime(service, jobs, None).close()  # Does not raise, the failure is logged
    assert "cleanup failed during shutdown" in caplog.text  # Explicit log
    assert jobs.closed_count == 1  # Released despite the cleanup failure


def test_close_in_shared_mode_without_services_is_a_noop() -> None:
    """Shared mode has no bridge and no sweep, so close only marks the runtime closed."""
    runtime = OperatorPortalRuntime(settings=object(), bridge=None)  # type: ignore[arg-type]
    runtime.close()  # Nothing to stop or release
    assert runtime.closed is True  # Marked once


def test_maintenance_field_defaults_to_none_and_close_tolerates_it() -> None:
    """A runtime with services but no sweep still closes cleanly, so the sweep is optional."""
    service = RecordingService(None)  # No sweep
    jobs = RecordingJobs()  # Released once
    runtime: Any = _runtime(service, jobs, None)  # Operator mode without a sweep
    assert runtime.maintenance is None  # Default
    runtime.close()  # Clean shutdown
    assert jobs.closed_count == 1  # Released
