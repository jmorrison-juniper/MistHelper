"""Deterministic two-browser tests for the per-browser lock: one browser's slow pending issue must not block another.

Each issue is held by a threading.Event gate, so the order of events is fixed by the test rather than by timing.
Every thread is joined with a timeout, so a deadlock fails the test instead of hanging it. No test sends a Mist request.
"""

from __future__ import annotations

import threading  # Gate events and the worker threads the tests drive
from collections.abc import Callable
from typing import Any

import pytest

from src.mist.access.auth.operator.sessions.browser_attempts.attempt import CancelledAttempts, SignInAttempt
from src.mist.access.auth.operator.sessions.browser_attempts.identity import BrowserIdentity
from src.mist.access.auth.operator.sessions.browser_attempts.table import AttemptTable

TIMEOUT = 5.0  # Seconds a test waits for any single event or thread before it fails


class GatedIssue:
    """A pending issue that announces it started, then waits until the test releases it."""

    def __init__(self, token: str) -> None:
        """Store the token that the issue returns once released."""
        self.started = threading.Event()  # Set by the issue when it has entered, before it waits
        self.release = threading.Event()  # Set by the test to let the issue finish
        self._token = token  # Returned after release

    def __call__(self) -> str:
        """Announce the start, wait for the release, then return the token."""
        self.started.set()  # The test knows the issue is now inside its section
        assert self.release.wait(TIMEOUT), "the test never released the gated issue"  # Fails rather than hangs
        return self._token  # The record that the issue created


def _start(function: Callable[[], Any]) -> tuple[threading.Thread, dict[str, Any]]:
    """Run one call in a daemon thread, and keep its value or its error for the test to read."""
    outcome: dict[str, Any] = {}  # Filled by the thread, read by _finish

    def target() -> None:
        """Run the call and record its value or its error."""
        try:  # Any error is kept, so the test can report it
            outcome["value"] = function()  # The call's value
        except BaseException as error:  # Errors are re-raised by _finish in the test thread
            outcome["error"] = error  # Kept for the test thread

    thread = threading.Thread(target=target, daemon=True)  # Daemon, so a failed test cannot keep the process alive
    thread.start()  # The call runs now
    return thread, outcome  # The test waits with _finish


def _finish(thread: threading.Thread, outcome: dict[str, Any]) -> Any:
    """Wait for the thread, fail when it is still running after the timeout, and return its value."""
    thread.join(TIMEOUT)  # Bounded wait, so a deadlock becomes a failure
    assert not thread.is_alive(), "a call blocked past the timeout, which suggests a lock-ordering deadlock"
    if "error" in outcome:  # The call raised, so the test raises the same error
        raise outcome["error"]  # Re-raised in the test thread
    return outcome["value"]  # The value the call returned


def _bounded(function: Callable[[], Any]) -> Any:
    """Run one call in a thread and wait for it, failing on timeout."""
    return _finish(*_start(function))  # Start and wait in one step


def _admitted(table: AttemptTable, browser: str) -> SignInAttempt:
    """Begin one attempt, and fail the test when the table refuses it."""
    attempt = table.begin(browser)  # One request in flight
    assert isinstance(attempt, SignInAttempt)  # Admitted as a real attempt
    return attempt  # The attempt the test drives


def _round_trip(table: AttemptTable, browser: str, token: str) -> CancelledAttempts:
    """Keep one session for a browser, end the request, and take the tokens back with a sign-out."""
    attempt = _admitted(table, browser)  # The request that verified the password
    assert attempt.record_session(table, token) is True  # Kept while current
    table.end(attempt)  # The request ends
    return table.cancel(browser)  # The sign-out takes the session back


def test_slow_issue_for_one_browser_does_not_block_another_browser() -> None:
    """While one browser's issue is held open, a second browser completes its whole sign-in and sign-out."""
    table = AttemptTable()  # Fresh table with the default bounds
    first = BrowserIdentity.new_token()  # The browser whose issue is slow
    second = BrowserIdentity.new_token()  # The browser that must not wait
    attempt = _admitted(table, first)  # The slow request
    gate = GatedIssue("pending-synthetic-first")  # The issue stays open until the test releases it
    issuing, issue_outcome = _start(lambda: attempt.record_pending(table, gate))  # Issue starts for the first browser
    assert gate.started.wait(TIMEOUT)  # The first browser is now inside its issue
    cancelled = _bounded(lambda: _round_trip(table, second, "session-synthetic-iso-1"))  # Other browser proceeds
    assert cancelled == CancelledAttempts(("session-synthetic-iso-1",), ())  # Its own session, and only that
    gate.release.set()  # The slow issue may finish now
    assert _finish(issuing, issue_outcome) == "pending-synthetic-first"  # The slow issue completes
    table.end(attempt)  # The slow request ends


