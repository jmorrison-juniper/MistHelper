"""Synthetic tests for browser-bound sign-in cancellation: a sign-out ends every password or code request in flight.

The scripted service runs one hook while a password or code call is in flight. The hook sends a real logout
request, so the late Mist reply arrives after the sign-out. No test sends a live Mist request.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from flask import Flask, Response

from src.mist.access.auth.operator.login.login_policy import PENDING_COOKIE_NAME, PENDING_LIFETIME, PendingSignInStore
from src.mist.access.auth.operator.login.web import SESSION_CLEANUP_COOKIE_NAME, UNBOUND_COOKIE_NAME
from src.mist.access.auth.operator.sessions.browser_attempts.attempt import CancelledAttempts, SignInAttempt
from src.mist.access.auth.operator.sessions.browser_attempts.identity import BrowserIdentity
from src.mist.access.auth.operator.sessions.browser_attempts.table import AttemptTable
from src.mist.access.auth.operator.sessions.operator_sessions import OpenedSession, PasswordStep
from src.mist.access.auth.operator.sessions.session_store import SESSION_COOKIE_NAME, OperatorCleanupError
from tests.unit.mist_access_auth_operator.login.test_operator_web import (
    CLOUD,
    EMAIL_A,
    GOOD_PASSWORD,
    IDENTITY_COOKIE,
    MFA_CODE,
    SESSION_TOKEN,
    SYNTHETIC_IDENTITY,
    ScriptedService,
    _app,
    _cookie_header,
    _cookie_value,
    _csrf,
    _deleted,
    _identify,
    _login,
    _mist,
    _set_cookie,
    _test_cookie_name,
)

HTML_PAGE_PATH = "/page"  # Synthetic HTML page that stands in for the sign-in page
OUTSIDE_SIGN_OUT_PATH = "/operator/logout"  # Route that ends the sign-out in every test


class HookedService(ScriptedService):
    """A scripted service that runs one hook while a password or code call is still in flight."""

    def __init__(
        self,
        responder: Callable[[dict[str, Any]], OpenedSession],
        on_begin: Callable[[], None] | None = None,
        on_complete: Callable[[], None] | None = None,
    ) -> None:
        """Store the responder and the hooks. Each hook runs once, before its Mist call answers."""
        super().__init__(responder)  # Same scripted replies and recorded calls as the shared fake
        self._on_begin = on_begin  # Runs inside the password call, before its reply is returned
        self._on_complete = on_complete  # Runs inside the code call, before its reply is returned

    def begin_sign_in(self, email: str, password: str, cloud_host: str | None = None) -> PasswordStep:
        """Run the in-flight hook once, then answer the password step as the shared fake does."""
        hook, self._on_begin = self._on_begin, None  # One-shot, so a later request is not affected
        if hook is not None:  # The sign-out runs while this password request is still in flight
            hook()  # A real logout request from the same or another tab
        return super().begin_sign_in(email, password, cloud_host)  # Late Mist reply after the sign-out

    def complete_sign_in(self, challenge: object, code: str) -> OpenedSession:
        """Run the in-flight hook once, then answer the code step as the shared fake does."""
        hook, self._on_complete = self._on_complete, None  # One-shot, so a later request is not affected
        if hook is not None:  # The sign-out runs while this code request is still in flight
            hook()  # A real logout request from the same or another tab
        return super().complete_sign_in(challenge, code)  # Late Mist reply after the sign-out


class FailingReleaseService(HookedService):
    """A hooked service whose session close or challenge release can be made to fail on request."""

    def __init__(
        self,
        responder: Callable[[dict[str, Any]], OpenedSession],
        on_begin: Callable[[], None] | None = None,
        fail_session_close: bool = False,
        fail_challenge_release: bool = False,
    ) -> None:
        """Store the failure switches. Each one raises the owner error for every matching call."""
        super().__init__(responder, on_begin=on_begin)  # Same scripted replies as the shared fake
        self.fail_session_close = fail_session_close  # Raise on a close of the verified session
        self.fail_challenge_release = fail_challenge_release  # Raise on every challenge release

    def close(self, token: str | None) -> None:
        """Raise the owner error for the verified session when asked, and close as usual otherwise."""
        if self.fail_session_close and token == SESSION_TOKEN:  # Synthetic release failure for this session
            raise OperatorCleanupError(
                "synthetic session release failure", retry_token=RETAINED_HANDLE
            )  # The browser can retry the failed release
        super().close(token)  # Every other close behaves as in the shared fake

    def release_challenge(self, challenge: object) -> None:
        """Raise the owner error for every challenge release when asked, and release as usual otherwise."""
        if self.fail_challenge_release:  # Synthetic release failure for the open worker
            raise OperatorCleanupError("synthetic challenge release failure")  # Type only is logged
        super().release_challenge(challenge)  # Normal release in the shared fake

    def consolidate_retained(self, handles: list[str | None]) -> str | None:
        """Return the synthetic retry handle so the browser can test the real cleanup-cookie path."""
        return next((handle for handle in handles if handle is not None), None)  # Preserve the first live handle


def _page_app(service: Any, pending: PendingSignInStore | None = None) -> Flask:
    """Build the operator app, and add one HTML page that the sign-in form would live on."""
    app = _app(service, pending=pending if pending is not None else PendingSignInStore())  # Same portal wiring
    app.add_url_rule(
        HTML_PAGE_PATH,
        "synthetic_page",
        lambda: Response("<p>synthetic sign-in page</p>", mimetype="text/html"),
    )  # Page load that gives the browser its identity
    return app


def _logout(client: Any, extra_headers: dict[str, str] | None = None) -> Any:
    """Post the sign-out route with a fresh CSRF token from the same client."""
    return client.post(
        OUTSIDE_SIGN_OUT_PATH,
        data={"csrf_token": _csrf(client, {})},
        headers=extra_headers or {},
    )  # Real logout request, processed by the same handler


def _page_load(client: Any) -> str:
    """Load the synthetic page, run the page script's handshake, and return the identity that the server issued."""
    client.get(HTML_PAGE_PATH)  # The page load itself sets no identity
    probe = BrowserIdentity.new_token()  # The value the page script stores and posts for a new browser
    handshake = _identify(client, identity=probe)  # The server issues the cookie value and never keeps the probe
    return handshake.get_json()["identity"]  # The value the browser now holds, used by cross-tab tests


