"""Synthetic tests for pending challenge release. No worker, process, or network is used.

A pending record owns one open challenge. Every removal path releases that challenge outside the store lock,
except a verified transfer to a session. A removal during a running code attempt defers the release to the
end of that attempt. The tests use a fake clock and a recording release callback.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta

import pytest

from src.mist.access.auth.operator.login.login_policy import (
    PENDING_LIFETIME,
    WRONG_CODE_LIMIT,
    CleanupStatus,
    CodeAttempt,
    PendingCapacityError,
    PendingSignInStore,
    name_digest,
)

SYNTHETIC_NAME = name_digest("op-pending@example.com")  # Digest of a synthetic login name
SYNTHETIC_CLOUD = "api.mist.com"  # Catalog host of the synthetic record


class RecordingRelease:
    """Records every challenge that the store releases, in order."""

    def __init__(self) -> None:
        """Start with an empty record."""
        self.released: list[str] = []  # Names of the released challenges

    def __call__(self, challenge: object) -> None:
        """Record one released challenge by its name."""
        self.released.append(str(challenge))  # Challenges here are plain strings


class FakeClock:
    """A UTC clock that each test moves forward by hand."""

    def __init__(self) -> None:
        """Start at a fixed instant."""
        self.now = datetime(2026, 1, 1, tzinfo=UTC)  # Fixed start

    def __call__(self) -> datetime:
        """Return the current instant."""
        return self.now  # The store reads the test instant

    def advance(self, seconds: float) -> None:
        """Move the clock forward."""
        self.now = self.now + timedelta(seconds=seconds)  # Explicit movement


def _store(clock: FakeClock | None = None, max_records: int = 10) -> tuple[PendingSignInStore, RecordingRelease]:
    """Return a store that records its releases, and the record of them."""
    release = RecordingRelease()  # Every released challenge is kept
    store = PendingSignInStore(clock=clock or FakeClock(), max_records=max_records, release=release)  # Under test
    return store, release


def test_a_zero_record_bound_is_refused() -> None:
    """A zero record bound is refused, so the store never starts without room for one record."""
    with pytest.raises(ValueError):  # The range check rejects the bound before any record can be kept
        PendingSignInStore(clock=FakeClock(), max_records=0, release=RecordingRelease())


def test_a_negative_record_bound_is_refused() -> None:
    """A negative record bound is refused, so the store never starts with a count it cannot hold."""
    with pytest.raises(ValueError):  # The range check rejects the bound before any record can be kept
        PendingSignInStore(clock=FakeClock(), max_records=-1, release=RecordingRelease())


def test_discarding_no_token_completes_without_a_release() -> None:
    """A missing token holds no record, so discarding it completes at once and releases no challenge."""
    store, release = _store()
    assert store.discard(None) is CleanupStatus.COMPLETE  # Nothing was held, so nothing is left open
    assert release.released == []  # No challenge was released


def test_discard_releases_the_challenge_of_its_record() -> None:
    """Removing a record by its token releases the challenge that it owned."""
    store, release = _store()
    token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-a")  # The record owns challenge A
    store.discard(token)
    assert release.released == ["challenge-a"]  # Released once, outside the lock
    store.discard(token)  # A second discard finds nothing
    assert release.released == ["challenge-a"]  # Nothing is released twice


def test_a_verified_code_transfers_the_challenge_to_its_session_without_a_release() -> None:
    """A verified code takes its challenge, so the session keeps the worker alive and nothing is released."""
    store, release = _store()
    token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-b")
    with store.code_attempt(token) as attempt:  # The verified code runs under the slot
        assert isinstance(attempt, CodeAttempt)  # The attempt is admitted
        assert store.commit_transfer(attempt) is True  # The record is still live, so the session takes over
    assert release.released == []  # The session owns the worker, so nothing was released
    assert store.find(token) is None  # The record left the store


def test_a_discard_during_a_code_attempt_defers_the_release_until_the_attempt_ends() -> None:
    """Sign-out during an in-flight code must not stop the worker that the code still uses."""
    store, release = _store()
    token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-h")
    with store.code_attempt(token) as attempt:
        assert isinstance(attempt, CodeAttempt)  # The attempt owns the challenge
        store.discard(token)  # Sign-out removes the record while the code runs
        assert release.released == []  # The worker is still in use, so it is not released yet
        assert store.find(token) is None  # No new request can reach the removed record
    assert release.released == ["challenge-h"]  # Released once, when the attempt ends


def test_a_commit_after_a_discard_is_refused_and_the_release_stays_with_the_closed_session() -> None:
    """A verified code that lost the race keeps no session. The caller closes it, so nothing is released twice."""
    store, release = _store()
    token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-i")
    with store.code_attempt(token) as attempt:
        assert isinstance(attempt, CodeAttempt)  # The attempt is admitted
        store.discard(token)  # Sign-out wins the race
        assert store.commit_transfer(attempt) is False  # The sign-in ended, so no session may stay
    assert release.released == []  # The caller closes the session, which owns the worker and releases it


def test_expiry_during_a_code_attempt_refuses_the_commit_and_leaves_the_release_to_the_caller() -> None:
    """A code that completes after the lifetime must not become a session. The caller ends the worker."""
    clock = FakeClock()
    store, release = _store(clock)
    token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-j")
    with store.code_attempt(token) as attempt:
        assert isinstance(attempt, CodeAttempt)  # The attempt is admitted before the lifetime ends
        clock.advance(PENDING_LIFETIME.total_seconds())  # The lifetime passes while the code runs
        assert store.purge_expired() == 1  # The sweep removes the record, and defers its release
        assert release.released == []  # The running attempt still holds the worker
        assert store.commit_transfer(attempt) is False  # Expiry wins, so no session is kept
    assert release.released == []  # The caller closes the session, which releases the worker it owns


def test_expiry_at_commit_time_refuses_the_commit_without_a_sweep() -> None:
    """A commit checks the lifetime itself, so an expired record never becomes a session even before a sweep."""
    clock = FakeClock()
    store, release = _store(clock)
    token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-k")
    with store.code_attempt(token) as attempt:
        assert isinstance(attempt, CodeAttempt)  # Admitted before the end
        clock.advance(PENDING_LIFETIME.total_seconds())  # No sweep runs in this test
        assert store.commit_transfer(attempt) is False  # The commit refuses the expired record
    assert release.released == []  # The caller closes the session, which owns the worker


def test_a_wrong_code_during_a_discard_releases_once_and_does_not_count() -> None:
    """A refused code that lost its record to sign-out releases the worker once and adds no failure."""
    store, release = _store()
    token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-l")
    with store.code_attempt(token) as attempt:
        assert isinstance(attempt, CodeAttempt)  # Admitted
        store.discard(token)  # Sign-out during the refused code
        attempt.wrong = True  # Mist refused the code
    assert release.released == ["challenge-l"]  # Released once, when the attempt ended
    assert attempt.retired is True  # The caller can tell that the sign-in ended mid-code


def test_eviction_prefers_an_idle_record_over_one_with_a_running_code() -> None:
    """A full table removes an idle record first, so a running code keeps its challenge."""
    clock = FakeClock()
    store, release = _store(clock, max_records=10)
    busy_token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "busy")  # Oldest record, and it will run a code
    with store.code_attempt(busy_token) as attempt:
        assert isinstance(attempt, CodeAttempt)  # The oldest record is now running
        for number in range(9):  # Fill the rest of the table with idle records
            clock.advance(1)  # Each newer record expires later
            store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, f"idle-{number}")
        clock.advance(1)
        store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "newest")  # Forces one eviction
        assert release.released == ["idle-0"]  # The oldest idle record was evicted, not the running one
        assert store.find(busy_token) == attempt.record  # The running record stays in the table
    assert release.released == ["idle-0"]  # The running record was never removed, so nothing else is released


def test_a_failing_release_during_a_deferred_release_is_contained() -> None:
    """A release that raises when the attempt ends must not keep the store from finishing."""
    store = PendingSignInStore(clock=FakeClock())

    def failing(_challenge: object) -> None:
        """Simulate a release that fails when the attempt ends."""
        raise RuntimeError("synthetic release failure")

    store.set_release(failing)
    token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-m")
    with store.code_attempt(token) as attempt:
        assert isinstance(attempt, CodeAttempt)  # Admitted
        store.discard(token)  # Deferred release
    assert store.find(token) is None  # The record still left, and the failure was contained


def test_forget_ended_drops_the_record_without_a_second_release() -> None:
    """When the service already ended the challenge, the store forgets the record and releases nothing."""
    store, release = _store()
    token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-n")
    with store.code_attempt(token) as attempt:
        assert isinstance(attempt, CodeAttempt)  # Admitted
        store.forget_ended(attempt, released=True)  # The owner already ended the worker
    assert release.released == []  # No second release
    assert store.find(token) is None  # The record is gone


def test_an_expired_record_releases_its_challenge_when_it_is_found() -> None:
    """A lookup after the lifetime removes the record and releases its challenge."""
    clock = FakeClock()
    store, release = _store(clock)
    token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-c")
    clock.advance(PENDING_LIFETIME.total_seconds())  # The lifetime ends
    assert store.find(token) is None  # Expired records never match
    assert release.released == ["challenge-c"]  # The worker is released


def test_the_expiry_sweep_releases_every_expired_challenge_and_keeps_live_ones() -> None:
    """The sweep removes only the expired records, and releases each of their challenges."""
    clock = FakeClock()
    store, release = _store(clock)
    store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "old-one")  # Expires first
    clock.advance(PENDING_LIFETIME.total_seconds() - 1)  # Almost expired
    store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "live-one")  # Still live after the sweep
    clock.advance(2)  # The first record is now expired, the second is not
    assert store.purge_expired() == 1  # Exactly one record was removed
    assert release.released == ["old-one"]  # Only the expired challenge was released


def test_a_full_table_releases_the_oldest_challenge_when_a_new_one_is_issued() -> None:
    """Eviction for the table size releases the evicted record's challenge."""
    clock = FakeClock()
    store, release = _store(clock, max_records=10)
    for number in range(10):  # Fill the table, each record expiring a little later
        store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, f"challenge-{number}")
        clock.advance(1)
    store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "newest")  # One more than the table holds
    assert release.released == ["challenge-0"]  # The earliest-expiring challenge was evicted and released


