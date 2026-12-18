"""Synthetic tests for a challenge whose worker or folder cannot be released.

A failed release after the code step returns a retry handle, keeps the challenge slot counted, and
never authenticates. A retry, a repeated release, or an expiry sweep finishes the release. No Mist
call, worker process, or network is used.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from src.mist.access.auth.operator.sessions.operator_sessions import REASON_CLEANUP_FAILED
from src.mist.access.auth.operator.sessions.session_store import OPERATOR_SESSIONS_MAX, OperatorCleanupError
from tests.unit.mist_access_auth_operator.sessions.test_session_capacity_and_cleanup import FakeWorker, _make_service
from tests.unit.mist_access_auth_operator.sessions.test_unbound_worker_retention import _count_free_slots

SYNTHETIC_CODE = "123456"  # Fake one-time code, never a real credential
REFUSED_CODE_REPLY: dict[str, Any] = {"ok": False, "reason": "worker_unavailable"}  # Ends the challenge


def _challenge_then_refuse_code(
    _self: FakeWorker, _session_id: str, operation: dict[str, Any], _timeout_seconds: Any = None
) -> dict[str, Any]:
    """Open a second-factor challenge on the password step, and end it on the code step."""
    if operation["op"] == "login":  # The password step asks for a code
        return {"ok": False, "reason": "mfa_required"}  # Challenge open, no session
    return dict(REFUSED_CODE_REPLY)  # The code step ends the challenge with a fixed reason


def _crash_on_password(
    _self: FakeWorker, _session_id: str, _operation: dict[str, Any], _timeout_seconds: Any = None
) -> dict[str, Any]:
    """Simulate a worker that crashes during the password step, so no reply comes back."""
    raise RuntimeError("synthetic worker crash")  # Type only is logged, no detail reaches the reply


def _fail_removal_times(service: Any, monkeypatch: pytest.MonkeyPatch, failures: int) -> None:
    """Make the next folder removals fail, then remove folders as usual under the trusted root."""
    real_remove: Callable[[Path | None], None] = service._remove_directory  # The real removal, used after failures
    remaining = {"left": failures}  # Failures still to raise

    def flaky_remove(directory: Path | None) -> None:
        """Raise while failures remain, then delegate to the real removal."""
        if remaining["left"] > 0:  # The folder cannot be removed yet
            remaining["left"] -= 1  # One failure is used up
            raise OperatorCleanupError("synthetic folder removal failure")  # Type only is logged
        real_remove(directory)  # Normal removal under the trusted root

    monkeypatch.setattr(service, "_remove_directory", flaky_remove)  # Only this service is affected


def _fail_worker_stop_times(monkeypatch: pytest.MonkeyPatch, failures: int) -> None:
    """Make the next worker stops fail, then stop workers as usual."""
    real_close = FakeWorker.close  # The worker's own stop, used after failures
    remaining = {"left": failures}  # Failures still to raise

    def flaky_close(self: FakeWorker) -> None:
        """Raise while failures remain, then stop the worker as usual."""
        if remaining["left"] > 0:  # The worker cannot be stopped yet
            remaining["left"] -= 1  # One failure is used up
            raise OperatorCleanupError("synthetic worker stop failure")  # Type only is logged
        real_close(self)  # Normal stop

    monkeypatch.setattr(FakeWorker, "close", flaky_close)  # Affects every worker in this test


def test_a_failed_folder_removal_after_a_refused_code_returns_a_handle_and_keeps_the_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The code step ends the challenge, but its folder stays. The handle keeps the slot until a retry."""
    monkeypatch.setattr(FakeWorker, "request", _challenge_then_refuse_code)  # Challenge, then refused code
    service, store, workers, _lock = _make_service(tmp_path)  # Real store, fake workers
    _fail_removal_times(service, monkeypatch, 1)  # The first folder removal fails
    step = service.begin_sign_in("op@example.com", "synthetic-password")  # Open the challenge
    assert step.challenge is not None and step.challenge.client is workers[0]  # Challenge holds this worker
    opened = service.complete_sign_in(step.challenge, SYNTHETIC_CODE)  # The code step ends the challenge
    assert opened.ok is False and opened.token is None  # No session is handed out
    assert opened.reason == REASON_CLEANUP_FAILED  # The kept release is reported explicitly
    assert opened.retry_token is not None and len(opened.retry_token) >= 32  # A browser-bound handle
    assert workers[0].closed is True  # The worker was stopped before its folder stayed behind
    assert service.status(opened.retry_token)["signed_in"] is False  # The handle never authenticates
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX - 1  # The kept folder keeps its slot
    assert service.retry_unbound(opened.retry_token) is True  # The retry removes the folder
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX  # Every slot is free again


