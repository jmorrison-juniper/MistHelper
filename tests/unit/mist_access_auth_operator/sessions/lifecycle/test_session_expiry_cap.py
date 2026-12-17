"""Tests for the per-session lifetime cap: min(configured TTL, verified profile lifetime).

A missing profile value keeps the configured TTL. A shorter profile value shortens the
session. A longer profile value never extends it. A malformed worker value refuses the login.
Each test uses a fake worker and a controlled clock, so no process, socket, or Mist call starts.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from src.mist.access.auth.operator.identity.identity import OperatorIdentity
from src.mist.access.auth.operator.sessions.operator_sessions import REASON_NOT_VERIFIED, OperatorSessionService
from src.mist.access.auth.operator.sessions.session_store import DEFAULT_SESSION_TTL, OperatorSessionStore

NOW = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)  # Fixed start instant for every test
ORG_A = "11111111-1111-1111-1111-111111111111"  # Synthetic organization grant
EMAIL = "op-lifetime@example.com"  # Synthetic login email
GOOD_REPLY_BASE: dict[str, Any] = {
    "ok": True,
    "reason": "authenticated",
    "identity": {
        "mist_user_id": "op-lifetime-1",
        "email": EMAIL,
        "org_roles": {ORG_A: "admin"},
        "msp_operator": True,
    },
}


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


class FakeWorker:
    """A stand-in worker that answers the login with the reply the test supplies."""

    def __init__(self, session_id: str, directory: Path, reply: dict[str, Any]) -> None:
        """Bind the fake to one session id and one private folder."""
        self.session_id = session_id  # Worker session id
        self.export_directory = directory  # Private folder
        self._reply = reply  # Canned login reply

    def request(self, _session_id: str, _operation: dict[str, Any], _timeout: float | None = None) -> dict[str, Any]:
        """Return the canned reply for any operation."""
        return dict(self._reply)  # A copy, so the service cannot change the canned value

    def close(self) -> None:
        """Nothing to stop in the fake."""


def _identity(lifetime_seconds: int | None) -> OperatorIdentity:
    """Build a verified identity with an optional profile lifetime in seconds."""
    return OperatorIdentity(
        mist_user_id="op-lifetime-1",
        email=EMAIL,
        org_roles={ORG_A: "admin"},
        msp_operator=True,
        session_lifetime_seconds=lifetime_seconds,
    )


def _counter_tokens() -> Any:
    """Return a token factory that yields distinct tokens."""
    counter = iter(range(1, 100_000))  # Sequence of token numbers
    return lambda: f"token-{next(counter)}-lifetime"  # Distinct value per call


def _store(clock: MutableClock, ttl: timedelta = DEFAULT_SESSION_TTL) -> OperatorSessionStore:
    """Build a store with the test clock and the given configured TTL."""
    return OperatorSessionStore(ttl=ttl, clock=clock, token_factory=_counter_tokens())  # Controlled time


def _service(tmp_path: Path, store: OperatorSessionStore, reply: dict[str, Any]) -> OperatorSessionService:
    """Build a service whose fake worker returns the given login reply."""

    def factory(session_id: str, _email: str, directory: Path) -> FakeWorker:
        """Build one fake worker for one login."""
        return FakeWorker(session_id, directory, reply)  # Canned reply for this login

    return OperatorSessionService(store, factory, tmp_path)  # Real service over the fake worker


def test_missing_profile_lifetime_keeps_the_configured_ttl() -> None:
    """Without a profile value, the session expires after the configured eight hours."""
    clock = MutableClock(NOW)  # Controlled time
    store = _store(clock)  # Default configured TTL
    token = store.open_session(_identity(None), object())  # No profile cap
    assert store.effective_ttl(_identity(None)) == DEFAULT_SESSION_TTL  # Unchanged configured TTL
    session = store.resolve(token)  # Live session
    assert session is not None and session.expires_at == NOW + DEFAULT_SESSION_TTL  # Eight hours from login


def test_shorter_profile_lifetime_shortens_the_session() -> None:
    """A one-hour profile lifetime ends the session at one hour, before the configured eight."""
    clock = MutableClock(NOW)  # Controlled time
    store = _store(clock)  # Configured eight hours
    token = store.open_session(_identity(3600), object())  # Profile reports 60 minutes
    session = store.resolve(token)  # Live session
    assert session is not None and session.expires_at == NOW + timedelta(hours=1)  # Profile wins
    clock.advance(timedelta(hours=1))  # Exactly at the profile boundary
    assert store.resolve(token) is None  # Expired at the boundary, not later


def test_longer_profile_lifetime_never_extends_the_configured_ttl() -> None:
    """A fourteen-day profile lifetime is capped at the configured eight hours."""
    clock = MutableClock(NOW)  # Controlled time
    store = _store(clock)  # Configured eight hours
    fourteen_days = 1209600  # Largest verified profile value in seconds
    token = store.open_session(_identity(fourteen_days), object())  # Longer than the configured TTL
    session = store.resolve(token)  # Live session
    assert session is not None and session.expires_at == NOW + DEFAULT_SESSION_TTL  # Configured TTL caps it


def test_short_injected_ttl_is_preserved_even_with_a_longer_profile() -> None:
    """A short injected TTL of fifteen minutes wins over a longer profile value, so unit tests keep their timing."""
    clock = MutableClock(NOW)  # Controlled time
    store = _store(clock, ttl=timedelta(seconds=900))  # Short configured TTL
    assert store.effective_ttl(_identity(28800)) == timedelta(seconds=900)  # The shorter bound stands
    token = store.open_session(_identity(28800), object())  # Profile is eight hours
    session = store.resolve(token)  # Live session
    assert session is not None and session.expires_at == NOW + timedelta(seconds=900)  # Injected TTL kept


def test_service_reports_the_effective_ttl_on_success(tmp_path: Path) -> None:
    """A successful login returns the effective lifetime, so the browser cookie can match it."""
    clock = MutableClock(NOW)  # Controlled time
    reply = {**GOOD_REPLY_BASE, "identity": {**GOOD_REPLY_BASE["identity"], "session_lifetime_seconds": 3600}}
    service = _service(tmp_path, _store(clock), reply)  # Profile reports one hour
    opened = service.open(EMAIL, "synthetic-password")  # One login
    assert (opened.ok, opened.reason) == (True, "authenticated")  # Stored
    assert opened.ttl_seconds == 3600  # Effective lifetime for the cookie


def test_service_without_a_profile_value_reports_the_configured_ttl(tmp_path: Path) -> None:
    """A missing profile value gives the configured lifetime, and the reply carries that number."""
    clock = MutableClock(NOW)  # Controlled time
    service = _service(tmp_path, _store(clock), GOOD_REPLY_BASE)  # No lifetime field in the reply
    opened = service.open(EMAIL, "synthetic-password")  # One login
    assert opened.ttl_seconds == 28800  # Eight hours, the configured default


def test_service_reports_a_short_injected_ttl_on_success(tmp_path: Path) -> None:
    """A short injected TTL is reported exactly, even when the profile is longer."""
    clock = MutableClock(NOW)  # Controlled time
    reply = {**GOOD_REPLY_BASE, "identity": {**GOOD_REPLY_BASE["identity"], "session_lifetime_seconds": 28800}}
    service = _service(tmp_path, _store(clock, ttl=timedelta(seconds=900)), reply)  # Short injected TTL
    opened = service.open(EMAIL, "synthetic-password")  # One login
    assert opened.ttl_seconds == 900  # The shorter bound is reported


def test_status_expiry_follows_the_profile_cap(tmp_path: Path) -> None:
    """The status reply shows the capped expiry in UTC, and the session stops at that instant."""
    clock = MutableClock(NOW)  # Controlled time
    reply = {**GOOD_REPLY_BASE, "identity": {**GOOD_REPLY_BASE["identity"], "session_lifetime_seconds": 3600}}
    service = _service(tmp_path, _store(clock), reply)  # One-hour profile
    token = service.open(EMAIL, "synthetic-password").token  # One stored session
    assert service.status(token)["expires_at_utc"] == "2026-12-17T11:00:00Z"  # Capped expiry, UTC form
    clock.advance(timedelta(hours=1))  # At the boundary
    assert service.status(token) == {"signed_in": False}  # Expired, no identity


@pytest.mark.parametrize("malformed", [True, False, "3600", None, 599, 1209601, 3600.0, [3600]])
def test_malformed_worker_lifetime_refuses_the_login(tmp_path: Path, malformed: Any) -> None:
    """A present but malformed worker lifetime refuses the login with the fixed reason and stores nothing."""
    clock = MutableClock(NOW)  # Controlled time
    store = _store(clock)  # Configured eight hours
    reply = {**GOOD_REPLY_BASE, "identity": {**GOOD_REPLY_BASE["identity"], "session_lifetime_seconds": malformed}}
    service = _service(tmp_path, store, reply)  # Worker sends the malformed value
    opened = service.open(EMAIL, "synthetic-password")  # One login
    assert (opened.ok, opened.reason, opened.token, opened.ttl_seconds) == (False, REASON_NOT_VERIFIED, None, None)
    assert store._sessions == {}  # Nothing stored
    assert store._reservations == set()  # Slot released