def test_the_last_wrong_code_ends_the_record_and_releases_its_challenge() -> None:
    """Reaching the wrong-code limit removes the record, so its challenge is released."""
    store, release = _store()
    token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-d")
    for _ in range(WRONG_CODE_LIMIT):  # Each refused code counts once
        with store.code_attempt(token) as ticket:
            assert isinstance(ticket, CodeAttempt)  # The attempt is admitted
            ticket.wrong = True  # Mist refused the code
    assert release.released == ["challenge-d"]  # The limit ended the record and released the worker
    assert store.find(token) is None  # The record is gone


def test_a_code_attempt_in_flight_blocks_a_second_one_without_releasing_anything() -> None:
    """A running code attempt holds the slot, so a second attempt is refused and the record stays."""
    store, release = _store()
    token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-e")
    with store.code_attempt(token) as first:
        assert isinstance(first, CodeAttempt)  # The first attempt holds the slot
        with store.code_attempt(token) as second:
            assert second is None  # The second attempt is refused while the first runs
    assert release.released == []  # The busy refusal released nothing
    assert store.find(token) == first.record  # The challenge stays open for the next code


def test_a_missing_release_callback_does_not_break_the_store() -> None:
    """Without an owner callback, removal still succeeds and the record is gone."""
    store = PendingSignInStore(clock=FakeClock(), release=None)  # No release installed
    token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-f")
    store.discard(token)  # Nothing to release, and no error
    assert store.find(token) is None


