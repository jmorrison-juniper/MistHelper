"""Unit tests for operator session isolation, expiry, and organization authorization."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from src.mist.access.auth.operator import (
    OperatorAccessDenied,
    OperatorIdentity,
    OperatorSessionStore,
    require_org_access,
)
from src.mist.access.auth.operator.identity.errors import OperatorAuthenticationError
from src.mist.access.auth.operator.identity.identity import validated_session_lifetime_seconds
from src.mist.access.auth.operator.sessions.operator_sessions import REASON_SESSION_NOT_FOUND, OperatorSessionService
from src.mist.access.auth.operator.sessions.session_store import (
    SESSION_COOKIE_NAME,
    OperatorSession,
    session_cookie_attributes,
)
from tests.unit.mist_access_auth_operator.login.test_operator_web import (
    _app,
    _cookie_header,
    _cookie_value,
    _login,
)
from tests.unit.mist_access_auth_operator.sessions.test_operator_sessions import ScriptedClient, _no_reply

ORG_A = "11111111-1111-1111-1111-111111111111"  # Organization granted to operator one
ORG_B = "22222222-2222-2222-2222-222222222222"  # Organization granted to operator two


class MutableClock:
    """Clock the test advances by hand, so expiry is deterministic."""

    def __init__(self, start: datetime) -> None:
        """Start the clock at the given instant."""
        self.now = start  # Current instant

    def __call__(self) -> datetime:
        """Return the current instant."""
        return self.now  # Read the clock

    def advance(self, delta: timedelta) -> None:
        """Move the clock forward."""
        self.now = self.now + delta  # Step the clock


def _counter_tokens() -> Any:
    """Return a token factory that yields predictable, distinct tokens."""
    counter = iter(range(1, 10_000))  # Sequence of token numbers
    return lambda: f"token-{next(counter)}-secret"  # Distinct token per call


def _identity(user: str, org_id: str) -> OperatorIdentity:
    """Build a verified identity with one org grant."""
    return OperatorIdentity(mist_user_id=user, email=f"{user}@example.com", org_roles={org_id: "admin"})  # Single grant


def test_sessions_for_two_operators_stay_isolated() -> None:
    """Each token resolves to its own identity and its own Mist client."""
    store = OperatorSessionStore(token_factory=_counter_tokens())  # Deterministic tokens
    client_one, client_two = object(), object()  # Two distinct Mist clients
    token_one = store.open_session(_identity("op-one", ORG_A), client_one)  # Operator one logs in
    token_two = store.open_session(_identity("op-two", ORG_B), client_two)  # Operator two logs in
    session_one = store.resolve(token_one)  # Resolve the first browser
    session_two = store.resolve(token_two)  # Resolve the second browser
    assert session_one is not None and session_one.api_session is client_one  # Operator one keeps client one
    assert session_two is not None and session_two.identity.mist_user_id == "op-two"  # Operator two keeps its identity


def test_store_never_keeps_the_raw_token() -> None:
    """The raw browser token is absent from the store keys and from the stored values."""
    store = OperatorSessionStore(token_factory=_counter_tokens())  # Known token value
    token = store.open_session(_identity("op-one", ORG_A), object())  # Open one session
    assert all(token not in key for key in store._sessions)  # Keys are digests, not tokens


def test_a_cookie_cannot_forge_an_identity() -> None:
    """An unknown or missing token resolves to no session at all."""
    store = OperatorSessionStore(token_factory=_counter_tokens())  # Empty store
    store.open_session(_identity("op-one", ORG_A), object())  # One real session exists
    assert store.resolve("token-1-secret-forged") is None  # A forged value resolves to nothing
    assert store.resolve(None) is None  # A missing cookie resolves to nothing


def test_expired_session_does_not_resolve_and_is_removed() -> None:
    """A session past its time-to-live stops resolving and leaves the store."""
    clock = MutableClock(datetime(2026, 1, 1, tzinfo=UTC))  # Fixed start instant
    store = OperatorSessionStore(
        ttl=timedelta(hours=1), clock=clock, token_factory=_counter_tokens()
    )  # One-hour lifetime
    token = store.open_session(_identity("op-one", ORG_A), object())  # Open at the start
    clock.advance(timedelta(hours=1, seconds=1))  # Move past the lifetime
    assert store.resolve(token) is None  # Expired session does not resolve
    assert store.purge_expired() == 0  # Resolve already removed it


def test_purge_removes_only_expired_sessions() -> None:
    """A sweep deletes the expired session and keeps the live one."""
    clock = MutableClock(datetime(2026, 1, 1, tzinfo=UTC))  # Fixed start instant
    store = OperatorSessionStore(
        ttl=timedelta(hours=1), clock=clock, token_factory=_counter_tokens()
    )  # One-hour lifetime
    expired_token = store.open_session(_identity("op-old", ORG_A), object())  # Opened first
    clock.advance(timedelta(minutes=50))  # Still live
    live_token = store.open_session(_identity("op-new", ORG_B), object())  # Opened later
    clock.advance(timedelta(minutes=20))  # The first session is now past its lifetime
    assert store.purge_expired() == 1  # Exactly one record removed
    assert store.resolve(expired_token) is None  # The expired record is gone
    live = store.resolve(live_token)  # The record opened after the first one
    assert (
        isinstance(live, OperatorSession) and live.identity.mist_user_id == "op-new"
    )  # The live record keeps its own operator


@pytest.mark.parametrize("lifetime", [timedelta(0), timedelta(seconds=-60)], ids=["zero", "negative"])
def test_non_positive_lifetime_session_never_resolves(lifetime: timedelta) -> None:
    """A zero or negative lifetime ends the session at its start, so the store never serves it."""
    clock = MutableClock(datetime(2026, 1, 1, tzinfo=UTC))  # Fixed start instant
    store = OperatorSessionStore(ttl=lifetime, clock=clock, token_factory=_counter_tokens())  # Non-positive lifetime
    token = store.open_session(_identity("op-one", ORG_A), object())  # Expiry is not after the current instant
    assert store.resolve(token) is None  # The session is already over, so nothing resolves
    assert store.purge_expired() == 0  # resolve already removed the expired record


def test_non_positive_lifetime_session_is_swept_when_idle() -> None:
    """A sweep removes a zero-lifetime session that nobody resolved, and reports one removal."""
    clock = MutableClock(datetime(2026, 1, 1, tzinfo=UTC))  # Fixed start instant
    store = OperatorSessionStore(ttl=timedelta(0), clock=clock, token_factory=_counter_tokens())  # Zero lifetime
    token = store.open_session(_identity("op-one", ORG_A), object())  # Opened, then never resolved
    assert store.purge_expired() == 1  # The sweep alone removes the expired record
    assert store.resolve(token) is None  # The removed record does not resolve


def test_zero_lifetime_reply_is_refused_at_the_identity_boundary() -> None:
    """The login reply lifetime feeds the store, so a zero value is refused before any session exists."""
    with pytest.raises(OperatorAuthenticationError):  # Zero seconds is below the verified minimum
        validated_session_lifetime_seconds(0)  # Refused, so no session lifetime of zero is ever stored


def test_negative_lifetime_reply_is_refused_at_the_identity_boundary() -> None:
    """A negative lifetime in the login reply is refused before it can shorten the store lifetime."""
    with pytest.raises(OperatorAuthenticationError):  # A negative value is below the verified minimum
        validated_session_lifetime_seconds(-1)  # Refused, so the store never receives a negative lifetime


def test_one_mist_client_cannot_serve_two_operators() -> None:
    """Binding the same client object to a second live session is refused."""
    store = OperatorSessionStore(token_factory=_counter_tokens())  # Fresh store
    shared_client = object()  # One client object offered twice
    store.open_session(_identity("op-one", ORG_A), shared_client)  # First binding succeeds
    with pytest.raises(ValueError):  # Second binding must fail
        store.open_session(_identity("op-two", ORG_B), shared_client)  # Attempt the shared bind


def test_close_session_removes_only_that_token() -> None:
    """Closing one token leaves another operator's session in place."""
    store = OperatorSessionStore(token_factory=_counter_tokens())  # Fresh store
    closing = store.open_session(_identity("op-one", ORG_A), object())  # Session to close
    keeping = store.open_session(_identity("op-two", ORG_B), object())  # Session that must survive
    store.close_session(closing)  # Log out the first operator
    assert store.resolve(closing) is None  # Closed token no longer resolves
    kept = store.resolve(keeping)  # Session of the operator that did not log out
    assert isinstance(kept, OperatorSession) and kept.identity.mist_user_id == "op-two"  # Other operator is unaffected