def test_a_failed_worker_stop_after_a_refused_code_is_finished_by_the_retry_handle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The worker cannot be stopped during the code step. The retry stops it and removes the folder."""
    monkeypatch.setattr(FakeWorker, "request", _challenge_then_refuse_code)  # Challenge, then refused code
    _fail_worker_stop_times(monkeypatch, 1)  # The first stop fails
    service, store, workers, _lock = _make_service(tmp_path)  # Real store, fake workers
    step = service.begin_sign_in("op@example.com", "synthetic-password")  # Open the challenge
    opened = service.complete_sign_in(step.challenge, SYNTHETIC_CODE)  # The stop fails in the code step
    assert opened.reason == REASON_CLEANUP_FAILED and opened.retry_token is not None  # Handle, not a session
    assert workers[0].closed is False  # The stop did not complete
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX - 1  # The unstopped worker keeps its slot
    assert service.retry_unbound(opened.retry_token) is True  # The retry stops the worker
    assert workers[0].closed is True  # Stopped by the retry
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX  # Every slot is free again


def test_a_repeated_release_of_a_kept_challenge_neither_loses_the_handle_nor_counts_its_slot_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second release of a kept challenge is refused without a handle, and the slot stays counted once."""
    monkeypatch.setattr(FakeWorker, "request", _challenge_then_refuse_code)  # Challenge stays open
    service, store, _workers, _lock = _make_service(tmp_path)  # Real store, fake workers
    _fail_removal_times(service, monkeypatch, 1)  # The first folder removal fails
    step = service.begin_sign_in("op@example.com", "synthetic-password")  # Open the challenge
    with pytest.raises(OperatorCleanupError) as first:  # The first release keeps the challenge
        service.release_challenge(step.challenge)  # Failed folder removal
    assert first.value.retry_token is not None and len(first.value.retry_token) >= 32  # A browser-bound retry handle
    with pytest.raises(OperatorCleanupError) as second:  # The pending record may release it again
        service.release_challenge(step.challenge)  # Already kept, so nothing is started again
    assert second.value.retry_token is None  # No second handle for the same release
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX - 1  # The slot is counted once
    assert service.retry_unbound(first.value.retry_token) is True  # The first handle finishes the release
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX  # Every slot is free again


def test_a_one_shot_open_returns_the_handle_when_its_challenge_release_fails_and_a_sweep_finishes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The one-shot call cannot hold a browser handle, so it returns the handle to its caller. A sweep finishes it."""
    monkeypatch.setattr(FakeWorker, "request", _challenge_then_refuse_code)  # Challenge stays open
    service, store, _workers, _lock = _make_service(tmp_path)  # Real store, fake workers
    _fail_removal_times(service, monkeypatch, 1)  # The release fails once
    opened = service.open("op@example.com", "synthetic-password")  # Mist asks for a code, which open cannot answer
    assert opened.ok is False and opened.token is None  # Nothing authenticated
    assert opened.reason == REASON_CLEANUP_FAILED  # The kept release is explicit
    assert opened.retry_token is not None and len(opened.retry_token) >= 32  # The caller receives the retry handle
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX - 1  # The kept release keeps its slot
    service.purge_expired()  # The expiry sweep retries every kept release, with or without a handle
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX  # Every slot is free again
    assert service.retry_unbound(opened.retry_token) is True  # The handle is finished after the sweep


def test_a_one_shot_open_returns_the_handle_when_its_immediate_retry_cannot_finish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stop fails in the password step and again on the immediate retry, so open returns a live handle."""
    monkeypatch.setattr(FakeWorker, "request", _crash_on_password)  # The password step crashes
    _fail_worker_stop_times(monkeypatch, 2)  # The first stop and the immediate retry both fail
    service, store, workers, _lock = _make_service(tmp_path)  # Real store, fake workers
    opened = service.open("op@example.com", "synthetic-password")  # One-shot sign-in
    assert opened.ok is False and opened.reason == REASON_CLEANUP_FAILED  # Reported explicitly
    assert opened.retry_token is not None and len(opened.retry_token) >= 32  # The live retry handle is returned
    assert workers[0].closed is False  # The worker is still running
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX - 1  # The live worker keeps its slot
    assert service.retry_unbound(opened.retry_token) is True  # A later retry stops the worker
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX  # Every slot is free again