def test_a_failing_release_is_contained_and_the_record_still_leaves() -> None:
    """A release that raises does not keep the record or stop the store."""
    store = PendingSignInStore(clock=FakeClock())

    def failing(_challenge: object) -> None:
        """Simulate a release that fails."""
        raise RuntimeError("synthetic release failure")

    store.set_release(failing)
    token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-g")
    store.discard(token)  # The failure is logged by type and swallowed
    assert store.find(token) is None  # The record still left the store


class ScriptedRelease:
    """Records each owner release call, and raises for the first ``failures`` calls as a broken owner would."""

    def __init__(self, failures: int = 0) -> None:
        """Start with the number of calls that must raise."""
        self.failures_left = failures  # Calls that still raise
        self.calls: list[str] = []  # Every call in order, including the failed ones

    def __call__(self, challenge: object) -> None:
        """Record the call, and raise a synthetic owner error while failures remain."""
        self.calls.append(str(challenge))  # Every attempt is recorded
        if self.failures_left > 0:  # Synthetic owner failure
            self.failures_left -= 1  # One failure is used up
            raise RuntimeError("synthetic owner release failure")  # Type only is logged


def test_an_immediate_release_failure_is_reported_and_a_retry_completes_it() -> None:
    """A failed owner release reports incomplete cleanup, and the same browser's retry releases the challenge once."""
    release = ScriptedRelease(failures=1)  # The first owner release fails
    store = PendingSignInStore(clock=FakeClock(), release=release)  # Under test
    token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-x")
    assert store.discard(token) is CleanupStatus.INCOMPLETE  # The failure is reported, not hidden
    assert store.find(token) is None  # The record still left the store
    assert store.cleanup_open(token) is True  # The open release is kept under this browser's token
    assert store.discard(token) is CleanupStatus.COMPLETE  # The browser's retry releases the challenge
    assert store.cleanup_open(token) is False  # Nothing is open now
    assert release.calls == ["challenge-x", "challenge-x"]  # One failure, one success, and no extra call


