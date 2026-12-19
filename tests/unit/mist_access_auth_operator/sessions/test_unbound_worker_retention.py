"""Synthetic tests for unbound worker failures. A refused or broken login whose worker or folder
cannot be released keeps its slot, and a later sign-in retries the release. No Mist call, worker
process, or network is used.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from src.mist.access.auth.operator.sessions.operator_sessions import (
    REASON_CLEANUP_FAILED,
    REASON_WORKER_LIMIT,
    REASON_WORKER_UNAVAILABLE,
)
from src.mist.access.auth.operator.sessions.session_store import OPERATOR_SESSIONS_MAX, OperatorCleanupError
from tests.unit.mist_access_auth_operator.sessions.test_session_capacity_and_cleanup import (
    GOOD_REPLY,
    FakeWorker,
    _make_service,
)

REFUSED_REPLY: dict[str, Any] = {"ok": False, "reason": "login_rejected"}  # Mist refused the password


def _count_free_slots(store: Any) -> int:
    """Reserve slots until the store refuses, count them, and give them all back."""
    held = []  # Every reservation taken by the count
    while True:  # Stop at the first refusal
        slot = store.reserve_slot()  # One more slot, or None when full
        if slot is None:  # The store is full
            break  # Nothing more to count
        held.append(slot)  # Keep it so the count is exact
    for slot in held:  # Give every slot back, so the store is as it was
        store.release_slot(slot)  # Idempotent release
    return len(held)  # How many slots were free


def test_a_refused_login_whose_worker_cannot_stop_keeps_its_slot_until_a_later_sign_in_stops_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first stop fails, so the slot stays taken. The next sign-in retries the stop, and then frees the slot."""
    failures = {"left": 1}  # The first worker stop fails once
    real_close = FakeWorker.close  # The worker's own stop, used once the failure is over

    def flaky_close(self: FakeWorker) -> None:
        """Fail the stop while failures remain, then stop the worker as usual."""
        if failures["left"] > 0:  # The worker cannot be stopped yet
            failures["left"] -= 1  # One failure is used up
            raise OperatorCleanupError("synthetic worker stop failure")  # Type only is logged
        real_close(self)  # Normal stop

    monkeypatch.setattr(FakeWorker, "close", flaky_close)  # Only this test's workers are affected
    service, store, workers, _lock = _make_service(tmp_path, reply=REFUSED_REPLY)  # Every login is refused
    first = service.begin_sign_in("op@example.com", "synthetic-password")  # The refusal cannot stop its worker
    assert first.opened.reason == REASON_CLEANUP_FAILED  # The failed stop is reported, not hidden
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX - 1  # The unstopped worker keeps one slot
    second = service.begin_sign_in("op@example.com", "synthetic-password")  # The next sign-in retries the stop
    assert second.opened.reason == "login_rejected"  # The new login is refused as usual
    assert workers[0].closed is True  # The retained worker was stopped by the retry
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX  # Every slot is free again


