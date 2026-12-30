"""Bounded table of in-flight sign-in attempts, keyed by browser.

Lock order is always the browser lock first, then the ledger lock. The ledger lock is held only for bookkeeping.
It is never held while a pending record is issued, so one browser's slow issue blocks only that browser.
"""

from __future__ import annotations

import threading  # Lock objects and the mutex that guards the lock table
from collections.abc import Callable, Iterator  # Clock type and the section context
from contextlib import contextmanager  # Holds the browser lock for one section
from dataclasses import dataclass, field  # The core that joins the ledger with the browser locks
from datetime import UTC, datetime  # Clock default, in UTC

from src.mist.access.auth.operator.sessions.browser_attempts.admission import Admission, Ledger
from src.mist.access.auth.operator.sessions.browser_attempts.attempt import CancelledAttempts, SignInAttempt
from src.mist.access.auth.operator.sessions.browser_attempts.identity import BrowserIdentity
from src.mist.access.auth.operator.sessions.browser_attempts.retained import RetainedTokens, RetentionPolicy


class InFlightLimit:
    """Bounds for the number of attempts held at once across every browser."""

    DEFAULT = 256  # Attempts held at once when no size is given
    MINIMUM = 1  # Smallest table the registry accepts
    MAXIMUM = 10000  # Largest table the registry accepts

    @classmethod
    def checked(cls, value: int) -> int:
        """Return the size when it is in range, and raise ValueError when it is not."""
        if not cls.MINIMUM <= value <= cls.MAXIMUM:  # Reject a size outside the bounds
            raise ValueError("max_in_flight is outside the allowed range")  # Configuration error, no value echoed
        return value  # The size is in range


@dataclass(eq=False)  # Identity semantics, so each lock entry is its own object
class _Hold:
    """One browser lock and the number of requests that hold a reference to it."""

    lock: threading.Lock  # Serializes one browser's sections and its cancel
    users: int  # Requests that hold this lock now, removed when the count reaches zero


@dataclass(eq=False)  # The lock table is compared by identity, never by its contents
class BrowserLocks:
    """Hands out one lock per browser, removes it when the last user leaves, and never holds two locks at once.

    The table mutex is held only while a reference is counted. It is never held while a browser lock is acquired.
    Entries exist only while a request uses them, so the table size is bounded by the number of concurrent users.
    """

    _mutex: threading.Lock = field(default_factory=threading.Lock)  # Guards the table of entries, and nothing else
    _holds: dict[str, _Hold] = field(default_factory=dict)  # Lock entries for browsers that have a user now

    def hold(self, browser_key: str) -> threading.Lock:
        """Count one user of a browser's lock, creating the entry when needed, and return the lock to acquire."""
        with self._mutex:  # Count under the mutex, so the entry cannot be removed while it is in use
            hold = self._holds.get(browser_key)  # The entry, if another request uses this browser now
            if hold is None:  # No user yet, so the entry is created for this request
                hold = _Hold(lock=threading.Lock(), users=0)  # A fresh lock for this browser
                self._holds[browser_key] = hold  # Kept until the last user leaves
            hold.users += 1  # This request is one more user
            return hold.lock  # The caller acquires it after the mutex is released

    def let_go(self, browser_key: str) -> None:
        """Remove one user of a browser's lock, and remove the entry when no user is left."""
        with self._mutex:  # Count under the mutex, the same mutex as hold
            hold = self._holds[browser_key]  # The entry that hold created for this request
            hold.users -= 1  # This request has left the browser's lock
            if hold.users == 0:  # No user is left, so the entry is no longer needed
                del self._holds[browser_key]  # The table shrinks back

    def active_count(self) -> int:
        """Return how many browser lock entries exist now, for tests and for the table size bound."""
        with self._mutex:  # Read under the mutex
            return len(self._holds)  # Entries with at least one user