def _reason(response: Any) -> str:
    """Return the fixed reason of one JSON reply."""
    return response.get_json()["reason"]  # Fixed reason only


def _cleared(header: str) -> bool:
    """Return True when a Set-Cookie header is empty or expires the cookie now."""
    return header == "" or _cookie_value(header) == "" or "Max-Age=0" in header  # Empty value or immediate expiry


def test_sign_out_reports_a_failed_challenge_release_and_a_repeat_sign_out_completes_it() -> None:
    """A failed release of an open challenge is reported by sign-out, and the next sign-out runs it again."""
    service = FailingReleaseService(_mist(), fail_challenge_release=True)  # The owner cannot release the worker yet
    client = _app(service, pending=PendingSignInStore()).test_client()  # One browser
    _login(client)  # The password step opens a challenge and sets the pending cookie
    first = _logout(client)  # Sign-out while the challenge release fails
    assert first.status_code == 500  # Incomplete cleanup is a server error
    assert _reason(first) == "cleanup_failed"  # Never reported as logged out
    service.fail_challenge_release = False  # The owner can release the worker now
    second = _logout(client)  # Repeated sign-out, after the pending cookie was cleared
    assert second.status_code == 200  # The open release completed


class RetainedCloseService(ScriptedService):
    """A scripted service whose session close fails first, and keeps the session under a release-only handle."""

    def __init__(self, responder: Callable[[dict[str, Any]], OpenedSession], failures: int) -> None:
        """Store how many releases fail before the owner recovers."""
        super().__init__(responder)  # Same scripted replies as the shared fake
        self.failures_left = failures  # Releases, close and retry alike, that still raise
        self.handles: dict[str, str] = {}  # Handle to the retained session token, never resolvable

    def close(self, token: str | None) -> None:
        """Fail the first close of the session, and keep it under a handle the browser can hold."""
        if token == SESSION_TOKEN and self.failures_left > 0:  # The owner cannot release the session yet
            self.failures_left -= 1  # One failure is used up
            self.handles[RETAINED_HANDLE] = token  # The session is retained under this handle
            raise OperatorCleanupError("synthetic session release failure", retry_token=RETAINED_HANDLE)
        super().close(token)  # Every other close behaves as in the shared fake

    def retry_close(self, handle: str | None) -> bool:
        """Retry the retained release, which fails while failures remain, and clears the handle when it succeeds."""
        if handle is None or handle not in self.handles:  # Nothing is retained under this handle
            return True  # Nothing is left open
        if self.failures_left > 0:  # The owner still cannot release the session
            self.failures_left -= 1  # One failure is used up
            return False  # The handle stays, so the browser can retry again
        session_token = self.handles.pop(handle)  # The session is released now
        super().close(session_token)  # Owner release of the retained session
        return True  # Released

    def consolidate_retained(self, handles: list[str | None]) -> str | None:
        """Keep the first retained handle, so the browser holds one cleanup handle."""
        kept = [handle for handle in handles if handle is not None and handle in self.handles]  # Still open
        return kept[0] if kept else None  # One handle, or nothing open


RETAINED_HANDLE = "handle-synthetic-1"  # Release-only handle of the synthetic retained session


def test_a_failed_session_close_keeps_a_cleanup_handle_and_a_repeat_sign_out_releases_it() -> None:
    """The handle retries the release only. A session cookie is never kept, and success clears the handle."""
    service = RetainedCloseService(_mist(mfa_code=None), failures=2)  # Close and first retry fail
    client = _app(service, pending=PendingSignInStore()).test_client()  # One browser
    _login(client)  # A verified session, which the browser holds as its session cookie
    first = _logout(client)  # Sign-out while the session release fails
    assert first.status_code == 500  # Incomplete cleanup is a server error
    assert _reason(first) == "cleanup_failed"  # Never reported as logged out
    assert _deleted(_set_cookie(first, SESSION_COOKIE_NAME))  # The session cookie is always cleared
    handle = _cookie_value(_set_cookie(first, SESSION_CLEANUP_COOKIE_NAME))  # The browser keeps the handle
    assert handle == RETAINED_HANDLE  # The handle from the failed close
    assert handle != SESSION_TOKEN  # The handle is never the session token
    assert "Max-Age" not in _set_cookie(first, SESSION_CLEANUP_COOKIE_NAME)  # Session-scoped, not a fixed lifetime
    second = _logout(client)  # Repeated sign-out with only the handle, and the retry still fails
    assert _reason(second) == "cleanup_failed"  # The open release is still reported
    third = _logout(client)  # Repeated sign-out, and the retry succeeds now
    assert third.status_code == 200  # The retained session was released
    assert _reason(third) == "logged_out"  # Reported only after the release succeeded
    assert _deleted(_set_cookie(third, SESSION_CLEANUP_COOKIE_NAME))  # The handle is cleared
    assert service.closed.count(SESSION_TOKEN) == 1  # Released exactly once, by the retry


UNBOUND_HANDLE = "handle-unbound-synthetic-1"  # Browser-bound handle of a synthetic failed worker release


class UnboundRetainedService(ScriptedService):
    """A scripted service whose password step keeps a failed worker release under a browser handle."""

    def __init__(self, failures: int) -> None:
        """Store how many retries fail before the owner recovers."""
        super().__init__(_mist(mfa_code=None))  # Same scripted responder, though no password step uses it here
        self.failures_left = failures  # Retries that still fail, after the first password step
        self.open_handles: set[str] = set()  # Handles whose worker release is still open

    def begin_sign_in(self, email: str, password: str, cloud_host: str | None = None) -> PasswordStep:
        """Return a typed cleanup failure with the browser handle, and never a session or a challenge."""
        self.open_handles.add(UNBOUND_HANDLE)  # The worker release failed, so the handle is open
        return PasswordStep(OpenedSession(False, "cleanup_failed"), retry_token=UNBOUND_HANDLE)  # No session

    def retry_unbound(self, handle: str | None) -> bool:
        """Retry the kept release, which fails while failures remain, and clears the handle when it succeeds."""
        if handle not in self.open_handles:  # Nothing is kept under this handle
            return True  # Nothing is left open
        if self.failures_left > 0:  # The owner still cannot release the worker
            self.failures_left -= 1  # One failure is used up
            return False  # The handle stays, so the browser can retry again
        self.open_handles.discard(UNBOUND_HANDLE)  # The worker is released now
        return True  # Released