def test_a_failed_folder_removal_keeps_its_slot_until_a_later_sign_in_removes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The folder cannot be removed once, so the slot stays taken until the next sign-in removes it."""
    service, store, workers, _lock = _make_service(tmp_path, reply=REFUSED_REPLY)  # Every login is refused
    real_remove = service._remove_directory  # The real folder removal, used on the retry
    failures = {"left": 1}  # The first removal fails once

    def flaky_remove(directory: Path | None) -> None:
        """Fail the removal while failures remain, then remove the folder as usual."""
        if failures["left"] > 0:  # The folder cannot be removed yet
            failures["left"] -= 1  # One failure is used up
            raise OperatorCleanupError("synthetic folder removal failure")  # Type only is logged
        real_remove(directory)  # Normal removal, under the trusted root only

    monkeypatch.setattr(service, "_remove_directory", flaky_remove)  # This service's removal is affected
    first = service.begin_sign_in("op@example.com", "synthetic-password")  # The folder removal fails
    assert first.opened.reason == REASON_CLEANUP_FAILED  # Reported explicitly
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX - 1  # The folder keeps its slot
    service.begin_sign_in("op@example.com", "synthetic-password")  # The next sign-in retries the removal
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX  # The folder is gone and its slot is free
    assert len(workers) == 2  # Exactly the two logins created workers, no extra worker


def test_repeated_failed_stops_stay_bounded_and_refuse_new_workers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A worker that never stops keeps one slot per sign-in. Once every slot is kept, no new worker is created."""

    def always_failing_close(_self: FakeWorker) -> None:
        """Every stop fails, as for a worker that never ends."""
        raise OperatorCleanupError("synthetic worker stop failure")  # Type only is logged

    monkeypatch.setattr(FakeWorker, "close", always_failing_close)  # No stop ever succeeds here
    service, _store, workers, _lock = _make_service(tmp_path, reply=REFUSED_REPLY)  # Every login is refused
    reasons = [service.begin_sign_in("op@example.com", "synthetic-password").opened.reason for _ in range(15)]
    assert len(workers) == OPERATOR_SESSIONS_MAX  # Only as many workers as there are slots were ever started
    assert reasons[:OPERATOR_SESSIONS_MAX] == [REASON_CLEANUP_FAILED] * OPERATOR_SESSIONS_MAX  # Each kept explicitly
    assert reasons[OPERATOR_SESSIONS_MAX:] == [REASON_WORKER_LIMIT] * 5  # The rest are refused before a worker starts


def _crashing_request(self: FakeWorker, session_id: str, operation: dict[str, Any], timeout_seconds: Any = None) -> Any:
    """Simulate a worker that crashes during the password step, so no reply comes back."""
    raise RuntimeError("synthetic worker crash")  # Type only is logged, no detail reaches the reply


def test_a_crashed_login_whose_stop_fails_returns_a_handle_that_cannot_authenticate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The exception becomes a typed failure with a handle. The handle holds no session. A retry releases it."""
    failures = {"left": 1}  # The first stop fails once, then the worker stops normally
    real_close = FakeWorker.close  # The worker's own stop, used once the failure is over

    def flaky_close(self: FakeWorker) -> None:
        """Fail the stop while failures remain, then stop the worker as usual."""
        if failures["left"] > 0:  # The worker cannot be stopped yet
            failures["left"] -= 1  # One failure is used up
            raise OperatorCleanupError("synthetic worker stop failure")  # Type only is logged
        real_close(self)  # Normal stop

    monkeypatch.setattr(FakeWorker, "request", _crashing_request)  # The password step crashes
    monkeypatch.setattr(FakeWorker, "close", flaky_close)  # The first stop fails
    service, store, workers, _lock = _make_service(tmp_path)  # The reply is never used
    step = service.begin_sign_in("op@example.com", "synthetic-password")  # No exception reaches the caller
    assert step.challenge is None  # No challenge can be finished later
    assert step.opened.ok is False  # The login did not authenticate
    assert step.opened.reason == REASON_CLEANUP_FAILED  # The open release is reported explicitly
    assert step.retry_token is not None and len(step.retry_token) >= 32  # A random handle, not an empty value
    assert service.status(step.retry_token)["signed_in"] is False  # The handle never authenticates
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX - 1  # The unstopped worker keeps its slot
    assert service.retry_unbound(step.retry_token) is True  # The retry stops the worker, and the handle is finished
    assert workers[0].closed is True  # The retained worker was stopped by the handle
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX  # Every slot is free again
    assert service.retry_unbound(step.retry_token) is True  # A finished handle stays inert on a second retry


def test_a_crashed_login_with_a_clean_stop_still_raises_the_original_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With nothing left to release, the original error is raised and no handle is issued."""
    monkeypatch.setattr(FakeWorker, "request", _crashing_request)  # The password step crashes
    service, store, workers, _lock = _make_service(tmp_path)  # Every stop succeeds
    with pytest.raises(RuntimeError, match="synthetic worker crash"):  # The original error keeps its meaning
        service.begin_sign_in("op@example.com", "synthetic-password")
    assert workers[0].closed is True  # The worker was stopped on the error path
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX  # No slot is kept


