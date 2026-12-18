"""Synthetic tests for session capacity while a removed session is released. No worker or network is used.

A session that leaves the live table keeps its slot until its release succeeds. A failed release keeps the
slot under a retry handle. The release blocks on an event, so each interleaving is deterministic.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta

import pytest

from src.mist.access.auth.operator.identity.identity import OperatorIdentity
from src.mist.access.auth.operator.sessions.session_store import (
    OPERATOR_SESSIONS_MAX,
    OperatorCapacityError,
    OperatorCleanupError,
    OperatorSession,
    OperatorSessionStore,
)

ORG_A = "11111111-1111-1111-1111-111111111111"  # Synthetic organization granted to every synthetic operator
WAIT_SECONDS = 5  # Bounded wait, so a broken interleaving fails instead of hanging


class ScriptedRelease:
    """Records every owner release. It can block one user's release, or fail it a set number of times."""

    def __init__(self) -> None:
        """Start with no blocking and no failures."""
        self.blocked_user: str | None = None  # User whose release waits on the gate
        self.failing_user: str | None = None  # User whose release raises
        self.failures_left = 0  # Failing calls still to raise for the failing user
        self.entered = threading.Event()  # Set when a blocked release has started
        self.gate = threading.Event()  # The test lets a blocked release finish
        self.calls: list[str] = []  # Every release call, by user, in order

    def __call__(self, _digest: str, session: OperatorSession) -> None:
        """Record the call, then block or fail as the test asked."""
        user = session.identity.mist_user_id  # Synthetic user of this session
        self.calls.append(user)  # Every call is counted, including failed ones
        if user == self.blocked_user:  # A slow owner release
            self.entered.set()  # The release is running now
            assert self.gate.wait(WAIT_SECONDS)  # Bounded wait for the test to let it finish
        if user == self.failing_user and self.failures_left > 0:  # A broken owner release
            self.failures_left -= 1  # One failure is used up
            raise OperatorCleanupError("synthetic session release failure")  # Type only is logged


class MutableClock:
    """A UTC clock that the test moves forward by hand, so sessions expire on demand."""

    def __init__(self) -> None:
        """Start at a fixed instant."""
        self.now = datetime(2026, 1, 1, tzinfo=UTC)  # Fixed start

    def __call__(self) -> datetime:
        """Return the current instant."""
        return self.now  # The store reads the test instant


def _identity(user: str) -> OperatorIdentity:
    """Return a synthetic verified identity for one synthetic operator."""
    return OperatorIdentity(mist_user_id=user, email=f"{user}@example.com", org_roles={ORG_A: "admin"})


def _filled_store(
    release: ScriptedRelease, clock: MutableClock | None = None
) -> tuple[OperatorSessionStore, list[str]]:
    """Return a store that holds the maximum number of synthetic sessions, and their browser tokens."""
    store = OperatorSessionStore(ttl=timedelta(seconds=60), clock=clock or MutableClock())  # Short lifetime
    store.set_release(release)  # Every removed session goes through the scripted release
    tokens = [store.open_session(_identity(f"op-{number}"), object()) for number in range(OPERATOR_SESSIONS_MAX)]
    return store, tokens  # The store is full, so no new login fits


def test_a_closing_session_keeps_its_slot_while_its_release_runs() -> None:
    """A slow release keeps the removed session's slot taken, and other browsers keep working meanwhile."""
    release = ScriptedRelease()  # Blocks the release of op-0 only
    release.blocked_user = "op-0"  # op-0 is the slow one
    store, tokens = _filled_store(release)  # Ten live sessions
    closer = threading.Thread(target=store.close_session, args=(tokens[0],), name="closer")
    closer.start()  # The close removes op-0 and waits in its release
    assert release.entered.wait(WAIT_SECONDS)  # The release of op-0 is running now
    assert store.reserve_slot() is None  # The removed session still holds its slot, so no login may take it
    assert store.resolve(tokens[1]).identity.mist_user_id == "op-1"  # Another browser still resolves its own session
    release.gate.set()  # The slow release finishes
    closer.join(WAIT_SECONDS)  # The close returns once the release settles
    assert not closer.is_alive()  # The close did not hang
    store.reserve_slot()  # The freed slot is taken by a new login
    assert store.reserve_slot() is None  # Exactly one slot was freed, so the store is full again
    assert release.calls == ["op-0"]  # Released exactly once


def test_a_failed_removed_session_keeps_its_slot_under_a_handle_until_a_retry_releases_it() -> None:
    """A failed release keeps the slot counted, and the browser's handle retries until the release succeeds."""
    release = ScriptedRelease()  # Fails the release of op-0 twice
    release.failing_user = "op-0"  # op-0 is the broken one
    release.failures_left = 2  # Close and the first retry both fail
    store, tokens = _filled_store(release)  # Ten live sessions
    with pytest.raises(OperatorCleanupError) as raised:  # The failed close reports the cleanup failure
        store.close_session(tokens[0])
    handle = raised.value.retry_token  # The browser's release-only handle
    assert len(str(handle)) >= 32  # A random handle, long enough to be unguessable
    assert handle != tokens[0]  # The handle is never the session token
    assert store.resolve(tokens[0]) is None  # The retained session never resolves
    assert store.reserve_slot() is None  # The retained session still holds its slot
    assert store.retry_close(handle) is False  # The retry fails again, and the handle stays
    assert store.reserve_slot() is None  # Still held
    assert store.retry_close(handle) is True  # The third release succeeds
    store.reserve_slot()  # The freed slot is taken by a new login
    assert store.reserve_slot() is None  # Exactly one slot was freed, so the store is full again
    assert release.calls == ["op-0", "op-0", "op-0"]  # One close and two retries, each one release call