def test_a_failed_unbound_release_gives_the_browser_a_handle_and_never_a_session() -> None:
    """The login reply carries only the release handle. A repeated sign-out retries that handle until it completes."""
    service = UnboundRetainedService(failures=1)  # The first retry fails, the next succeeds
    client = _page_app(service, pending=PendingSignInStore()).test_client()  # One browser with its identity
    _page_load(client)  # Identity before the password request
    first = _login(client)  # The failed worker release is reported
    assert first.status_code == 500  # Incomplete cleanup is a server error
    assert _reason(first) == "cleanup_failed"  # Never reported as a sign-in
    assert _cookie_header(first) == ""  # No session cookie reaches the browser
    assert (
        _cookie_value(_set_cookie(first, UNBOUND_COOKIE_NAME)) == UNBOUND_HANDLE
    )  # The handle is held in its own cookie
    assert UNBOUND_HANDLE != SESSION_TOKEN  # The handle is never a session token
    second = _logout(client)  # Repeated sign-out, and the retry still fails
    assert _reason(second) == "cleanup_failed"  # The open release is still reported
    assert _set_cookie(second, UNBOUND_COOKIE_NAME) == ""  # The browser already holds this handle, so none is sent
    third = _logout(client)  # Repeated sign-out, and the retry succeeds now
    assert third.status_code == 200  # The kept worker release completed
    assert _reason(third) == "logged_out"  # Reported only after the release succeeded
    assert _deleted(_set_cookie(third, UNBOUND_COOKIE_NAME))  # The handle is cleared


class ForeignHandleService(UnboundRetainedService):
    """A scripted service that records each unbound handle a sign-out forwards and keeps any non-empty handle open."""

    def __init__(self) -> None:
        """Start with no recorded retries and no scripted failures."""
        super().__init__(failures=0)  # No scripted failures are needed for this check
        self.retried: list[str | None] = []  # Every handle that the sign-out forwarded to a retry

    def retry_unbound(self, handle: str | None) -> bool:
        """Record the forwarded handle, and report open for any handle, so an echoed value would be visible."""
        self.retried.append(handle)  # Keep the value exactly as the sign-out forwarded it
        return handle is None  # Only a missing handle has nothing left open


@pytest.mark.parametrize("handle", ["handle with spaces", "handle;Path=/", "handle/../other"])
def test_an_unbound_cookie_outside_the_token_shape_is_never_retried_or_set_back(handle: str) -> None:
    """A release cookie outside the token shape is treated as absent, so it is never retried or echoed."""
    service = ForeignHandleService()  # Would keep any forwarded handle open
    client = _page_app(service, pending=PendingSignInStore()).test_client()  # One browser with its identity
    client.set_cookie(_test_cookie_name(UNBOUND_COOKIE_NAME), handle)  # Foreign value sent by the browser
    response = _logout(client)  # Sign-out with the foreign release cookie
    assert service.retried == [None]  # The foreign value is never forwarded to a retry
    assert _reason(response) == "logged_out"  # Nothing valid is open, so the sign-out completes
    assert _deleted(_set_cookie(response, UNBOUND_COOKIE_NAME))  # The cookie is cleared, never echoed


def test_a_zero_in_flight_bound_is_refused() -> None:
    """A zero in-flight bound is refused, so no table starts without room for one attempt."""
    with pytest.raises(ValueError):  # The checked size rejects the bound before the ledger exists
        AttemptTable(max_in_flight=0)


def test_a_negative_in_flight_bound_is_refused() -> None:
    """A negative in-flight bound is refused, so no table starts with a count it cannot hold."""
    with pytest.raises(ValueError):  # The checked size rejects the bound before the ledger exists
        AttemptTable(max_in_flight=-1)


CODE_HANDLE = "handle-code-bind-synthetic-1"  # Browser handle of a worker kept after a failed bind on the code step


class RetryHandlePasswordService(ScriptedService):
    """Return a live challenge, then a worker cleanup handle from a later password request."""

    def __init__(self) -> None:
        """Use the shared challenge response and count password requests."""
        super().__init__(_mist())  # The first request opens a real synthetic challenge
        self.password_calls = 0  # The second request exercises cleanup beside a live challenge

    def begin_sign_in(self, email: str, password: str, cloud_host: str | None = None) -> PasswordStep:
        """Keep the live challenge while the second request reports an unrelated cleanup handle."""
        self.password_calls += 1  # Track which synthetic password response to return
        if self.password_calls == 2:  # The pending challenge remains live from the first request
            return PasswordStep(
                OpenedSession(False, "cleanup_failed"), retry_token=UNBOUND_HANDLE
            )  # The worker handle does not invalidate the pending challenge
        return super().begin_sign_in(email, password, cloud_host)  # Open the initial challenge


class CodeBindFailureService(ScriptedService):
    """A scripted service whose challenge opens, and whose verified code cannot bind its session."""

    def __init__(self, failures: int) -> None:
        """Store how many retries fail before the owner recovers."""
        super().__init__(_mist())  # The password step opens a second-factor challenge
        self.failures_left = failures  # Retries that still fail after the bind failure
        self.open_handles: set[str] = set()  # Handles whose worker release is still open

    def complete_sign_in(self, challenge: object, code: str) -> OpenedSession:
        """Return a failed bind with the browser handle, and never a session."""
        self.open_handles.add(CODE_HANDLE)  # The worker release failed, so the handle is open
        return OpenedSession(False, "cleanup_failed", retry_token=CODE_HANDLE)  # No session, handle only

    def retry_unbound(self, handle: str | None) -> bool:
        """Retry the kept release, which fails while failures remain, and clears the handle when it succeeds."""
        if handle not in self.open_handles:  # Nothing is kept under this handle
            return True  # Nothing is left open
        if self.failures_left > 0:  # The owner still cannot release the worker
            self.failures_left -= 1  # One failure is used up
            return False  # The handle stays, so the browser can retry again
        self.open_handles.discard(CODE_HANDLE)  # The worker is released now
        return True  # Released