def test_two_browsers_can_be_inside_their_issues_at_the_same_time() -> None:
    """Two issues for two browsers overlap, so no table-wide lock serializes them."""
    table = AttemptTable()  # Fresh table
    first = BrowserIdentity.new_token()  # First browser
    second = BrowserIdentity.new_token()  # Second browser
    first_attempt = _admitted(table, first)  # First challenge
    second_attempt = _admitted(table, second)  # Second challenge
    first_gate = GatedIssue("pending-synthetic-overlap-1")  # Held open by the test
    second_gate = GatedIssue("pending-synthetic-overlap-2")  # Held open by the test
    first_thread, first_outcome = _start(lambda: first_attempt.record_pending(table, first_gate))  # First issue
    second_thread, second_outcome = _start(lambda: second_attempt.record_pending(table, second_gate))  # Second
    assert first_gate.started.wait(TIMEOUT)  # The first issue is inside its section
    assert second_gate.started.wait(TIMEOUT)  # The second issue entered while the first is still held
    first_gate.release.set()  # Release both, so both finish
    second_gate.release.set()
    assert _finish(first_thread, first_outcome) == "pending-synthetic-overlap-1"  # First record issued
    assert _finish(second_thread, second_outcome) == "pending-synthetic-overlap-2"  # Second record issued
    table.end(first_attempt)  # First request ends
    table.end(second_attempt)  # Second request ends


def test_begin_for_the_same_browser_is_not_blocked_by_its_own_issue() -> None:
    """A new request for the browser whose issue is running is admitted, because begin takes only the state lock."""
    table = AttemptTable()  # Fresh table
    browser = BrowserIdentity.new_token()  # One browser
    attempt = _admitted(table, browser)  # The request whose issue is slow
    gate = GatedIssue("pending-synthetic-same-browser")  # Held open by the test
    issuing, issue_outcome = _start(lambda: attempt.record_pending(table, gate))  # Issue is inside the section
    assert gate.started.wait(TIMEOUT)  # The issue has started
    newcomer = _bounded(lambda: table.begin(browser))  # A new request for the same browser
    assert isinstance(newcomer, SignInAttempt)  # Admitted while the issue still runs
    gate.release.set()  # Let the issue finish
    assert _finish(issuing, issue_outcome) == "pending-synthetic-same-browser"  # Record issued
    table.end(newcomer)  # The new request ends
    table.end(attempt)  # The issuing request ends


def test_cancel_for_the_issuing_browser_waits_and_then_takes_the_new_record() -> None:
    """A sign-out for the issuing browser waits for the issue, so the record it created is taken, not left behind."""
    table = AttemptTable()  # Fresh table
    browser = BrowserIdentity.new_token()  # One browser
    attempt = _admitted(table, browser)  # The request whose issue is slow
    gate = GatedIssue("pending-synthetic-cancel-wait")  # Held open by the test
    issuing, issue_outcome = _start(lambda: attempt.record_pending(table, gate))  # Issue is inside the section
    assert gate.started.wait(TIMEOUT)  # The issue has started
    cancelling, cancel_outcome = _start(lambda: table.cancel(browser))  # Sign-out for the same browser
    gate.release.set()  # The issue finishes, and the sign-out may then run
    assert _finish(issuing, issue_outcome) == "pending-synthetic-cancel-wait"  # Record issued
    assert _finish(cancelling, cancel_outcome) == CancelledAttempts((), ("pending-synthetic-cancel-wait",))
    assert attempt.is_current(table) is False  # The request is stale after the sign-out
    table.end(attempt)  # The request ends


def test_failed_issue_releases_the_browser_lock_for_the_next_request() -> None:
    """After a failed issue, the same browser can start again, and its lock entry is gone."""
    table = AttemptTable()  # Fresh table
    browser = BrowserIdentity.new_token()  # One browser
    attempt = _admitted(table, browser)  # The request whose issue fails

    def failing_issue() -> str:
        """Fail like a store that cannot create the record."""
        raise RuntimeError("synthetic issue failure")  # Synthetic, no secret involved

    with pytest.raises(RuntimeError):  # The original error reaches the caller
        attempt.record_pending(table, failing_issue)
    table.end(attempt)  # The failed request ends
    assert table.core.browsers.active_count() == 0  # No lock entry is left behind by the failure
    assert _bounded(lambda: _round_trip(table, browser, "session-synthetic-after-failure")) == CancelledAttempts(
        ("session-synthetic-after-failure",),
        (),
    )  # The same browser works again


def test_lock_entries_are_removed_after_each_use() -> None:
    """Many browsers in sequence leave no lock entries behind, so the lock table stays bounded."""
    table = AttemptTable()  # Fresh table
    for number in range(50):  # Fifty browsers, one after another
        browser = BrowserIdentity.new_token()  # A new browser each time
        _round_trip(table, browser, f"session-synthetic-sequence-{number}")  # Full sign-in and sign-out
    assert table.core.browsers.active_count() == 0  # Nothing is held after the last sign-out


def test_lock_entry_exists_only_while_its_issue_is_inside_the_section() -> None:
    """One lock entry exists while the issue is inside the section, and none remains after it ends."""
    table = AttemptTable()  # Fresh table
    browser = BrowserIdentity.new_token()  # One browser
    attempt = _admitted(table, browser)  # The request whose issue is held
    gate = GatedIssue("pending-synthetic-entry")  # Held open by the test
    issuing, issue_outcome = _start(lambda: attempt.record_pending(table, gate))  # Issue is inside the section
    assert gate.started.wait(TIMEOUT)  # The issue has started
    assert table.core.browsers.active_count() == 1  # Exactly this browser's entry exists now
    gate.release.set()  # The issue finishes
    assert _finish(issuing, issue_outcome) == "pending-synthetic-entry"  # Record issued
    table.end(attempt)  # The request ends
    assert table.core.browsers.active_count() == 0  # The entry is removed with its last user