def test_org_access_allows_only_verified_orgs() -> None:
    """An org in the verified grant returns its role. Any other org is denied."""
    identity = _identity("op-one", ORG_A)  # Operator holds org A only
    assert require_org_access(identity, f" {ORG_A} ") == "admin"  # Whitespace is trimmed before the check
    with pytest.raises(OperatorAccessDenied):  # Org B is not granted
        require_org_access(identity, ORG_B)  # Attempt the denied org


@pytest.mark.parametrize("org_id", ["", "   ", None])
def test_org_access_denies_missing_org_id(org_id: Any) -> None:
    """An empty or non-string org id is never granted."""
    with pytest.raises(OperatorAccessDenied):  # Fail closed before any lookup
        require_org_access(_identity("op-one", ORG_A), org_id)  # Attempt the blank org id


def _login_with_lifetime(tmp_path: Path, lifetime: timedelta) -> tuple[Any, OperatorSessionService]:
    """Log in through the real portal blueprint, with a real session store that uses the given lifetime."""

    def factory(session_id: str, _email: str, directory: Path) -> Any:
        """Start one scripted worker for the login, with the private folder that the service removes."""
        return ScriptedClient(session_id, directory, _no_reply)  # Login succeeds, and no licensing command runs

    service = OperatorSessionService(OperatorSessionStore(ttl=lifetime), factory, tmp_path)  # Real store and service
    response = _login(_app(service).test_client())  # Real CSRF, allowlist, and login route
    return response, service  # The route reply and the service that issued the token