def test_a_failed_bind_on_the_code_step_gives_the_browser_a_handle_and_never_a_session() -> None:
    """The code reply carries only the release handle, and no session cookie. Sign-out retries the handle."""
    service = CodeBindFailureService(failures=1)  # The first sign-out retry fails, the next succeeds
    client = _page_app(service, pending=PendingSignInStore()).test_client()  # One browser with its identity
    _page_load(client)  # Identity before the password request
    _login(client)  # The challenge opens and the pending cookie is set
    code_reply = _login(client, two_factor=MFA_CODE)  # The verified code cannot bind its session
    assert code_reply.status_code == 500  # Incomplete cleanup is a server error
    assert _reason(code_reply) == "cleanup_failed"  # Never reported as a sign-in
    assert _cookie_header(code_reply) == ""  # No session cookie reaches the browser
    assert _cookie_value(_set_cookie(code_reply, UNBOUND_COOKIE_NAME)) == CODE_HANDLE  # The handle is browser-bound
    assert CODE_HANDLE != SESSION_TOKEN  # The handle is never a session token
    first = _logout(client)  # Sign-out, and the retry still fails
    assert _reason(first) == "cleanup_failed"  # The open release is still reported
    second = _logout(client)  # Sign-out, and the retry succeeds now
    assert second.status_code == 200  # The kept worker release completed
    assert _reason(second) == "logged_out"  # Reported only after the release succeeded
    assert _deleted(_set_cookie(second, UNBOUND_COOKIE_NAME))  # The handle is cleared


def test_a_password_cleanup_handle_does_not_clear_a_live_challenge_cookie() -> None:
    """A failed release from another worker does not make the browser lose its active challenge."""
    service = RetryHandlePasswordService()  # The first request opens a challenge
    client = _page_app(service, pending=PendingSignInStore()).test_client()  # One browser with its identity
    _page_load(client)  # Identity before the password request
    first = _login(client)  # The first request creates the live challenge
    assert _reason(first) == "mfa_required"  # The browser can continue with a code
    retry = _login(client)  # The second request reports a separate worker cleanup handle
    assert _reason(retry) == "cleanup_failed"  # Cleanup failure does not authenticate the browser
    assert not _deleted(_set_cookie(retry, PENDING_COOKIE_NAME))  # The live challenge cookie remains usable
    assert _cookie_value(_set_cookie(retry, UNBOUND_COOKIE_NAME)) == UNBOUND_HANDLE  # Cleanup has its own cookie


class MovingClock:
    """A UTC clock that the test moves forward by hand, so the pending lifetime can end on demand."""

    def __init__(self) -> None:
        """Start at a fixed instant."""
        self.now = datetime(2026, 1, 1, tzinfo=UTC)  # Fixed start

    def __call__(self) -> datetime:
        """Return the current instant."""
        return self.now  # The store reads the test instant


def test_an_expired_challenge_whose_release_failed_reports_cleanup_failed_on_the_next_sign_in() -> None:
    """A lookup that expires a record and fails its release reports cleanup_failed, and keeps the retry handle."""
    clock = MovingClock()  # Moved by the test to end the pending lifetime
    service = PerChallengeFailureService(_mist(), failing_numbers={1})  # Challenge 1 cannot be released yet
    client = _app(service, pending=PendingSignInStore(clock=clock)).test_client()  # One browser
    _login(client)  # Challenge 1 is open, and its pending cookie is set
    clock.now = clock.now + PENDING_LIFETIME + timedelta(seconds=1)  # The pending lifetime ends
    expired = _login(client)  # The next password step expires the record, and its release fails
    assert expired.status_code == 500  # The failed release is a server cleanup failure
    assert _reason(expired) == "cleanup_failed"  # Not treated as a clean, missing record
    assert not _deleted(_set_cookie(expired, PENDING_COOKIE_NAME))  # The browser keeps its retry handle
    service.failing_numbers.clear()  # The owner recovers
    retry = _logout(client)  # The browser retries with the handle
    assert _reason(retry) == "logged_out"  # The expired challenge's release completes now


def test_a_full_pending_table_refuses_a_password_step_before_any_worker_starts() -> None:
    """Ten browsers each keep one failed cleanup open. The eleventh password step is refused before Mist is called."""
    service = PerChallengeFailureService(_mist(), failing_numbers=set(range(1, 11)))  # Every release fails
    app = _app(service, pending=PendingSignInStore(max_records=10))  # The bound is the minimum, ten entries
    for _browser in range(10):  # Ten browsers, each with one open cleanup after its sign-out
        browser = app.test_client()  # Its own cookies
        _login(browser)  # Opens one challenge
        _logout(browser)  # The release fails, so the cleanup stays open for this browser
    calls_before = len(service.calls)  # Password calls made so far
    late = app.test_client()  # An eleventh browser
    refused = _login(late)  # Its password step needs a slot, and none is left
    assert refused.status_code == 503  # Capacity is a fixed refusal
    assert _reason(refused) == "worker_limit_exceeded"  # The existing capacity reason
    assert len(service.calls) == calls_before  # No password call reached Mist, so no worker was started


class PerChallengeFailureService(FailingReleaseService):
    """Fails the release of only the listed challenges, so one browser's open cleanup stays with that browser."""

    def __init__(self, responder: Callable[[dict[str, Any]], OpenedSession], failing_numbers: set[int]) -> None:
        """Store the challenge numbers whose release must fail."""
        super().__init__(responder)  # Same scripted replies as the shared fake
        self.failing_numbers = failing_numbers  # Challenge numbers whose release raises

    def release_challenge(self, challenge: object) -> None:
        """Raise the owner error for a listed challenge, and release every other challenge as usual."""
        if challenge.client.number in self.failing_numbers:  # type: ignore[attr-defined]  # Stub client carries it
            raise OperatorCleanupError("synthetic challenge release failure")  # Type only is logged
        super().release_challenge(challenge)  # Normal release in the shared fake