def test_repeated_discards_stay_incomplete_until_the_failed_release_succeeds() -> None:
    """A repeated sign-out of the same browser keeps reporting the open release until it completes."""
    release = ScriptedRelease(failures=2)  # The first two owner releases fail
    store = PendingSignInStore(clock=FakeClock(), release=release)  # Under test
    token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-y")
    assert store.discard(token) is CleanupStatus.INCOMPLETE  # First sign-out fails its own release
    assert store.discard(token) is CleanupStatus.INCOMPLETE  # The retry fails again, and nothing is lost
    assert store.discard(token) is CleanupStatus.COMPLETE  # The third attempt succeeds
    assert store.discard(token) is CleanupStatus.COMPLETE  # Nothing is open, so nothing runs again
    assert release.calls == ["challenge-y", "challenge-y", "challenge-y"]  # Exactly one call per attempt


def test_one_browsers_open_release_does_not_fail_or_retry_another_browsers_sign_out() -> None:
    """Two browsers share one store. The open release of browser A never affects browser B, and B never retries it."""
    release = ScriptedRelease(failures=1)  # Only the first release, which belongs to browser A, fails
    store = PendingSignInStore(clock=FakeClock(), release=release)  # Under test
    token_a = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-a")  # Browser A
    token_b = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-b")  # Browser B
    assert store.discard(token_a) is CleanupStatus.INCOMPLETE  # A's own release fails
    assert store.discard(token_b) is CleanupStatus.COMPLETE  # B is not affected by A's open release
    assert release.calls == ["challenge-a", "challenge-b"]  # B's sign-out did not run A's release again
    assert store.discard(None) is CleanupStatus.COMPLETE  # A sign-out without a cookie touches nothing
    assert store.cleanup_open(token_a) is True  # A still holds its open release
    assert store.cleanup_open(token_b) is False  # B holds nothing
    assert store.discard(token_a) is CleanupStatus.COMPLETE  # A's own retry completes its release
    assert release.calls == ["challenge-a", "challenge-b", "challenge-a"]  # Each release ran at its browser's sign-out


def test_open_releases_of_one_browser_move_under_one_token_that_its_retry_finds() -> None:
    """Consolidation keeps every open release of a browser under one token, so one cookie can retry all of them."""
    release = ScriptedRelease(failures=2)  # Both first releases fail
    store = PendingSignInStore(clock=FakeClock(), release=release)  # Under test
    first = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-c1")
    assert store.discard(first) is CleanupStatus.INCOMPLETE  # First release is open
    second = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-c2")
    assert store.discard(second) is CleanupStatus.INCOMPLETE  # Second release is open
    kept = store.consolidate_cleanup([first, second])  # One token for both open releases
    assert store.cleanup_open(kept) is True  # Something was open, and the one new token now holds it
    assert store.cleanup_open(first) is False and store.cleanup_open(kept) is True  # Moved, not copied
    assert store.consolidate_cleanup([first]) is None  # Nothing is left under the old token
    assert store.discard(kept) is CleanupStatus.COMPLETE  # The one retry releases both
    assert release.calls == ["challenge-c1", "challenge-c2", "challenge-c1", "challenge-c2"]


