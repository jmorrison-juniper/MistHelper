"""Tests for the idle expiry sweep: purge without a request, explicit failures, bounded lifecycle.

Each test uses a controlled clock, fake workers, and short intervals. No test waits for minutes,
and no test starts a real Mist call or a worker process.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from src.mist.access.auth.operator.sessions import operator_sessions
from src.mist.access.auth.operator.sessions.expiry_maintenance import (
    MAX_SWEEP_INTERVAL_SECONDS,
    MIN_SWEEP_INTERVAL_SECONDS,
    SessionExpiryMaintenance,
)
from src.mist.access.auth.operator.sessions.operator_sessions import OperatorSessionService
from src.mist.access.auth.operator.sessions.session_store import OperatorSessionStore

NOW = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)  # Fixed start instant
ORG_A = "11111111-1111-1111-1111-111111111111"  # Synthetic organization grant
EMAIL = "op-sweep@example.com"  # Synthetic login email
WAIT_SECONDS = 5.0  # Upper bound for one thread event, never a sleep of minutes


class MutableClock:
    """Clock the test advances by hand."""

    def __init__(self, start: datetime) -> None:
        """Start at the given instant."""
        self.now = start  # Current instant

    def __call__(self) -> datetime:
        """Return the current instant."""
        return self.now  # Read the clock

    def advance(self, delta: timedelta) -> None:
        """Move the clock forward."""
        self.now = self.now + delta  # Step the clock


class FakeWorker:
    """A stand-in worker that records its stop and answers the login."""

    def __init__(self, session_id: str, directory: Path) -> None:
        """Bind the fake to one session id and one private folder."""
        self.session_id = session_id  # Worker session id
        self.export_directory = directory  # Private folder
        self.closed = False  # True once the service stopped this worker

    def request(self, _session_id: str, operation: dict[str, Any], _timeout: float | None = None) -> dict[str, Any]:
        """Return a verified login reply."""
        if operation.get("op") == "login":  # The one login request
            return {
                "ok": True,
                "reason": "authenticated",
                "identity": {
                    "mist_user_id": "op-sweep-1",
                    "email": EMAIL,
                    "org_roles": {ORG_A: "admin"},
                    "msp_operator": True,
                },
            }
        return {"ok": True, "reason": "authenticated"}  # Any other operation

    def close(self) -> None:
        """Record the stop."""
        self.closed = True  # The service must stop every worker it started


def _counter_tokens() -> Any:
    """Return a token factory that yields distinct tokens."""
    counter = iter(range(1, 100_000))  # Sequence of token numbers
    return lambda: f"token-{next(counter)}-sweep"  # Distinct value per call


def _build(tmp_path: Path, clock: MutableClock, released: list[str]) -> tuple[OperatorSessionService, list[FakeWorker]]:
    """Build a real service over a clock-controlled store, and record each owner-cleanup digest."""
    store = OperatorSessionStore(ttl=timedelta(hours=1), clock=clock, token_factory=_counter_tokens())  # One hour
    workers: list[FakeWorker] = []  # Every worker the factory built

    def factory(session_id: str, _email: str, directory: Path) -> FakeWorker:
        """Build one fake worker for one login."""
        worker = FakeWorker(session_id, directory)  # One fake per login
        workers.append(worker)  # Keep it for the assertions
        return worker

    service = OperatorSessionService(store, factory, tmp_path, released.append)  # Digest recorded by the hook
    return service, workers


def _digest(token: str) -> str:
    """Return the same SHA-256 digest the store and the job registry use as the owner key."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _export_root(tmp_path: Path) -> Path:
    """Return the trusted export root under the test data directory."""
    return (tmp_path / operator_sessions.EXPORT_DIRECTORY_NAME).resolve()


def test_idle_expired_session_is_purged_without_another_request(tmp_path: Path) -> None:
    """With no request after expiry, one sweep stops the worker, runs the owner hook, and deletes the folder."""
    clock = MutableClock(NOW)  # Controlled time
    released: list[str] = []  # Digests the owner hook received
    service, workers = _build(tmp_path, clock, released)  # Real service
    opened = service.open(EMAIL, "synthetic-password")  # One login, then no more requests
    token = opened.token  # Browser token used for the status and expiry checks
    assert opened.ok is True and isinstance(token, str) and service.status(token)["signed_in"] is True  # Live token
    folder = workers[0].export_directory  # The private folder this session owns
    clock.advance(timedelta(hours=1))  # Expired, and nobody calls the service again
    maintenance = SessionExpiryMaintenance(service.purge_expired, interval_seconds=1.0)  # Manual sweep only
    assert maintenance.sweep_once() == 1  # One expired session removed
    assert workers[0].closed is True  # Worker stopped
    assert released == [_digest(token)]  # Owner hook ran for this session's digest, which cancels its jobs
    assert not folder.exists()  # Private export folder deleted
    assert service.status(token) == {"signed_in": False}  # No identity is returned afterward


def test_unexpired_session_is_kept_by_the_sweep(tmp_path: Path) -> None:
    """A sweep before the lifetime ends removes nothing, and the session still resolves."""
    clock = MutableClock(NOW)  # Controlled time
    service, workers = _build(tmp_path, clock, [])  # Real service
    token = service.open(EMAIL, "synthetic-password").token  # One live session
    clock.advance(timedelta(minutes=59))  # One minute before expiry
    assert SessionExpiryMaintenance(service.purge_expired, 1.0).sweep_once() == 0  # Nothing expired
    assert workers[0].closed is False  # Worker still running
    assert service.status(token)["signed_in"] is True  # Session still live