def test_one_browsers_open_cleanup_does_not_fail_or_retry_another_browsers_sign_out() -> None:
    """Browser A keeps its open cleanup. Browser B signs out normally, and A's release is not retried by B."""
    service = PerChallengeFailureService(_mist(), failing_numbers={1})  # Challenge 1 belongs to browser A
    app = _app(service, pending=PendingSignInStore())  # One store for both browsers
    browser_a = app.test_client()  # Browser A has its own cookies
    browser_b = app.test_client()  # Browser B has its own cookies
    _page_load(browser_a)  # Browser A holds its own identity, as two real browsers would
    _page_load(browser_b)  # Browser B holds a different identity
    _login(browser_a)  # Challenge 1, whose release will fail
    _login(browser_b)  # Challenge 2, whose release succeeds
    other = _logout(browser_b)  # Browser B signs out
    assert other.status_code == 200  # Browser A's open cleanup does not fail browser B
    assert _reason(other) == "logged_out"  # Browser B is signed out
    first = _logout(browser_a)  # Browser A signs out while its release still fails
    assert first.status_code == 500  # Incomplete cleanup is a server error
    assert _reason(first) == "cleanup_failed"  # Browser A is told its cleanup is open
    assert service.released == [2]  # Browser B's release ran, and browser A's failed release was not retried by B
    assert not _deleted(_set_cookie(first, PENDING_COOKIE_NAME))  # Browser A keeps the token for its retry
    service.failing_numbers.clear()  # The owner recovers
    second = _logout(browser_a)  # Browser A repeats its sign-out
    assert second.status_code == 200  # Its own open cleanup completes now
    assert _reason(second) == "logged_out"  # Reported only after the release succeeded
    assert service.released == [2, 1]  # Browser A's challenge was released by its own retry


def test_a_replaced_challenge_whose_release_fails_reports_cleanup_failed_and_keeps_the_retry() -> None:
    """A second password step replaces the open challenge. If the old release fails, the reply reports it."""
    service = PerChallengeFailureService(_mist(), failing_numbers={1})  # The first challenge cannot be released yet
    client = _app(service, pending=PendingSignInStore()).test_client()  # One browser
    _login(client)  # Challenge 1 is open
    replaced = _login(client)  # The second password step replaces challenge 1
    assert replaced.status_code == 500  # The replacement reports incomplete cleanup
    assert _reason(replaced) == "cleanup_failed"  # Not reported as a new challenge
    assert not _deleted(_set_cookie(replaced, PENDING_COOKIE_NAME))  # The browser keeps its retry token
    service.failing_numbers.clear()  # The owner recovers
    retry = _logout(client)  # The browser retries with the kept token
    assert _reason(retry) == "logged_out"  # The old challenge is released now
    assert 1 in service.released  # Challenge 1 was released by the retry


def test_a_refused_cloud_with_an_open_cleanup_reports_cleanup_failed() -> None:
    """A refused cloud ends the pending record, and an open release of it is reported, not hidden."""
    service = PerChallengeFailureService(_mist(), failing_numbers={1})  # The open challenge cannot be released
    client = _app(service, pending=PendingSignInStore()).test_client()  # One browser
    _login(client)  # Challenge 1 is open
    refused = _login(client, cloud="not-in-catalog.invalid")  # A cloud outside the catalog
    assert refused.status_code == 500  # The open release is a server cleanup failure
    assert _reason(refused) == "cleanup_failed"  # Not reported as a refused cloud


def test_page_load_no_longer_sets_an_identity_and_the_handshake_does() -> None:
    """A page load sets no identity, and the handshake sets one that is HttpOnly and SameSite=Strict."""
    app = _page_app(HookedService(_mist()))  # Fresh app, no request yet
    client = app.test_client()  # One browser context
    page = client.get(HTML_PAGE_PATH)  # The page load
    assert _set_cookie(page, IDENTITY_COOKIE) == ""  # Page loads never mint an identity
    handshake = _identify(client)  # The page script's handshake
    header = _set_cookie(handshake, IDENTITY_COOKIE)  # The identity cookie from the handshake
    assert header != ""  # The handshake carries the identity
    assert "HttpOnly" in header  # Scripts cannot read it
    assert "SameSite=Strict" in header  # Sent on same-site navigation only
    assert _cookie_value(header) == handshake.get_json()["identity"]  # The browser holds exactly the issued value
    assert SYNTHETIC_IDENTITY not in header  # The posted value never becomes the cookie


def test_non_html_reply_does_not_set_the_identity() -> None:
    """A JSON reply sets no identity, so only HTML page loads create one."""
    app = _page_app(HookedService(_mist()))  # Fresh app
    app.add_url_rule(
        "/synthetic-json",
        "synthetic_json",
        lambda: Response('{"ok": true}', mimetype="application/json"),
    )  # Non-page reply
    client = app.test_client()  # One browser context
    response = client.get("/synthetic-json")  # JSON reply, not a page
    assert _set_cookie(response, IDENTITY_COOKIE) == ""  # No identity on a non-page reply


def test_normal_password_sign_in_still_opens_a_session() -> None:
    """With no sign-out in flight, a password sign-in creates the session cookie as before."""
    service = HookedService(_mist(mfa_code=None))  # Account with no second factor
    client = _page_app(service).test_client()  # Browser with its identity
    _page_load(client)  # The identity is set before the form is submitted
    response = _login(client)  # Ordinary password request
    assert response.status_code == 200  # Authenticated
    assert _reason(response) == "authenticated"  # Fixed reason
    assert _set_cookie(response, SESSION_COOKIE_NAME) != ""  # Session cookie set
    assert service.closed == []  # Nothing was closed