def test_a_held_challenge_is_released_by_a_retry_under_its_token() -> None:
    """A challenge that could not be released is held under a token, and that token's retry releases it."""
    release = ScriptedRelease()  # The retry succeeds
    store = PendingSignInStore(clock=FakeClock(), release=release)  # Under test
    slot = store.reserve_slot()  # The retained release uses a reserved slot, as the web path does
    kept = store.hold_challenge(None, "challenge-held", slot)  # The release failed, so the slot is kept under a token
    assert store.cleanup_open(kept) is True  # Held and open
    assert store.open_slots() == 1  # The held release still counts as one slot
    assert store.discard(kept) is CleanupStatus.COMPLETE  # The retry releases it
    assert release.calls == ["challenge-held"]  # Released once


def test_a_full_table_of_open_releases_refuses_a_new_challenge_until_one_completes() -> None:
    """Records and open releases share one bound. A full table refuses a challenge, and one completion frees a slot."""
    release = ScriptedRelease(failures=99)  # Every owner release fails at first
    store = PendingSignInStore(clock=FakeClock(), max_records=10, release=release)  # Table holds 10 entries
    tokens: list[str] = []  # One token per browser with an open release
    for number in range(10):  # Ten browsers, each with an open release
        token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, f"challenge-{number}")
        assert store.discard(token) is CleanupStatus.INCOMPLETE  # Each release stays open
        tokens.append(token)  # Kept for the browser's retry
    with pytest.raises(PendingCapacityError):  # The eleventh challenge has no room
        store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-new")
    release.failures_left = 0  # The owner recovers
    assert store.discard(tokens[0]) is CleanupStatus.COMPLETE  # One browser's retry frees one slot
    fresh = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-new")  # The freed slot takes the new challenge
    assert store.find(fresh).challenge == "challenge-new"  # The new record is live and holds the new challenge
    assert store.cleanup_open(tokens[0]) is False  # The completed release no longer holds a slot
    assert store.cleanup_open(tokens[1]) is True  # The other browsers' releases still hold theirs


def test_an_expired_record_whose_release_failed_stays_open_for_its_browser() -> None:
    """Expiry removes the record, but a failed release of it stays open for the browser that owns it."""
    clock = FakeClock()  # Moves only when the test says so
    release = ScriptedRelease(failures=1)  # The release fails during the sweep
    store = PendingSignInStore(clock=clock, release=release)  # Under test
    token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-e")
    clock.advance(PENDING_LIFETIME.total_seconds())  # The lifetime ends
    assert store.purge_expired() == 1  # The sweep removes the record, and its release fails
    assert store.cleanup_open(token) is True  # Not lost: it waits for the browser's retry
    assert store.discard(token) is CleanupStatus.COMPLETE  # The retry completes the release
    assert release.calls == ["challenge-e", "challenge-e"]  # One failed sweep, one retry


def test_a_failed_expiry_release_retries_on_a_later_sweep_without_browser_return() -> None:
    """The expiry sweep retries a failed release even when its browser does not return."""
    clock = FakeClock()  # Moves only when the test says so
    release = ScriptedRelease(failures=1)  # The first owner release fails
    store = PendingSignInStore(clock=clock, release=release)  # Under test
    token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-retry")
    clock.advance(PENDING_LIFETIME.total_seconds())  # The pending record expires
    assert store.purge_expired() == 1  # The first sweep removes the record and attempts its release
    assert store.cleanup_open(token) is True  # The failed release still holds one cleanup slot
    assert store.purge_expired() == 0  # A later sweep retries cleanup without a browser request
    assert store.cleanup_open(token) is False  # The successful retry frees its cleanup slot
    assert release.calls == ["challenge-retry", "challenge-retry"]  # One failure and one sweep retry


def test_reserved_slots_count_toward_the_bound_until_used_or_released() -> None:
    """A reserved slot is taken before a worker starts, so the table refuses one more reservation at its bound."""
    store = PendingSignInStore(clock=FakeClock(), max_records=10)  # Table holds 10 slots
    slots = [store.reserve_slot() for _ in range(10)]  # Ten sign-ins reserve before opening a worker
    assert all(slot is not None for slot in slots)  # Each reservation fits
    assert store.reserve_slot() is None  # The eleventh is refused before any worker would start
    store.release_slot(slots[0])  # One sign-in ends without a challenge
    assert store.open_slots() == 9  # The released slot is no longer counted
    store.reserve_slot()  # The freed slot is reserved again, so the table is full once more
    assert store.open_slots() == 10  # Ten slots are counted, nothing more


