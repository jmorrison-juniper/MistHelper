"""Deterministic synthetic tests for the response-delivery race, where sign-out finishes before a sign-in reply arrives.

The table tests move a fake clock by hand and cover saturation, expiry, and late replies. The route tests run one
sign-out after the login view has built its reply, which is the window where the reply is not yet delivered.
No test sends a live Mist request.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from hashlib import sha256  # Match the session store's digest key
from typing import Any

import pytest
from flask import Flask, request

from src.mist.access.auth.operator.login.login_policy import (
    PENDING_COOKIE_NAME,
    PENDING_LIFETIME,
    PendingCapacityError,
    PendingSignInStore,
)
from src.mist.access.auth.operator.sessions.browser_attempts.attempt import CancelledAttempts, SignInAttempt
from src.mist.access.auth.operator.sessions.browser_attempts.identity import BrowserIdentity
from src.mist.access.auth.operator.sessions.browser_attempts.retained import RetentionPolicy
from src.mist.access.auth.operator.sessions.browser_attempts.table import AttemptTable
from src.mist.access.auth.operator.sessions.session_store import OPERATOR_SESSIONS_MAX, SESSION_COOKIE_NAME
from tests.unit.mist_access_auth_operator.login.test_operator_web import (
    CLOUD,
    EMAIL_A,
    GOOD_PASSWORD,
    MFA_CODE,
    SESSION_TOKEN,
    ScriptedService,
    _app,
    _cookie_value,
    _csrf,
    _identify,
    _login,
    _mist,
    _set_cookie,
)

LOGIN_PATH = "/operator/login"  # Route whose reply the sign-out overtakes
LOGOUT_PATH = "/operator/logout"  # Route that ends the sign-out
START = datetime(2026, 1, 1, tzinfo=UTC)  # Fixed instant for every table test
TEN_MINUTES = timedelta(minutes=10)  # The window that the rejected design used, kept here as a late-reply probe
SESSION_HOURS = timedelta(hours=2)  # A session lifetime that the caller states to the table
PENDING_RETENTION = RetentionPolicy.standard(lambda: START).pending_retention  # Production pending retention
MAX_PER_BROWSER = RetentionPolicy.standard(lambda: START).max_per_browser  # Production per-browser bound


def _policy(clock: MovableClock, max_total: int) -> RetentionPolicy:
    """Return a policy on the fake clock, with the production pending retention and a chosen table-wide bound."""
    return RetentionPolicy(
        clock=clock,
        pending_retention=PENDING_RETENTION,
        max_per_browser=MAX_PER_BROWSER,
        max_total=max_total,
    )


class MovableClock:
    """A UTC clock that each test moves forward by hand."""

    def __init__(self) -> None:
        """Start at a fixed instant."""
        self.now = START  # Current instant

    def __call__(self) -> datetime:
        """Return the current instant."""
        return self.now  # The table reads this value

    def advance(self, delta: timedelta) -> None:
        """Move the clock forward."""
        self.now = self.now + delta  # Explicit forward movement


def _admitted(table: AttemptTable, browser: str) -> SignInAttempt:
    """Begin one attempt and fail the test when the table refuses it."""
    attempt = table.begin(browser)  # One request in flight
    assert isinstance(attempt, SignInAttempt)  # Admitted as a real attempt
    return attempt  # The attempt the test drives


def _finish_with_session(
    table: AttemptTable,
    browser: str,
    token: str,
    lifetime: timedelta | None = None,
) -> None:
    """Keep one session on a request, then end the request, as the sign-in path does before the reply."""
    attempt = _admitted(table, browser)  # The request that verified the password
    assert attempt.record_session(table, token, lifetime) is True  # Kept while current and below the bounds
    table.end(attempt)  # The request ends before its reply is delivered


def test_a_sign_out_without_an_identity_cancels_nothing() -> None:
    """A sign-out with no browser identity takes back no session and no pending token, and cancels no attempt."""
    table = AttemptTable(clock=MovableClock())  # Table with a fixed clock
    assert table.cancel(None) == CancelledAttempts()  # Nothing is taken back, so the result is empty


def test_a_table_built_without_a_retention_policy_uses_the_standard_bounds() -> None:
    """A missing retention policy selects the standard bounds, so the table still admits a request."""
    table = AttemptTable(policy=None, clock=MovableClock())  # None selects the standard retention policy
    assert isinstance(table.begin(BrowserIdentity.new_token()), SignInAttempt)  # The request is admitted


def test_session_of_a_finished_attempt_is_taken_by_sign_out() -> None:
    """A session kept before the reply is delivered is still taken back by a sign-out after the attempt ends."""
    table = AttemptTable(clock=MovableClock())  # Table with a fixed clock
    browser = BrowserIdentity.new_token()  # One browser identity
    _finish_with_session(table, browser, "session-synthetic-delivery-1")  # Attempt ended, reply not yet delivered
    assert table.cancel(browser) == CancelledAttempts(("session-synthetic-delivery-1",), ())  # Taken back exactly


def test_one_browser_can_retain_every_operator_session_slot() -> None:
    """A browser can retain the same number of sessions that the session store accepts."""
    table = AttemptTable(clock=MovableClock())  # Production retention bounds with a stable clock
    browser = BrowserIdentity.new_token()  # One browser owns each session token
    tokens = tuple(
        f"session-synthetic-capacity-{index}" for index in range(OPERATOR_SESSIONS_MAX)
    )  # Cover every session slot
    for token in tokens:  # Every accepted session must remain available for sign-out
        _finish_with_session(table, browser, token)  # Keep one session after its request ends
    assert table.cancel(browser).session_tokens == tokens  # Sign-out can close every accepted session


def test_pending_of_a_finished_attempt_is_taken_by_sign_out() -> None:
    """A pending record issued before the reply is delivered is still taken back by a later sign-out."""
    table = AttemptTable(clock=MovableClock())  # Table with a fixed clock
    browser = BrowserIdentity.new_token()  # One browser identity
    attempt = _admitted(table, browser)  # The request that opened a challenge
    assert attempt.record_pending(table, lambda: "pending-synthetic-delivery-1") == "pending-synthetic-delivery-1"
    table.end(attempt)  # The request ends before its reply is delivered
    assert table.cancel(browser) == CancelledAttempts((), ("pending-synthetic-delivery-1",))  # Taken back exactly


def test_sign_out_takes_each_held_token_once() -> None:
    """A second sign-out finds nothing, so a held token is closed by one sign-out only."""
    table = AttemptTable(clock=MovableClock())  # Table with a fixed clock
    browser = BrowserIdentity.new_token()  # One browser identity
    _finish_with_session(table, browser, "session-synthetic-delivery-2")  # Held after the attempt ends
    assert table.cancel(browser).session_tokens == ("session-synthetic-delivery-2",)  # First sign-out takes it
    assert table.cancel(browser) == CancelledAttempts()  # Second sign-out finds nothing new


def test_session_without_a_lifetime_survives_a_late_reply_after_ten_minutes() -> None:
    """A session is still taken by a sign-out long after ten minutes, because only a release ends it."""
    clock = MovableClock()  # Fixed clock that the test moves
    table = AttemptTable(clock=clock)  # Table that uses the clock
    browser = BrowserIdentity.new_token()  # One browser identity
    _finish_with_session(table, browser, "session-synthetic-delivery-3")  # Kept with no stated lifetime
    clock.advance(TEN_MINUTES + timedelta(minutes=1))  # The late reply arrives after the old ten-minute window
    clock.advance(timedelta(days=2))  # Far beyond any short window, still before any release
    assert table.cancel(browser).session_tokens == ("session-synthetic-delivery-3",)  # Still closed by the sign-out


def test_session_with_a_lifetime_is_taken_until_that_lifetime_ends() -> None:
    """A session with a stated lifetime is taken just inside that lifetime, and not after it."""
    clock = MovableClock()  # Fixed clock that the test moves
    table = AttemptTable(clock=clock)  # Table that uses the clock
    inside = BrowserIdentity.new_token()  # A browser whose sign-out comes just inside the lifetime
    _finish_with_session(table, inside, "session-synthetic-delivery-4", SESSION_HOURS)  # Lifetime stated
    clock.advance(SESSION_HOURS - timedelta(seconds=1))  # One second before the lifetime ends
    assert table.cancel(inside).session_tokens == ("session-synthetic-delivery-4",)  # Still held
    outside = BrowserIdentity.new_token()  # A browser whose sign-out comes after the lifetime
    _finish_with_session(table, outside, "session-synthetic-delivery-5", SESSION_HOURS)  # Lifetime stated again
    clock.advance(SESSION_HOURS)  # The lifetime has ended, so the server session has ended too
    assert table.cancel(outside) == CancelledAttempts()  # No stale token is returned


def test_pending_is_held_for_its_retention_and_then_ends() -> None:
    """A pending record is held through its retention window, and no longer after it."""
    clock = MovableClock()  # Fixed clock that the test moves
    table = AttemptTable(clock=clock)  # Table that uses the clock
    browser = BrowserIdentity.new_token()  # One browser identity
    attempt = _admitted(table, browser)  # The request that opened a challenge
    assert attempt.record_pending(table, lambda: "pending-synthetic-delivery-2") == "pending-synthetic-delivery-2"
    table.end(attempt)  # The request ends before its reply is delivered
    clock.advance(PENDING_RETENTION - timedelta(seconds=1))  # Just inside the retention
    assert table.cancel(browser).pending_tokens == ("pending-synthetic-delivery-2",)  # Still held
    expired = BrowserIdentity.new_token()  # A browser whose record outlives its retention
    attempt = _admitted(table, expired)  # Another challenge
    assert attempt.record_pending(table, lambda: "pending-synthetic-delivery-3") == "pending-synthetic-delivery-3"
    table.end(attempt)  # The request ends
    clock.advance(PENDING_RETENTION)  # The record has expired at the store as well
    assert table.cancel(expired) == CancelledAttempts()  # No expired record is returned


def test_pending_issued_after_a_slow_issue_keeps_its_full_lifetime() -> None:
    """A pending record whose issue takes longer than the margin is still reachable for its full lifetime."""
    clock = MovableClock()  # Fixed clock that the slow issue moves
    table = AttemptTable(clock=clock)  # Table that uses the clock
    browser = BrowserIdentity.new_token()  # One browser identity
    attempt = _admitted(table, browser)  # The request that opens a challenge

    def slow_issue() -> str:
        """Create the record after a cleanup delay that is longer than the one-minute margin."""
        clock.advance(timedelta(minutes=7))  # The issue itself takes seven minutes, beyond the margin
        return "pending-synthetic-slow-issue"  # The record is created at the end of the delay

    assert attempt.record_pending(table, slow_issue) == "pending-synthetic-slow-issue"  # Issued and filled
    table.end(attempt)  # The request ends after the record exists
    clock.advance(PENDING_LIFETIME - timedelta(seconds=1))  # One second before the record's full lifetime ends
    assert table.cancel(browser).pending_tokens == ("pending-synthetic-slow-issue",)  # Still reachable by sign-out


def test_pending_is_released_once_its_lifetime_after_issue_ends() -> None:
    """A pending record stops being returned once its lifetime, counted from the issue, has ended."""
    clock = MovableClock()  # Fixed clock that the slow issue moves
    table = AttemptTable(clock=clock)  # Table that uses the clock
    browser = BrowserIdentity.new_token()  # One browser identity
    attempt = _admitted(table, browser)  # The request that opens a challenge

    def slow_issue() -> str:
        """Create the record after a cleanup delay longer than the margin."""
        clock.advance(timedelta(minutes=7))  # Long issue, beyond the margin
        return "pending-synthetic-slow-expired"  # Created at the end of the delay

    attempt.record_pending(table, slow_issue)  # Issued and filled
    table.end(attempt)  # The request ends
    clock.advance(PENDING_RETENTION)  # The lifetime plus margin, counted from the fill
    assert table.cancel(browser) == CancelledAttempts()  # Nothing is returned after the end


def test_retained_tokens_stay_with_their_own_browser() -> None:
    """A sign-out of one browser never takes the tokens of another browser."""
    table = AttemptTable(clock=MovableClock())  # Table with a fixed clock
    first_browser = BrowserIdentity.new_token()  # The browser that signs out
    second_browser = BrowserIdentity.new_token()  # A different browser
    _finish_with_session(table, second_browser, "session-synthetic-delivery-6")  # Held for the other browser
    assert table.cancel(first_browser) == CancelledAttempts()  # Nothing for this browser
    assert table.cancel(second_browser).session_tokens == ("session-synthetic-delivery-6",)  # Still held for it


def test_closed_session_digest_removes_only_that_session_entry() -> None:
    """A completed cleanup frees its session slot without removing pending or other browser tokens."""
    table = AttemptTable(clock=MovableClock())  # Table with a fixed clock
    browser = BrowserIdentity.new_token()  # Browser with the session and pending entry
    other_browser = BrowserIdentity.new_token()  # Separate browser whose session must remain held
    pending = _admitted(table, browser)  # Challenge token that successful session cleanup must not remove
    assert pending.record_pending(table, lambda: "pending-synthetic-close-digest") == "pending-synthetic-close-digest"
    table.end(pending)  # The challenge remains held after its request ends
    _finish_with_session(table, browser, "session-synthetic-released")  # Session selected for successful cleanup
    _finish_with_session(table, browser, "session-synthetic-retained")  # Different session for the same browser
    _finish_with_session(table, other_browser, "session-synthetic-other-browser")  # Another browser's session
    digest = sha256(b"session-synthetic-released").hexdigest()  # Same key as the session store
    table.discard_session_digest(digest)  # Successful cleanup removes only the matching session
    taken = table.cancel(browser)  # Sign-out takes the remaining entries for this browser
    assert taken == CancelledAttempts(("session-synthetic-retained",), ("pending-synthetic-close-digest",))
    assert table.cancel(other_browser).session_tokens == ("session-synthetic-other-browser",)  # Other owner remains


def test_per_browser_bound_refuses_a_new_session_and_keeps_every_held_one() -> None:
    """At the per-browser bound a new session is refused, and no held session is evicted to make room."""
    table = AttemptTable(clock=MovableClock())  # Table with a fixed clock
    browser = BrowserIdentity.new_token()  # One browser identity
    for number in range(MAX_PER_BROWSER):  # Fill this browser to its bound
        _finish_with_session(table, browser, f"session-synthetic-bound-{number}")  # Each one kept in order
    refused = _admitted(table, browser)  # One more request for the same browser
    assert refused.record_session(table, "session-synthetic-bound-refused") is False  # Fail closed, nothing kept
    table.end(refused)  # The refused request ends
    taken = table.cancel(browser).session_tokens  # What the sign-out receives
    assert taken == tuple(f"session-synthetic-bound-{number}" for number in range(MAX_PER_BROWSER))


def test_per_browser_bound_refuses_a_new_pending_before_any_record_is_issued() -> None:
    """At the per-browser bound a new pending record is refused before the issue callback runs."""
    table = AttemptTable(clock=MovableClock())  # Table with a fixed clock
    browser = BrowserIdentity.new_token()  # One browser identity
    for number in range(MAX_PER_BROWSER):  # Fill this browser to its bound
        _finish_with_session(table, browser, f"session-synthetic-pending-bound-{number}")  # Each one kept
    attempt = _admitted(table, browser)  # One more challenge for the same browser
    issued: list[str] = []  # Records whether the issue callback ran
    with pytest.raises(PendingCapacityError):  # The caller maps this to a capacity reply
        attempt.record_pending(table, lambda: issued.append("issued") or "pending-synthetic-refused")
    assert issued == []  # No record was issued, so nothing can reach the browser
    table.end(attempt)  # The refused request ends


def test_total_bound_refuses_a_new_browser_and_keeps_every_held_token() -> None:
    """At the table-wide bound a new browser is refused, and the held tokens of other browsers stay."""
    clock = MovableClock()  # Fixed clock for this table
    table = AttemptTable(policy=_policy(clock, max_total=2))  # Small table-wide bound for this test only
    first = BrowserIdentity.new_token()  # A browser that is already held
    second = BrowserIdentity.new_token()  # A second held browser
    _finish_with_session(table, first, "session-synthetic-total-0")  # Held
    _finish_with_session(table, second, "session-synthetic-total-1")  # Held, the table is now full
    third = BrowserIdentity.new_token()  # A new browser at the table-wide bound
    attempt = _admitted(table, third)  # Its request is admitted by the attempt table
    assert attempt.record_session(table, "session-synthetic-total-refused") is False  # Refused at the bound
    table.end(attempt)  # The refused request ends
    assert table.cancel(first).session_tokens == ("session-synthetic-total-0",)  # Held token was not evicted


def test_total_bound_refuses_a_new_pending_before_any_record_is_issued() -> None:
    """At the table-wide bound a new pending record is refused before the issue callback runs."""
    clock = MovableClock()  # Fixed clock for this table
    table = AttemptTable(policy=_policy(clock, max_total=1))  # One held entry fills the table
    _finish_with_session(table, BrowserIdentity.new_token(), "session-synthetic-total-2")  # Fills the table
    attempt = _admitted(table, BrowserIdentity.new_token())  # A challenge from a new browser
    issued: list[str] = []  # Records whether the issue callback ran
    with pytest.raises(PendingCapacityError):  # Capacity is reported before any record exists
        attempt.record_pending(table, lambda: issued.append("issued") or "pending-synthetic-total-refused")
    assert issued == []  # Nothing was issued
    table.end(attempt)  # The refused request ends


def test_failed_issue_returns_its_reserved_slot() -> None:
    """A pending issue that fails gives its reserved slot back, so the bound is not lost."""
    table = AttemptTable(clock=MovableClock())  # Table with a fixed clock
    browser = BrowserIdentity.new_token()  # One browser identity
    for number in range(MAX_PER_BROWSER - 1):  # Leave exactly one free slot
        _finish_with_session(table, browser, f"session-synthetic-slot-{number}")  # Each one kept
    attempt = _admitted(table, browser)  # The request whose issue fails

    def failing_issue() -> str:
        """Fail like a store that cannot create the record."""
        raise RuntimeError("synthetic issue failure")  # Synthetic, no secret involved

    with pytest.raises(RuntimeError):  # The original error reaches the caller
        attempt.record_pending(table, failing_issue)
    assert attempt.record_session(table, "session-synthetic-slot-last") is True  # The free slot is still there
    table.end(attempt)  # The request ends


def test_stale_attempt_keeps_nothing_after_a_sign_out() -> None:
    """A request that the sign-out cancelled cannot keep a token, so the late session is closed by its caller."""
    table = AttemptTable(clock=MovableClock())  # Table with a fixed clock
    browser = BrowserIdentity.new_token()  # One browser identity
    attempt = _admitted(table, browser)  # Request in flight
    table.cancel(browser)  # Sign-out before the late reply
    assert attempt.record_session(table, "session-synthetic-delivery-7") is False  # Refused, the caller closes it
    table.end(attempt)  # The request ends
    assert table.cancel(browser) == CancelledAttempts()  # Nothing was kept for a later sign-out to take


def _late_reply_app(service: Any, pending: PendingSignInStore) -> Flask:
    """Build the operator app with the same portal wiring as the other synthetic tests."""
    return _app(service, pending=pending)  # Shared wiring, with the pending store the test inspects


def _sign_out_once_after_login_reply(app: Flask, client: Any) -> dict[str, bool]:
    """Run one sign-out after the login view has built its reply and before the reply is delivered."""
    state = {"fired": False}  # Keeps the hook to one run, so the nested sign-out does not recurse

    @app.after_request
    def run_sign_out_in_delivery_window(response: Any) -> Any:
        """Send the sign-out after the login reply exists, so the reply is the late one."""
        if request.path == LOGIN_PATH and not state["fired"]:  # Only the first login reply
            state["fired"] = True  # Never run again for the nested sign-out
            client.post(LOGOUT_PATH, data={"csrf_token": _csrf(client, {})})  # Real sign-out request
        return response  # The login reply goes out after the sign-out has finished

    return state  # The test can read whether the sign-out ran


def _page(app: Flask) -> None:
    """Add the page that sets the browser identity, before any request runs."""
    app.add_url_rule("/page", "page", lambda: ("<p>page</p>", 200, {"Content-Type": "text/html"}))  # Sets identity


def test_session_installed_by_a_late_reply_is_closed_by_the_sign_out() -> None:
    """A session cookie in a reply that the sign-out overtook must hold a closed session, not a live one."""
    service = ScriptedService(_mist(mfa_code=None))  # Password succeeds with no second factor
    app = _late_reply_app(service, PendingSignInStore())  # Operator app under test
    client = app.test_client()  # One browser
    _page(app)  # The page that sets the identity, registered before any request
    state = _sign_out_once_after_login_reply(app, client)  # Sign-out lands in the delivery window
    _identify(client)  # The page script's handshake gives the browser its identity before the form is submitted
    response = _login(client, email=EMAIL_A, password=GOOD_PASSWORD, cloud=CLOUD)  # Reply built, then overtaken
    assert state["fired"] is True  # The sign-out really ran before delivery
    assert response.status_code == 200  # The reply itself was built as an authenticated reply
    assert _cookie_value(_set_cookie(response, SESSION_COOKIE_NAME)) == SESSION_TOKEN  # The late cookie is set
    assert SESSION_TOKEN in service.closed  # The sign-out closed the session that the late reply carries
    assert SESSION_TOKEN not in service.live  # The late cookie points at a closed session


def test_pending_installed_by_a_late_reply_is_discarded_by_the_sign_out() -> None:
    """A pending cookie in a reply that the sign-out overtook must hold a discarded record, not a live one."""
    service = ScriptedService(_mist())  # Password opens a second-factor challenge
    pending = PendingSignInStore()  # Store the test inspects after the reply
    app = _late_reply_app(service, pending)  # Operator app under test
    client = app.test_client()  # One browser
    _page(app)  # The page that sets the identity, registered before any request
    state = _sign_out_once_after_login_reply(app, client)  # Sign-out lands in the delivery window
    _identify(client)  # The page script's handshake gives the browser its identity before the form is submitted
    response = _login(client, email=EMAIL_A, password=GOOD_PASSWORD, cloud=CLOUD)  # Challenge reply overtaken
    assert state["fired"] is True  # The sign-out really ran before delivery
    assert response.get_json()["reason"] == "mfa_required"  # The reply itself asked for a code
    late_token = _cookie_value(_set_cookie(response, PENDING_COOKIE_NAME))  # Pending token in the late reply
    assert late_token != ""  # The late reply carries a pending token
    assert pending.find(late_token) is None  # The sign-out discarded the record that the token names


def test_second_factor_code_after_a_discarded_late_pending_is_refused() -> None:
    """A code sent with the discarded late pending token must not reach Mist or open a session."""
    service = ScriptedService(_mist())  # Password opens a challenge, the code would verify
    pending = PendingSignInStore()  # Store the test inspects after the sign-out
    app = _late_reply_app(service, pending)  # Operator app under test
    client = app.test_client()  # One browser
    _page(app)  # The page that sets the identity, registered before any request
    _sign_out_once_after_login_reply(app, client)  # Sign-out lands in the delivery window
    _identify(client)  # The page script's handshake gives the browser its identity before the form is submitted
    first = _login(client, email=EMAIL_A, password=GOOD_PASSWORD, cloud=CLOUD)  # Late challenge reply
    assert first.get_json()["reason"] == "mfa_required"  # The late reply asked for a code
    code_reply = _login(client, email=EMAIL_A, two_factor=MFA_CODE, cloud=CLOUD)  # Code with the dead token
    assert code_reply.get_json()["reason"] == "session_not_found"  # Refused, no session is opened
    assert _set_cookie(code_reply, SESSION_COOKIE_NAME) == ""  # No session cookie reaches the browser
    assert SESSION_TOKEN not in service.live  # No live session was created