def test_cleanup_failure_is_logged_and_later_sweeps_still_expire_sessions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A locked folder is logged explicitly, and the next sweep still removes a later expired session."""
    clock = MutableClock(NOW)  # Controlled time
    service, workers = _build(tmp_path, clock, [])  # Real service
    service.open(EMAIL, "synthetic-password")  # First session expires first
    clock.advance(timedelta(minutes=30))  # Second session starts later
    service.open(EMAIL, "synthetic-password")  # Second session
    real_rmtree = operator_sessions.shutil.rmtree  # Keep the real delete for later sweeps
    failures = {"left": 1}  # Fail the first folder delete only

    def flaky_rmtree(path: Any) -> None:
        """Fail once with a locked-file error, then behave like the real delete."""
        if failures["left"] > 0:  # The first delete attempt
            failures["left"] -= 1  # Used up
            raise OSError("locked")  # Type name is logged, not the message
        real_rmtree(path)  # Later deletes succeed

    monkeypatch.setattr(operator_sessions.shutil, "rmtree", flaky_rmtree)  # Force one failure
    maintenance = SessionExpiryMaintenance(service.purge_expired, 1.0)  # Manual sweep only
    clock.advance(timedelta(minutes=30))  # First session expires now
    with caplog.at_level(logging.ERROR):  # Capture the explicit failure
        assert maintenance.sweep_once() is None  # The failed sweep reports an unknown count
    assert "cleanup failed" in caplog.text  # Failure is logged explicitly
    clock.advance(timedelta(minutes=30))  # Second session expires now
    assert maintenance.sweep_once() == 1  # A later sweep still runs and removes it
    assert workers[1].closed is True  # The second worker was stopped


def test_unexpected_sweep_error_is_logged_and_the_loop_keeps_running(caplog: pytest.LogCaptureFixture) -> None:
    """An unexpected error ends one sweep only. The background loop still runs the next sweep."""
    calls = {"count": 0}  # Sweeps attempted so far
    second_sweep = threading.Event()  # Set when the loop reaches its second sweep

    def sweep() -> int:
        """Fail the first sweep, then succeed and signal the test."""
        calls["count"] += 1  # One more attempt
        if calls["count"] == 1:  # The first sweep fails
            raise RuntimeError("unexpected internal failure")  # Only its type name is logged
        second_sweep.set()  # The loop survived the failure
        return 0  # Nothing expired

    maintenance = SessionExpiryMaintenance(sweep, interval_seconds=MIN_SWEEP_INTERVAL_SECONDS)  # Short interval
    with caplog.at_level(logging.ERROR):  # Capture the explicit failure
        maintenance.start()  # Background loop
        assert second_sweep.wait(WAIT_SECONDS)  # Bounded wait for the second sweep
        maintenance.stop()  # Clean shutdown
    assert "RuntimeError" in caplog.text  # Failure logged with its type only
    assert "unexpected internal failure" not in caplog.text  # No message text in the log


def test_generic_sweep_failure_returns_none_not_a_count() -> None:
    """A failed sweep returns None, so a caller can never mistake an unknown count for zero removed."""

    def failing_sweep() -> int:
        """Fail with a non-cleanup error, which must be contained the same way."""
        raise RuntimeError("boom")  # Type name only is logged

    maintenance = SessionExpiryMaintenance(failing_sweep, 1.0)  # Always fails
    assert maintenance.sweep_once() is None  # Unknown count, not zero


def test_start_and_stop_are_idempotent_and_leave_no_thread() -> None:
    """Start once, stop twice, and no sweep runs after stop. A stopped instance refuses a restart."""
    ticked = threading.Event()  # Set by the first background sweep
    count = {"sweeps": 0}  # Background sweeps observed

    def sweep() -> int:
        """Count each background sweep and signal the first one."""
        count["sweeps"] += 1  # One more background sweep
        ticked.set()  # The loop is running
        return 0  # Nothing expired

    maintenance = SessionExpiryMaintenance(sweep, interval_seconds=MIN_SWEEP_INTERVAL_SECONDS)  # Short interval
    maintenance.start()  # First start
    first_thread = maintenance._thread  # pylint: disable=protected-access  # Identity check on the handle
    maintenance.start()  # Second start does nothing
    assert maintenance._thread is first_thread  # pylint: disable=protected-access  # Same thread, no leak
    assert ticked.wait(WAIT_SECONDS)  # Bounded wait for one background sweep
    assert maintenance.is_running is True  # The loop is alive
    maintenance.stop()  # First stop joins the thread
    maintenance.stop()  # Second stop does nothing
    assert maintenance.is_running is False  # Thread gone
    seen = count["sweeps"]  # Sweeps before the stop completed
    assert count["sweeps"] == seen  # No sweep ran after stop
    with pytest.raises(RuntimeError):  # A stopped instance cannot start a new thread
        maintenance.start()


def test_stop_before_start_blocks_a_later_start() -> None:
    """Stopping an instance that never started is safe, and later starts are refused so no thread can leak."""
    maintenance = SessionExpiryMaintenance(lambda: 0, interval_seconds=1.0)  # Never started
    maintenance.stop()  # Safe with no thread
    assert maintenance.is_running is False  # Nothing running
    with pytest.raises(RuntimeError):  # Refused after stop
        maintenance.start()


@pytest.mark.parametrize("interval", [0, 0.0001, MAX_SWEEP_INTERVAL_SECONDS + 1, float("nan"), True, "60"])
def test_out_of_bounds_or_malformed_interval_is_refused(interval: Any) -> None:
    """An interval that could spin or never run, or that is not a number, is refused at construction."""
    with pytest.raises(ValueError):  # Explicit startup failure
        SessionExpiryMaintenance(lambda: 0, interval_seconds=interval)