def test_an_issued_record_uses_its_reserved_slot_exactly_once() -> None:
    """Issuing with a reservation turns the slot into the record, and releasing it afterwards changes nothing."""
    store = PendingSignInStore(clock=FakeClock(), max_records=10)  # Table holds 10 slots
    slot = store.reserve_slot()  # One slot for one sign-in
    assert store.open_slots() == 1  # One slot is counted for the new reservation, before the issue
    token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-slot", slot=slot)  # Reservation becomes the record
    assert store.find(token).challenge == "challenge-slot"  # The record is live and holds the reserved challenge
    assert store.open_slots() == 1  # One slot in use, not two
    store.release_slot(slot)  # A later release of the same slot does nothing
    assert store.open_slots() == 1  # Still exactly one slot in use


def test_repeated_failed_holds_never_exceed_the_bound() -> None:
    """Each failed release keeps its reserved slot. Once the table is full, no more challenges are held."""
    store = PendingSignInStore(clock=FakeClock(), max_records=10)  # Table holds 10 slots
    held = 0  # Challenges kept under a retry token
    refused = 0  # Attempts refused before any worker would start
    for number in range(25):  # Far more failed releases than the table can hold
        slot = store.reserve_slot()  # Reserved before the worker, as the web path does
        if slot is None:  # Table full, so this sign-in is refused and no challenge is opened
            refused += 1  # Count only
            continue  # Nothing to hold
        store.hold_challenge(None, f"challenge-{number}", slot)  # The release failed, so the slot is kept
        held += 1  # One more retained release
    assert held == 10  # Exactly the table bound was held
    assert refused == 15  # The rest were refused, with no retained release added
    assert store.open_slots() == 10  # The bound is never exceeded


def test_a_discard_waits_for_a_release_that_another_thread_has_claimed() -> None:
    """A thread that removed a record waits for the release that another thread claimed from the shared queue."""
    a_started = threading.Event()  # Set when the other thread starts the release of challenge A
    a_gate = threading.Event()  # The test lets the release of challenge A finish
    calls: list[str] = []  # Every owner release, in order

    def owner_release(challenge: object) -> None:
        """Hold the release of challenge A until the test allows it."""
        calls.append(str(challenge))  # Recorded once for each release
        if challenge == "challenge-a":  # Only challenge A waits
            a_started.set()  # The flusher now runs the release
            assert a_gate.wait(5)  # Bounded, so a broken test cannot hang

    store = PendingSignInStore(clock=FakeClock(), release=owner_release)  # Under test
    token_a = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-a")
    token_b = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-b")  # Second browser, flushed by the other thread
    entered = threading.Event()  # Set when the discarding thread holds the queued release
    flush_gate = threading.Event()  # The test lets the discarding thread flush
    real_flush = store._flush_removed  # pylint: disable=protected-access  # Keep the real flush, change only timing

    def delayed_flush() -> None:
        """Hold the discarding thread before its flush, so another thread claims the queued release first."""
        if threading.current_thread().name == "discarder":  # Only the discarding thread waits here
            entered.set()  # The release is queued and not yet claimed
            assert flush_gate.wait(5)  # Bounded, so a broken test cannot hang
        real_flush()  # The real flush for every thread

    store._flush_removed = delayed_flush  # type: ignore[method-assign]  # Test seam for the flush timing
    outcome: dict[str, CleanupStatus] = {}  # Result of the discard
    discarder = threading.Thread(target=lambda: outcome.update(status=store.discard(token_a)), name="discarder")
    discarder.start()  # Removes the record and then pauses before its flush
    assert entered.wait(5)  # The release is queued while the discarder is paused
    flusher = threading.Thread(target=lambda: store.discard(token_b), name="flusher")
    flusher.start()  # Removes browser B, claims the queued release of A, and runs it
    assert a_started.wait(5)  # The other thread is inside the owner release
    flush_gate.set()  # The discarder flushes now and finds the queue empty
    discarder.join(0.2)  # Short wait, only to observe that the discarder is still blocked
    assert discarder.is_alive()  # It waits for the release that the flusher runs, so it reports nothing early
    a_gate.set()  # The owner release finishes
    flusher.join(5)  # The flusher ends after its release
    discarder.join(5)  # The discarder ends after the release is settled
    assert outcome["status"] is CleanupStatus.COMPLETE  # The release finished, so cleanup is complete
    assert sorted(calls) == ["challenge-a", "challenge-b"]  # Each release ran once, by the thread that claimed it