def test_repeated_failed_closes_never_free_a_slot_for_a_new_login() -> None:
    """Every failed close keeps its slot, so a full set of failures leaves no room for a new login."""
    release = ScriptedRelease()  # Fails only the release that the loop arms below
    store, tokens = _filled_store(release)  # Ten live sessions
    for number, token in enumerate(tokens):  # Each browser's close fails once
        release.failing_user = f"op-{number}"  # This browser's release is the broken one
        release.failures_left = 1  # Once, so its session is kept under a handle
        with pytest.raises(OperatorCleanupError):  # The close reports the failed release
            store.close_session(token)
        assert store.reserve_slot() is None  # The retained session keeps its slot, so the store stays full
    with pytest.raises(OperatorCapacityError):  # A new login is refused while every slot is retained
        store.open_session(_identity("op-late"), object())
    assert len(release.calls) == OPERATOR_SESSIONS_MAX  # Exactly one failing release per browser, none repeated


def test_expiry_sweep_retries_a_retained_session_before_its_lifetime_ends() -> None:
    """A maintenance sweep releases a retained session even when its expiry time is still in the future."""
    release = ScriptedRelease()  # The first owner release fails, and the sweep retry succeeds
    release.failing_user = "op-0"  # Fail only the first close
    release.failures_left = 1  # The retry can now finish
    store, tokens = _filled_store(release)  # Keep a live session and its capacity slot
    with pytest.raises(OperatorCleanupError):  # The failed close retains the session
        store.close_session(tokens[0])  # The browser receives a retry handle
    assert store.purge_expired() == 0  # No live session expired, but retained cleanup still runs
    reservation = store.reserve_slot()  # The successful retry freed the retained session's slot
    assert reservation is not None and store.reserve_slot() is None  # The retry freed only one available slot
    store.release_slot(reservation)  # Keep the test store balanced
    assert release.calls == ["op-0", "op-0"]  # The close and maintenance retry each ran once


def test_a_purge_holds_each_expired_slot_until_its_release_settles() -> None:
    """A purge removes every expired session, and each one keeps its slot until its release settles."""
    clock = MutableClock()  # Moved by the test to expire the sessions
    release = ScriptedRelease()  # Blocks the first expired release
    release.blocked_user = "op-0"  # The first session in the sweep is slow
    store, _tokens = _filled_store(release, clock)  # Ten live sessions
    clock.now = clock.now + timedelta(seconds=61)  # Every session is now past its lifetime
    sweeper = threading.Thread(target=store.purge_expired, name="sweeper")
    sweeper.start()  # The sweep removes all ten and waits in the first release
    assert release.entered.wait(WAIT_SECONDS)  # The first release is running
    assert store.reserve_slot() is None  # Every removed session still holds its slot
    release.gate.set()  # The slow release finishes
    sweeper.join(WAIT_SECONDS)  # The sweep returns once every release settles
    assert not sweeper.is_alive()  # The sweep did not hang
    reserved = [store.reserve_slot() for _ in range(OPERATOR_SESSIONS_MAX)]  # Every released slot is available again
    assert None not in reserved  # Each reservation fits, up to the bound
    assert store.reserve_slot() is None  # The eleventh is refused, so exactly ten slots were free
    assert release.calls == [f"op-{number}" for number in range(OPERATOR_SESSIONS_MAX)]  # Each released once


def test_a_second_retry_of_a_handle_under_release_reports_incomplete_and_never_releases_twice() -> None:
    """While one caller releases a retained session, a second caller reports incomplete and releases nothing."""
    release = ScriptedRelease()  # Controls the release of op-0
    release.failing_user = "op-0"  # The first close fails
    release.failures_left = 1  # Only that one failure
    store, tokens = _filled_store(release)  # Ten live sessions
    with pytest.raises(OperatorCleanupError) as raised:  # The first close keeps op-0 under a handle
        store.close_session(tokens[0])
    handle = raised.value.retry_token  # The browser's handle
    release.blocked_user = "op-0"  # The next release of op-0 waits on the gate
    result: dict[str, bool] = {}  # Result of the first caller's retry
    first = threading.Thread(target=lambda: result.update(done=store.retry_close(handle)), name="retry-1")
    first.start()  # Claims op-0 and waits in its release
    assert release.entered.wait(WAIT_SECONDS)  # The first retry is inside the release
    assert store.retry_close(handle) is False  # The second caller sees the claim, so it reports incomplete
    release.gate.set()  # The first retry finishes
    first.join(WAIT_SECONDS)  # Wait for the first caller
    assert result["done"] is True  # The first retry released the session
    assert release.calls == ["op-0", "op-0"]  # The close and one retry only; the second caller released nothing
    assert store.retry_close(handle) is True  # Nothing is left to release under the handle