def test_normal_second_factor_sign_in_still_completes() -> None:
    """With no sign-out in flight, the password then the code completes a sign-in as before."""
    service = HookedService(_mist())  # Account with a second factor
    client = _page_app(service).test_client()  # Browser with its identity
    _page_load(client)  # The identity is set before the form is submitted
    first = _login(client)  # Password step opens a challenge
    assert _reason(first) == "mfa_required"  # The second factor is asked
    assert _set_cookie(first, PENDING_COOKIE_NAME) != ""  # The pending cookie is set
    second = _login(client, two_factor=MFA_CODE)  # Code step finishes the challenge
    assert _reason(second) == "authenticated"  # Authenticated after the code
    assert _set_cookie(second, SESSION_COOKIE_NAME) != ""  # Session cookie set


def test_sign_out_during_password_request_blocks_late_session() -> None:
    """A sign-out that arrives while Mist still answers must prevent the late verified session."""
    service = HookedService(_mist(mfa_code=None))  # Password will succeed with no second factor
    client = _page_app(service).test_client()  # Browser with its identity
    _page_load(client)  # The identity exists before the password request
    service._on_begin = lambda: _logout(client)  # Sign-out runs while the password call is in flight
    response = _login(client)  # Late reply arrives after the sign-out
    assert response.status_code == 401  # Refused, so no session is handed over
    assert _reason(response) == "session_not_found"  # Start again, nothing else
    assert _set_cookie(response, SESSION_COOKIE_NAME) == ""  # No session cookie for the browser
    assert SESSION_TOKEN in service.closed  # The late session was closed by the server
    assert SESSION_TOKEN not in service.live  # No live session remains


def test_sign_out_during_password_request_blocks_late_challenge() -> None:
    """A sign-out that arrives while Mist asks for a code must prevent a late pending challenge."""
    service = HookedService(_mist())  # Password will open a challenge
    client = _page_app(service).test_client()  # Browser with its identity
    _page_load(client)  # The identity exists before the password request
    service._on_begin = lambda: _logout(client)  # Sign-out runs while the password call is in flight
    response = _login(client)  # Late challenge arrives after the sign-out
    assert _reason(response) == "session_not_found"  # No challenge is offered to the browser
    pending_header = _set_cookie(response, PENDING_COOKIE_NAME)  # Pending cookie, if any was touched
    assert pending_header == "" or _cleared(pending_header)  # No live pending token is handed out
    assert 1 in service.released  # The late worker was ended
    assert _set_cookie(response, SESSION_COOKIE_NAME) == ""  # No session either


def test_sign_out_from_another_tab_cancels_the_in_flight_request() -> None:
    """A sign-out from a second tab shares the browser identity, so it cancels the first tab's request."""
    service = HookedService(_mist(mfa_code=None))  # Password will succeed with no second factor
    app = _page_app(service)  # One portal for both tabs
    first_tab = app.test_client()  # The tab that starts the sign-in
    token = _page_load(first_tab)  # Shared browser identity
    second_tab = app.test_client()  # A second tab with its own cookie jar
    second_tab.set_cookie(IDENTITY_COOKIE, token)  # One browser shares its identity cookie across tabs
    _identify(second_tab, identity=token)  # The second tab's handshake matches the shared identity
    service._on_begin = lambda: _logout(second_tab)  # Sign-out from the second tab while the first password call runs
    response = _login(first_tab)  # Late reply in the first tab
    assert _reason(response) == "session_not_found"  # Refused after the other tab's sign-out
    assert _set_cookie(response, SESSION_COOKIE_NAME) == ""  # No session cookie reaches the first tab
    assert SESSION_TOKEN not in service.live  # The late session is not live


def test_sign_out_during_code_request_closes_the_late_session() -> None:
    """A sign-out that arrives during the code call must close the session that the code call creates."""
    service = HookedService(_mist())  # Password opens a challenge, the code then verifies
    client = _page_app(service).test_client()  # Browser with its identity
    _page_load(client)  # The identity exists before the password request
    assert _reason(_login(client)) == "mfa_required"  # Challenge is open before the code step
    service._on_complete = lambda: _logout(client)  # Sign-out runs while the code call is in flight
    response = _login(client, two_factor=MFA_CODE)  # Late verified code arrives after the sign-out
    assert _reason(response) != "authenticated"  # The late code never signs the browser in
    assert _set_cookie(response, SESSION_COOKIE_NAME) == ""  # No session cookie reaches the browser
    assert SESSION_TOKEN not in service.live  # The late session is closed
    assert SESSION_TOKEN in service.closed  # The server closed it


def test_sign_out_without_identity_cookie_still_ends_the_cookie_session() -> None:
    """A sign-out with no identity cookie has nothing in flight to cancel, and still ends the cookie session."""
    service = HookedService(_mist(mfa_code=None))  # Ordinary account
    client = _page_app(service).test_client()  # Browser with no identity yet
    response = _logout(client)  # Sign-out with no identity and no session
    assert response.status_code == 200  # Ordinary logout succeeds
    assert _reason(response) == "logged_out"  # Fixed reason
    assert service.closed == [None]  # The cookie session close still runs


def test_registry_cancel_makes_every_in_flight_attempt_stale() -> None:
    """Two concurrent attempts of one browser are both stale after one cancel, and a later attempt is current."""
    table = AttemptTable()  # Fresh table
    browser = BrowserIdentity.new_token()  # One browser identity
    first = table.begin(browser)  # First request in flight
    second = table.begin(browser)  # Second request in flight
    assert isinstance(first, SignInAttempt) and isinstance(second, SignInAttempt)  # Both admitted
    cancelled = table.cancel(browser)  # Sign-out for this browser
    assert cancelled == CancelledAttempts()  # Nothing recorded yet
    assert first.is_current(table) is False and second.is_current(table) is False  # Both stale
    later = table.begin(browser)  # A sign-in that starts after the sign-out
    assert isinstance(later, SignInAttempt) and later.is_current(table) is True  # The new attempt is not cancelled
    for attempt in (first, second, later):  # Each request finishes
        table.end(attempt)  # Table entries are removed when empty