def test_a_sign_out_waits_for_the_running_attempt_and_then_reports_complete() -> None:
    """Sign-out from another thread waits for the in-flight code, which releases the challenge when it ends."""
    store, release = _store()  # Records every release
    token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-p")
    attempt_started = threading.Event()  # Set once the attempt holds its slot
    attempt_gate = threading.Event()  # The test lets the attempt end

    def run_attempt() -> None:
        """Hold one code attempt open until the test allows it to end."""
        with store.code_attempt(token) as ticket:  # Reserves the slot on the record
            assert isinstance(ticket, CodeAttempt)  # The attempt is admitted
            attempt_started.set()  # Sign-out may start now
            assert attempt_gate.wait(5)  # Bounded, so a broken test cannot hang

    attempt = threading.Thread(target=run_attempt, name="attempt")
    attempt.start()  # The in-flight code
    assert attempt_started.wait(5)  # The attempt is running
    outcome: dict[str, CleanupStatus] = {}  # Result of the sign-out
    sign_out = threading.Thread(target=lambda: outcome.update(status=store.discard(token)), name="sign-out")
    sign_out.start()  # Sign-out while the code still runs
    sign_out.join(0.2)  # Short wait, only to observe that sign-out is still blocked
    assert sign_out.is_alive()  # It waits for the attempt instead of reporting early
    assert release.released == []  # The worker is still in use, so nothing is released yet
    attempt_gate.set()  # The code ends, and the attempt releases its challenge
    attempt.join(5)  # The attempt ends
    sign_out.join(5)  # Sign-out returns once the release is settled
    assert outcome["status"] is CleanupStatus.COMPLETE  # The release finished, so cleanup is complete
    assert release.released == ["challenge-p"]  # Released once, when the attempt ended


def test_a_failed_release_after_a_running_attempt_stays_incomplete_until_a_retry() -> None:
    """A release deferred to the attempt's own thread never waits for itself, and a failure stays open."""
    release = ScriptedRelease(failures=1)  # The release that the attempt triggers fails
    store = PendingSignInStore(clock=FakeClock(), release=release)  # Under test
    token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-r")
    waits: list[list[object]] = []  # Every bounded wait that the store starts
    real_wait = store._wait_for  # pylint: disable=protected-access  # Record only, the behavior is unchanged

    def recording_wait(releases: list[object]) -> None:
        """Record the wait, then run it as the store does."""
        waits.append(releases)  # Any wait here would be for the attempt on this same thread
        real_wait(releases)  # Unchanged behavior

    store._wait_for = recording_wait  # type: ignore[method-assign]  # Test seam that observes the waits
    with store.code_attempt(token) as ticket:
        assert isinstance(ticket, CodeAttempt)  # The attempt is admitted
        assert store.discard(token) is CleanupStatus.INCOMPLETE  # The release waits for this attempt, so it is open
        assert [waited for waited in waits if waited] == []  # The thread never waited for the attempt that it runs
    assert release.calls == ["challenge-r"]  # Ran once when the attempt ended, and it failed
    assert store.cleanup_open(token) is True  # The failure is still open for this browser
    assert store.discard(token) is CleanupStatus.COMPLETE  # The browser's retry releases the challenge


def test_an_owner_end_that_failed_keeps_the_release_open_until_a_retry() -> None:
    """When the owner reports a failed end, the store does not claim complete, and the retry runs the release."""
    release = ScriptedRelease()  # The release succeeds when the store runs it
    store = PendingSignInStore(clock=FakeClock(), release=release)  # Under test
    token = store.issue(SYNTHETIC_NAME, SYNTHETIC_CLOUD, "challenge-s")
    with store.code_attempt(token) as ticket:  # The owner ends the challenge during this attempt
        assert isinstance(ticket, CodeAttempt)  # The attempt is admitted
        store.forget_ended(ticket, released=False)  # The owner reports that its end failed
    assert store.cleanup_open(token) is True  # The failed end is not reported as complete
    assert release.calls == []  # The store does not release the challenge by itself
    assert store.discard(token) is CleanupStatus.COMPLETE  # The browser's retry runs the release once
    assert release.calls == ["challenge-s"]  # Exactly one retry call