def test_repeated_failed_handles_stay_bounded_and_unknown_handles_change_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each crash keeps one handle and one slot. A foreign handle releases nothing, and retries never add slots."""

    def always_failing_close(_self: FakeWorker) -> None:
        """Every stop fails, as for a worker that never ends."""
        raise OperatorCleanupError("synthetic worker stop failure")  # Type only is logged

    monkeypatch.setattr(FakeWorker, "request", _crashing_request)  # Every password step crashes
    monkeypatch.setattr(FakeWorker, "close", always_failing_close)  # No stop ever succeeds
    service, store, _workers, _lock = _make_service(tmp_path)  # Real store, fake workers
    handles = [service.begin_sign_in("op@example.com", "synthetic-password").retry_token for _ in range(3)]
    assert all(handle is not None for handle in handles)  # Each crash returned its own handle
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX - 3  # Three kept workers hold three slots
    assert service.retry_unbound(handles[0]) is False  # The open release stays open, and the handle is kept
    assert service.retry_unbound("not-an-issued-handle") is True  # A foreign handle names nothing and changes nothing
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX - 3  # Still exactly three slots held


def test_a_failed_worker_creation_returns_a_handle_when_its_folder_cannot_be_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The worker never starts, and its folder stays. The handle keeps that folder until a retry removes it."""
    service, store, _workers, _lock = _make_service(tmp_path)  # Real service, fake workers never built

    def failing_factory(_session_id: str, _email: str, _directory: Path) -> FakeWorker:
        """The worker cannot start."""
        raise RuntimeError("synthetic worker start failure")  # Type only is logged

    failures = {"left": 1}  # The first folder removal fails once
    real_remove = service._remove_directory  # The real removal, used on the retry

    def flaky_remove(directory: Path | None) -> None:
        """Fail the removal while failures remain, then remove the folder as usual."""
        if failures["left"] > 0:  # The folder cannot be removed yet
            failures["left"] -= 1  # One failure is used up
            raise OperatorCleanupError("synthetic folder removal failure")  # Type only is logged
        real_remove(directory)  # Normal removal, under the trusted root only

    monkeypatch.setattr(service, "_worker_factory", failing_factory)  # The worker never starts
    monkeypatch.setattr(service, "_remove_directory", flaky_remove)  # The first removal fails
    step = service.begin_sign_in("op@example.com", "synthetic-password")  # The start error is a typed failure
    assert step.opened.reason == REASON_CLEANUP_FAILED  # The kept folder is reported
    assert step.retry_token is not None and len(step.retry_token) >= 32  # A random handle the browser can hold
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX - 1  # The kept folder keeps its slot
    assert service.retry_unbound(step.retry_token) is True  # The retry removes the folder
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX  # Every slot is free again


def _login_then_accept_code(
    self: FakeWorker, session_id: str, operation: dict[str, Any], timeout_seconds: Any = None
) -> Any:
    """Answer the password step with a challenge, and answer the code step with a verified identity."""
    if operation["op"] == "login":  # The password step opens a second-factor challenge
        return {"ok": False, "reason": "mfa_required"}  # Challenge open, no session yet
    return dict(GOOD_REPLY)  # The code step returns a verified identity