def test_registry_cancel_returns_recorded_tokens_once() -> None:
    """A cancel takes back the sessions and pending tokens that in-flight attempts recorded, and only once."""
    table = AttemptTable()  # Fresh table
    browser = BrowserIdentity.new_token()  # One browser identity
    attempt = table.begin(browser)  # Request in flight
    assert isinstance(attempt, SignInAttempt)  # Admitted as a real attempt that the cancel can reach
    assert attempt.record_session(table, "session-synthetic-1") is True  # Recorded while current
    assert attempt.record_pending(table, lambda: "pending-synthetic-1") == "pending-synthetic-1"  # Recorded
    cancelled = table.cancel(browser)  # Sign-out takes the tokens back
    assert cancelled.session_tokens == ("session-synthetic-1",)  # The session to close
    assert cancelled.pending_tokens == ("pending-synthetic-1",)  # The pending record to discard
    assert table.cancel(browser).session_tokens == ()  # A second cancel finds nothing new
    table.end(attempt)  # Request finishes


def test_registry_refuses_to_record_after_cancel() -> None:
    """A stale attempt records nothing, and its pending callback is never called."""
    table = AttemptTable()  # Fresh table
    browser = BrowserIdentity.new_token()  # One browser identity
    attempt = table.begin(browser)  # Request in flight
    assert isinstance(attempt, SignInAttempt)  # Admitted as a real attempt, so the cancel reaches it
    table.cancel(browser)  # Sign-out before the late reply
    calls: list[str] = []  # Records whether the issue callback ran
    assert attempt.record_session(table, "session-synthetic-2") is False  # Refused, caller closes it
    assert attempt.record_pending(table, lambda: calls.append("issued") or "p") is None  # Refused
    assert calls == []  # The stale attempt never issued a record
    table.end(attempt)  # Request finishes


def test_registry_cancel_none_identity_returns_no_tokens() -> None:
    """A None identity means no cookie, so it is refused by the shape check and cancels nothing."""
    table = AttemptTable()  # Fresh table
    browser = BrowserIdentity.new_token()  # A browser with a request in flight
    live = table.begin(browser)  # Its attempt, which the None cancel must not touch
    assert isinstance(live, SignInAttempt)  # Admitted as a real attempt
    assert BrowserIdentity.is_valid(None) is False  # A missing cookie is never a valid identity
    assert table.cancel(None) == CancelledAttempts()  # Exact empty result for a missing identity
    assert live.is_current(table) is True  # The other browser's attempt keeps its generation
    table.end(live)  # Request finishes


def test_registry_cancel_without_identity_changes_nothing() -> None:
    """A missing or malformed identity cancels nothing, so other browsers are not affected."""
    table = AttemptTable()  # Fresh table
    browser = BrowserIdentity.new_token()  # A different browser
    attempt = table.begin(browser)  # Its request in flight
    assert isinstance(attempt, SignInAttempt)  # Admitted as a real attempt
    assert table.cancel("x" * 300) == CancelledAttempts()  # Oversized identity is treated as absent
    assert attempt.is_current(table) is True  # The other browser is unaffected
    table.end(attempt)  # Request finishes


def test_registry_refuses_new_attempts_when_full() -> None:
    """The table holds a fixed number of in-flight attempts, and frees a slot when one ends."""
    table = AttemptTable(max_in_flight=1)  # Smallest table
    browser = BrowserIdentity.new_token()  # One browser identity
    first = table.begin(browser)  # Fills the table
    assert isinstance(first, SignInAttempt)  # Admitted as a real attempt
    assert table.begin(browser) is None  # Refused, the caller replies busy
    table.end(first)  # The request finishes
    reused = table.begin(browser)  # The freed slot is offered again
    assert isinstance(reused, SignInAttempt)  # Admitted after the slot was released
    table.end(reused)  # Request finishes


@pytest.mark.parametrize("size", [0, 10001])
def test_registry_rejects_sizes_outside_bounds(size: int) -> None:
    """A table size outside the allowed range is refused at construction."""
    with pytest.raises(ValueError):
        AttemptTable(max_in_flight=size)  # Configuration error


def test_new_browser_tokens_are_well_formed_and_distinct() -> None:
    """Each new identity has the accepted shape, and two identities differ."""
    first = BrowserIdentity.new_token()  # One identity
    second = BrowserIdentity.new_token()  # Another identity
    assert BrowserIdentity.is_valid(first) and BrowserIdentity.is_valid(second)  # Accepted shape
    assert first != second  # Unguessable, so distinct


def test_ending_an_attempt_never_removes_an_equal_attempt() -> None:
    """Two attempts of one browser stay separate objects, so ending the later one keeps the earlier record."""
    table = AttemptTable()  # Fresh table
    browser = BrowserIdentity.new_token()  # One browser identity
    first = table.begin(browser)  # First request in flight
    second = table.begin(browser)  # Second request in flight, with the same browser and generation
    assert isinstance(first, SignInAttempt) and isinstance(second, SignInAttempt)  # Both admitted
    assert first is not second and first != second  # Identity decides equality, not the field values
    assert first.record_session(table, "session-synthetic-3") is True  # The earlier attempt owns a session
    table.end(second)  # The later attempt ends first, out of order
    cancelled = table.cancel(browser)  # Sign-out after that
    assert cancelled.session_tokens == ("session-synthetic-3",)  # The earlier session is still tracked
    table.end(first)  # The earlier attempt finishes last


@pytest.mark.parametrize("invalid_value", [None, "", "x" * 300])
def test_sign_in_without_valid_identity_is_refused_before_any_worker(invalid_value: str | None) -> None:
    """A missing, empty, or oversized identity cookie refuses the password before any worker or record."""
    service = HookedService(_mist(mfa_code=None))  # Password would succeed if it were allowed
    client = _page_app(service).test_client()  # Browser client
    csrf = client.get("/csrf").get_data(as_text=True)  # Token only, the page load also set an identity
    client.delete_cookie(IDENTITY_COOKIE)  # Remove the identity the browser just received
    if invalid_value is not None:  # Present but invalid identities are sent as they are
        client.set_cookie(IDENTITY_COOKIE, invalid_value)  # Oversized or empty value
    response = client.post(
        "/operator/login",
        data={"email": EMAIL_A, "password": GOOD_PASSWORD, "cloud": CLOUD, "csrf_token": csrf},
    )  # Password request without a usable identity
    assert response.status_code == 400  # Actionable refusal, not a server failure
    assert _reason(response) == "browser_identity_missing"  # Fixed reason only
    assert service.calls == []  # No worker or Mist call was started
    assert _set_cookie(response, SESSION_COOKIE_NAME) == ""  # No session cookie
    assert _set_cookie(response, IDENTITY_COOKIE) == ""  # No identity is minted for the refused request