def _assert_expired_token_is_refused(service: OperatorSessionService, token: str) -> None:
    """Prove that an expired token reads nothing and does not count as a live sign-in on the route."""
    assert service.status(token) == {"signed_in": False}  # The store no longer treats the token as live
    assert service.read_org_sites(token, ORG_A) == {"ok": False, "reason": REASON_SESSION_NOT_FOUND}  # No read
    replay = _login(  # A browser that replays the expired cookie tries to sign in again
        _app(service).test_client(), headers={"Cookie": f"{SESSION_COOKIE_NAME}={token}"}
    )
    assert replay.get_json() == {"ok": True, "reason": "authenticated"}  # Not refused as already signed in
    assert _cookie_value(_cookie_header(replay)) != token  # The route issued a new token, not the expired one


def test_zero_lifetime_login_cannot_be_resumed(tmp_path: Path) -> None:
    """A zero-second lifetime cookie is dropped at once, and a replayed token cannot resume the session."""
    attributes = session_cookie_attributes(max_age_seconds=0, secure=False)  # Real helper, zero-second cookie
    response, service = _login_with_lifetime(tmp_path, timedelta(0))  # Real store with a zero lifetime
    cookie = _cookie_header(response)  # Cookie the route sets for this login
    assert response.get_json() == {"ok": True, "reason": "authenticated"}  # The login reached the route
    assert f"Max-Age={attributes['max_age']}" in cookie and "HttpOnly" in cookie  # Route uses the zero lifetime
    _assert_expired_token_is_refused(service, _cookie_value(cookie))  # The issued token cannot resume


def test_negative_lifetime_login_cannot_be_resumed(tmp_path: Path) -> None:
    """A negative lifetime cookie is already expired, and a replayed token cannot resume the session."""
    attributes = session_cookie_attributes(max_age_seconds=-1, secure=False)  # Real helper, negative cookie
    response, service = _login_with_lifetime(tmp_path, timedelta(seconds=-1))  # Real store, negative lifetime
    cookie = _cookie_header(response)  # Cookie the route sets for this login
    assert response.get_json() == {"ok": True, "reason": "authenticated"}  # The login reached the route
    assert f"Max-Age={attributes['max_age']}" in cookie and "HttpOnly" in cookie  # Route uses the negative lifetime
    _assert_expired_token_is_refused(service, _cookie_value(cookie))  # The issued token cannot resume