def test_a_failed_bind_during_the_code_step_returns_a_handle_that_cannot_authenticate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A verified code whose session cannot be stored keeps its worker under a handle, and the handle never signs in."""
    failures = {"left": 1}  # The first stop of the kept worker fails once
    real_close = FakeWorker.close  # The worker's own stop, used once the failure is over

    def flaky_close(self: FakeWorker) -> None:
        """Fail the stop while failures remain, then stop the worker as usual."""
        if failures["left"] > 0:  # The worker cannot be stopped yet
            failures["left"] -= 1  # One failure is used up
            raise OperatorCleanupError("synthetic worker stop failure")  # Type only is logged
        real_close(self)  # Normal stop

    monkeypatch.setattr(FakeWorker, "request", _login_then_accept_code)  # Challenge, then a verified code
    monkeypatch.setattr(FakeWorker, "close", flaky_close)  # The first stop fails
    service, store, _workers, _lock = _make_service(tmp_path)  # Real store, fake workers
    monkeypatch.setattr(store, "open_session", _raise_bind_failure)  # Storing the verified session fails
    step = service.begin_sign_in("op@example.com", "synthetic-password")  # The password step opens a challenge
    assert step.challenge is not None and step.challenge.client is _workers[0]  # Challenge holds this worker
    opened = service.complete_sign_in(step.challenge, "123456")  # The code is verified, but the bind fails
    assert opened.ok is False and opened.token is None  # No session is handed out
    assert opened.reason == REASON_CLEANUP_FAILED  # The kept release is reported explicitly
    assert opened.retry_token is not None and len(opened.retry_token) >= 32  # A browser-bound handle
    assert service.status(opened.retry_token)["signed_in"] is False  # The handle never authenticates
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX - 1  # The kept worker keeps its slot
    assert service.retry_unbound(opened.retry_token) is True  # The retry stops the worker
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX  # Every slot is free again


def _raise_bind_failure(*_args: Any, **_kwargs: Any) -> None:
    """Simulate a session store that cannot take the verified session."""
    raise RuntimeError("synthetic bind failure")  # Type only is logged


def test_open_retries_a_failed_release_once_before_it_returns(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A one-shot open has no browser, so it retries the kept release once before it returns."""
    failures = {"left": 1}  # The first stop fails once, and the immediate retry succeeds
    real_close = FakeWorker.close  # The worker's own stop, used once the failure is over

    def flaky_close(self: FakeWorker) -> None:
        """Fail the stop while failures remain, then stop the worker as usual."""
        if failures["left"] > 0:  # The worker cannot be stopped yet
            failures["left"] -= 1  # One failure is used up
            raise OperatorCleanupError("synthetic worker stop failure")  # Type only is logged
        real_close(self)  # Normal stop

    monkeypatch.setattr(FakeWorker, "request", _crashing_request)  # The password step crashes
    monkeypatch.setattr(FakeWorker, "close", flaky_close)  # The first stop fails
    service, store, _workers, _lock = _make_service(tmp_path)  # Real store, fake workers
    opened = service.open("op@example.com", "synthetic-password")  # One-shot sign-in
    assert opened.ok is False and opened.token is None  # Nothing authenticated
    assert opened.reason == REASON_WORKER_UNAVAILABLE  # A completed cleanup is not reported as still open
    assert opened.retry_token is None  # No handle leaves the one-shot call
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX  # The immediate retry freed the slot


def test_open_keeps_a_release_that_still_fails_bounded_until_a_sweep_finishes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the immediate retry also fails, the slot stays taken, and the next expiry sweep finishes the release."""
    failures = {"left": 2}  # The first stop and the immediate retry both fail
    real_close = FakeWorker.close  # The worker's own stop, used once the failures are over

    def flaky_close(self: FakeWorker) -> None:
        """Fail the stop while failures remain, then stop the worker as usual."""
        if failures["left"] > 0:  # The worker cannot be stopped yet
            failures["left"] -= 1  # One failure is used up
            raise OperatorCleanupError("synthetic worker stop failure")  # Type only is logged
        real_close(self)  # Normal stop

    monkeypatch.setattr(FakeWorker, "request", _crashing_request)  # The password step crashes
    monkeypatch.setattr(FakeWorker, "close", flaky_close)  # The first two stops fail
    service, store, _workers, _lock = _make_service(tmp_path)  # Real store, fake workers
    opened = service.open("op@example.com", "synthetic-password")  # One-shot sign-in
    assert opened.ok is False and opened.reason == REASON_CLEANUP_FAILED  # Reported explicitly
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX - 1  # The unstopped worker keeps its slot
    service.purge_expired()  # The next expiry sweep retries the kept release
    assert _count_free_slots(store) == OPERATOR_SESSIONS_MAX  # Every slot is free again