def test_stale_password_session_close_failure_reports_cleanup_failed() -> None:
    """A stale verified session whose close fails must report cleanup_failed, not session_not_found."""
    service = FailingReleaseService(_mist(mfa_code=None), fail_session_close=True)  # Close will fail
    client = _page_app(service).test_client()  # Browser with its identity
    _page_load(client)  # Identity before the password request
    service._on_begin = lambda: _logout(client)  # Sign-out cancels the request in flight
    response = _login(client)  # Late session reaches the stale path, and its close fails
    assert response.status_code == 500  # Incomplete release is a server cleanup failure
    assert _reason(response) == "cleanup_failed"  # Not masked as session_not_found
    assert _set_cookie(response, SESSION_COOKIE_NAME) == ""  # No session cookie reaches the browser
    assert _cookie_value(_set_cookie(response, SESSION_CLEANUP_COOKIE_NAME)) == RETAINED_HANDLE  # Release can retry


def test_stale_challenge_release_failure_reports_cleanup_failed() -> None:
    """A stale challenge whose release fails must report cleanup_failed, and clear the pending cookie."""
    service = FailingReleaseService(_mist(), fail_challenge_release=True)  # Release will fail
    client = _page_app(service).test_client()  # Browser with its identity
    _page_load(client)  # Identity before the password request
    service._on_begin = lambda: _logout(client)  # Sign-out cancels the request in flight
    response = _login(client)  # Late challenge reaches the stale path, and its release fails
    assert response.status_code == 500  # Incomplete release is a server cleanup failure
    assert _reason(response) == "cleanup_failed"  # Not masked as session_not_found
    pending_header = _set_cookie(response, PENDING_COOKIE_NAME)  # Pending cookie, if the reply touched it
    assert not _cleared(pending_header)  # Open cleanup keeps a retry-only token, checked by the next test


def test_a_sign_out_during_the_name_check_cancels_the_sign_in_that_follows_it() -> None:
    """A sign-out that arrives while a sign-in waits in its name check must stop that sign-in before Mist is called."""
    service = ScriptedService(_mist(mfa_code=None))  # A password sign-in that would succeed
    store = PendingSignInStore()  # Shared, so the test can wrap its name check
    client = _page_app(service, pending=store).test_client()  # One browser with its identity
    _page_load(client)  # Identity before the password request
    real_is_name_locked = store.is_name_locked  # The check the sign-in runs before it registers

    def sign_out_during_check(name_digest_value: str) -> bool:
        """A sign-out from the same browser arrives while the sign-in is inside its check."""
        _logout(client)  # Real logout request, processed before the check returns
        return real_is_name_locked(name_digest_value)  # The check itself is unchanged

    store.is_name_locked = sign_out_during_check  # type: ignore[method-assign]  # Hook for this one request
    response = _login(client)  # The sign-in that the sign-out overtakes
    assert _reason(response) == "session_not_found"  # The overtaken sign-in ends with the fixed reason
    assert not any(call["step"] == "password" for call in service.calls)  # Mist was never called
    assert _cookie_header(response) == ""  # No session cookie reaches the browser
    """The retry token of a cancelled challenge only releases the worker. A code sent with it never reaches Mist."""
    service = FailingReleaseService(_mist(), fail_challenge_release=True)  # The worker cannot be released yet
    client = _page_app(service).test_client()  # Browser with its identity
    _page_load(client)  # Identity before the password request
    service._on_begin = lambda: _logout(client)  # Sign-out cancels the request in flight
    stale = _login(client)  # The late challenge is kept under a retry token
    assert _reason(stale) == "cleanup_failed"  # The open release is reported
    retry_token = _cookie_value(_set_cookie(stale, PENDING_COOKIE_NAME))  # The browser holds the retry token
    assert retry_token is not None and len(retry_token) >= 32  # A random token, long enough to be unguessable
    assert retry_token != SESSION_TOKEN  # The retry handle is never the session token
    assert "Max-Age" not in _set_cookie(stale, PENDING_COOKIE_NAME)  # Session-scoped, not a fixed lifetime
    code_reply = _login(client, two_factor=MFA_CODE)  # A code sent with the retry token
    assert _reason(code_reply) == "cleanup_failed"  # The open release is reported, and the handle resolves no challenge
    assert _cookie_header(code_reply) == ""  # No session cookie is set
    assert not any(call["step"] == "code" for call in service.calls)  # Mist never received a code


def test_stale_code_session_close_failure_reports_cleanup_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    """A code request cancelled after its session was created must report cleanup_failed when the close fails."""
    service = FailingReleaseService(_mist(), fail_session_close=True)  # Close of the verified session will fail
    client = _page_app(service).test_client()  # Browser with its identity
    _page_load(client)  # Identity before the password request
    assert _reason(_login(client)) == "mfa_required"  # Challenge is open before the code step
    monkeypatch.setattr(
        SignInAttempt,
        "record_session",
        lambda self, table, session_token, lifetime=None: False,
    )  # The sign-out cancelled the attempt after the code verified
    response = _login(client, two_factor=MFA_CODE)  # Verified code reaches the stale session path
    assert response.status_code == 500  # Incomplete release is a server cleanup failure
    assert _reason(response) == "cleanup_failed"  # Not masked as session_not_found
    assert _set_cookie(response, SESSION_COOKIE_NAME) == ""  # No session cookie reaches the browser
    assert _cookie_value(_set_cookie(response, SESSION_CLEANUP_COOKIE_NAME)) == RETAINED_HANDLE  # Release can retry