@dataclass(eq=False)  # Identity semantics, so each core belongs to exactly one table
class AttemptCore:
    """Joins the shared ledger with the per-browser locks, and runs one browser section at a time."""

    ledger: Ledger  # Shared bookkeeping, guarded by its own lock
    browsers: BrowserLocks = field(default_factory=BrowserLocks)  # One lock per browser inside a section or a cancel

    @contextmanager
    def section(self, attempt: SignInAttempt) -> Iterator[Admission]:
        """Hold this attempt's browser lock for the whole block. Other browsers are not blocked by it."""
        key = attempt.browser_key  # The browser whose lock this section holds
        lock = self.browsers.hold(key)  # Count the user and get this browser's lock
        try:  # The count is released however the section leaves
            with lock:  # Browser lock first, then the ledger lock inside each admission step
                yield Admission(attempt, self.ledger)  # Valid in this block only
        finally:  # The browser lock is already released here
            self.browsers.let_go(key)  # The entry is removed when no user is left


class AttemptTable:
    """Tracks the attempts in flight for each browser and cancels them by generation. Bounded and thread-safe."""

    def __init__(
        self,
        max_in_flight: int = InFlightLimit.DEFAULT,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        policy: RetentionPolicy | None = None,
    ) -> None:
        """Store the checked size, the retention policy, and create an empty ledger and its browser locks."""
        retained = RetainedTokens(policy or RetentionPolicy.standard(clock))  # Reserved tokens, held until released
        ledger = Ledger(retained=retained, max_in_flight=InFlightLimit.checked(max_in_flight))  # Shared bookkeeping
        self.core = AttemptCore(ledger)  # Sections and the browser locks, built over that ledger

    def begin(self, browser_token: str) -> SignInAttempt | None:
        """Register one attempt for a browser identity. Return None when the table is full."""
        key = BrowserIdentity.key_of(browser_token)  # Table key for this browser
        ledger = self.core.ledger  # The shared bookkeeping for this table
        with ledger.lock:  # Bookkeeping only, so another browser's issue never blocks this call
            if sum(len(attempts) for attempts in ledger.live.values()) >= ledger.max_in_flight:  # Table full
                return None  # The caller refuses the request as busy
            attempt = SignInAttempt(browser_key=key, generation=ledger.generations.get(key, 0))  # Current generation
            ledger.live.setdefault(key, []).append(attempt)  # Track until the caller ends it
            return attempt  # The caller owns the attempt until end

    def end(self, attempt: SignInAttempt) -> None:
        """Remove a finished attempt. Its reserved tokens stay held, so a later sign-out still reaches them."""
        ledger = self.core.ledger  # The shared bookkeeping for this table
        with ledger.lock:  # Bookkeeping only
            attempts = ledger.live.get(attempt.browser_key, [])  # Attempts still in flight for this browser
            attempts[:] = [item for item in attempts if item is not attempt]  # Remove only this object, by identity
            if not attempts:  # No attempt is left for this browser
                ledger.live.pop(attempt.browser_key, None)  # Drop the empty list
                ledger.generations.pop(attempt.browser_key, None)  # No stale generation is needed either

    def discard_session_digest(self, token_digest: str) -> None:
        """Release one retained session entry after the session store confirms successful cleanup."""
        ledger = self.core.ledger  # The shared bookkeeping for this table
        with ledger.lock:  # Serialize removal with reservation and browser cancellation
            ledger.retained.discard_session_digest(token_digest)  # Keep pending entries and other sessions

    def cancel(self, browser_token: str | None) -> CancelledAttempts:
        """Make every in-flight attempt stale, and take back every token this browser still holds.

        The browser lock is taken first, so a section that is issuing a record for this browser finishes before
        the cancel takes its tokens. A record can then never be kept after its cancel has already run.
        """
        if browser_token is None or not BrowserIdentity.is_valid(browser_token):  # No identity, nothing is bound
            return CancelledAttempts()  # Nothing to cancel
        key = BrowserIdentity.key_of(browser_token)  # Table key for this browser
        ledger = self.core.ledger  # The shared bookkeeping for this table
        lock = self.core.browsers.hold(key)  # Count the user and get this browser's lock
        try:  # The count is released however the cancel leaves
            with lock:  # Browser lock first, then the ledger lock below
                with ledger.lock:  # Bump and take as one step
                    if ledger.live.get(key):  # Attempts in flight are stale from now on
                        ledger.generations[key] = ledger.generations.get(key, 0) + 1  # Every older attempt is stale
                    sessions, pending = ledger.retained.take(key)  # Held tokens are taken back here, once
                    return CancelledAttempts(tuple(sessions), tuple(pending))  # Tokens for the caller to release
        finally:  # The browser lock is already released here
            self.core.browsers.let_go(key)  # The entry is removed when no user is left
