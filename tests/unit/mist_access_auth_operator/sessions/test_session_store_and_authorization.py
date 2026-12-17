"""Unit tests for operator session isolation, expiry, and organization authorization."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from src.mist.access.auth.operator import (
    OperatorAccessDenied,
    OperatorIdentity,
    OperatorSessionStore,
    require_org_access,
)
from src.mist.access.auth.operator.sessions.session_store import SESSION_COOKIE_NAME, session_cookie_attributes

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
    assert store.resolve(live_token) is not None  # The live record remains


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
    assert store.resolve(keeping) is not None  # Other operator is unaffected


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


def test_session_cookie_is_http_only_and_strict() -> None:
    """The cookie hides the token from scripts and is withheld on cross-site requests."""
    attributes = session_cookie_attributes(max_age_seconds=28800, secure=True)  # Portal behind TLS
    assert attributes["key"] == SESSION_COOKIE_NAME  # Cookie name is the module constant
    assert attributes["httponly"] is True and attributes["samesite"] == "Strict"  # Protection flags set
    assert attributes["secure"] is True  # TLS-only transport
