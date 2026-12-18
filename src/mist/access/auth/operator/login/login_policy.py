"""Bounded login policy for operator sign-in: attempt limits, pending second-factor records, and transport checks.

The numbers follow ``design/data-model.md`` (DM-L1 to DM-L6, DM-F2). Every table is keyed by a SHA-256
digest, so no raw email, token, or client address is kept as a key. Each table has a fixed size, and
expired entries are removed on each use. Nothing in this module stores a password or a second-factor code.
"""

from __future__ import annotations

import hashlib  # Digests keep raw identifiers out of every table key
import ipaddress  # Parses client addresses for the loopback check
import logging  # Module logger for policy decisions, never for identifiers
import secrets  # Random pending tokens that the browser holds
import threading  # Guards every table across request threads
import time  # Monotonic clock that bounds the wait for a release another thread runs
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager  # Reserves and releases attempt slots around one worker call
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Any

logger = logging.getLogger(__name__)  # Module logger, named after this file

PENDING_COOKIE_NAME = "misthelper_operator_pending"  # Cookie that carries only the pending token (DM-C2)
PENDING_LIFETIME = timedelta(seconds=300)  # Pending second-factor sign-in lifetime (DM-L4)
PENDING_MAX_RECORDS = 100  # Pending records held at once, oldest removed first (DM-L5)
WRONG_CODE_LIMIT = 3  # Wrong second-factor codes allowed per pending record (DM-L3)
SECOND_FACTOR_LOCK = timedelta(seconds=900)  # Refusal for a login name after the code limit (DM-L3w)
DEFAULT_NAME_FAILURES = 5  # Failures allowed per login name in one window (DM-L1)
DEFAULT_ADDRESS_FAILURES = 20  # Failures allowed per client address in one window (DM-L2)
DEFAULT_WINDOW = timedelta(seconds=900)  # Length of the fixed window for both attempt limits (DM-L1w, DM-L2w)
DEFAULT_MAX_KEYS = 10000  # Keys held per attempt table, oldest idle window removed first (DM-L6)
TOKEN_BYTES = 32  # Random bytes in a pending token (DM-C3)
RELEASE_WAIT_SECONDS = 10.0  # Longest wait for a challenge release that another thread or attempt must finish


class AttemptOutcome(Enum):
    """How one login attempt counts against the attempt limits."""

    SUCCESS = "success"  # Clears the failure counts for the login name and the client address
    FAILURE = "failure"  # Counts one failure for the login name and the client address
    NEUTRAL = "neutral"  # Counts nothing, for example the expected first step of a second factor


@dataclass
class AttemptTicket:
    """One reserved login attempt. The outcome decides how the limits count it."""

    name_key: str  # Digest of the lowercased login name
    address_key: str  # Digest of the socket peer address
    outcome: AttemptOutcome = AttemptOutcome.FAILURE  # An attempt with no recorded outcome counts as a failure


@dataclass
class _Window:
    """Failure count and in-flight reservations for one key inside one fixed window."""

    started: datetime  # UTC start of the current window
    failures: int = 0  # Failures recorded inside the window
    in_flight: int = 0  # Attempts reserved and not yet finished


class _WindowTable:
    """A bounded table of fixed windows for one kind of key. The caller holds the lock."""

    def __init__(self, limit: int, window: timedelta, max_keys: int) -> None:
        """Store the failure limit, the window length, and the table size."""
        self._limit = limit  # Failures allowed inside one window
        self._window = window  # Length of one fixed window
        self._max_keys = max_keys  # Most keys held at once
        self._entries: dict[str, _Window] = {}  # One window per key digest

    def tracked_count(self) -> int:
        """Return how many keys the table holds, expired ones included until the next purge."""
        return len(self._entries)  # Used by the bound tests and by the purge

    def purge(self, now: datetime) -> None:
        """Remove every window that has ended and has no attempt in flight."""
        expired = [key for key, entry in self._entries.items() if self._ended(entry, now) and entry.in_flight == 0]
        for key in expired:  # Each ended window with no running attempt
            del self._entries[key]  # Forget the old count

    def admits(self, key: str, now: datetime) -> bool:
        """Return True when one more attempt for this key may start now."""
        entry = self._live(key, now)  # The current window, or None when the key is new
        if entry is None:  # A new key needs room in the table
            return len(self._entries) < self._max_keys or self._evict_oldest_idle()  # Room or a freed slot
        return entry.failures + entry.in_flight < self._limit  # Failures and running attempts both count

    def reserve(self, key: str, now: datetime) -> None:
        """Count one running attempt for this key. Call only after admits returned True."""
        entry = self._live(key, now)  # Current window for the key
        if entry is None:  # First attempt in a new window
            entry = _Window(started=now)  # Start the window now
            self._entries[key] = entry  # Store it under the key digest
        entry.in_flight += 1  # The attempt counts against the limit while it runs

    def finish(self, key: str, outcome: AttemptOutcome, now: datetime) -> None:
        """Release one running attempt and apply its outcome to the window."""
        entry = self._entries.get(key)  # The window that the attempt reserved
        if entry is None:  # The window was removed while the attempt ran
            entry = _Window(started=now)  # Start a fresh window to record the outcome
        entry.in_flight = max(0, entry.in_flight - 1)  # The attempt is no longer running
        if self._ended(entry, now):  # The window ended while the attempt ran
            entry.started, entry.failures = now, 0  # Begin a new window with no failures
        if outcome is AttemptOutcome.SUCCESS:  # A success clears the failure count
            entry.failures = 0  # Forget earlier failures
        elif outcome is AttemptOutcome.FAILURE:  # A failure adds one to the count
            entry.failures += 1  # Count this failure
        self._store_or_drop(key, entry)  # Keep the window only while it still matters

    def _store_or_drop(self, key: str, entry: _Window) -> None:
        """Keep a window with a count or a running attempt, and drop an empty one."""
        if entry.failures == 0 and entry.in_flight == 0:  # Nothing left to count
            self._entries.pop(key, None)  # Remove the empty window
            return  # Done
        self._entries[key] = entry  # Keep the window under its key

    def _live(self, key: str, now: datetime) -> _Window | None:
        """Return the current window for a key, restarting an ended window that has a running attempt."""
        entry = self._entries.get(key)  # The stored window, if any
        if entry is None:  # Unknown key
            return None  # No window yet
        if not self._ended(entry, now):  # The window is still open
            return entry  # Use it
        if entry.in_flight == 0:  # An ended window nobody is using
            del self._entries[key]  # Drop it so the caller starts a new one
            return None  # No live window
        entry.started, entry.failures = now, 0  # A running attempt keeps the entry, so restart its window
        return entry  # Live window with the running attempt still counted

    def _ended(self, entry: _Window, now: datetime) -> bool:
        """Return True when the window length has passed since its start."""
        return now - entry.started >= self._window  # Fixed window boundary

    def _evict_oldest_idle(self) -> bool:
        """Remove the oldest window that has no running attempt. Return False when none can be removed."""
        idle = [
            (entry.failures > 0, entry.started, key) for key, entry in self._entries.items() if entry.in_flight == 0
        ]
        if not idle:  # Every window is in use, so no slot can be freed
            return False  # The caller refuses the new key
        _, _, oldest_key = min(idle)  # Windows with no failures go first, then the oldest window
        del self._entries[oldest_key]  # Free its slot
        logger.info("Login attempt table was full, so the oldest window was removed")  # Count only, no key
        return True  # A slot is free now


class FixedWindowLoginThrottle:
    """Refuses a login name or a client address after too many failures in one window, inside one process.

    Each attempt reserves a slot before the worker call. A running attempt counts toward the limit, so
    concurrent attempts cannot exceed it. Each worker process keeps its own counts. The portal runs one
    Gunicorn worker process, so these counts are the portal's counts.
    """

    def __init__(
        self,
        max_failures: int,
        window: timedelta,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        max_address_failures: int = DEFAULT_ADDRESS_FAILURES,
        max_keys: int = DEFAULT_MAX_KEYS,
    ) -> None:
        """Store the limits, the window, and the clock. Refuse values outside the DM-L bounds."""
        _check_range("max_failures", max_failures, 1, 20)  # DM-L1 bounds
        _check_range("max_address_failures", max_address_failures, 1, 200)  # DM-L2 bounds
        _check_range("max_keys", max_keys, 100, 100000)  # DM-L6 bounds
        if not timedelta(seconds=60) <= window <= timedelta(seconds=3600):  # DM-L1w and DM-L2w bounds
            raise ValueError("window must be between 60 and 3600 seconds")  # Refuse an out-of-range window
        self._clock = clock  # Time source, injected so tests control the window
        self._names = _WindowTable(max_failures, window, max_keys)  # Table for login names
        self._addresses = _WindowTable(max_address_failures, window, max_keys)  # Table for client addresses
        self._lock = threading.Lock()  # Guards both tables across request threads

    def tracked_keys(self) -> tuple[int, int]:
        """Return the number of names and addresses that the tables hold now."""
        with self._lock:  # Read both counts under the lock
            return self._names.tracked_count(), self._addresses.tracked_count()  # Name count, address count

    @contextmanager
    def attempt(self, name_key: str, address_key: str) -> Iterator[AttemptTicket | None]:
        """Reserve one attempt for the name and the address. Yield None when either limit is reached."""
        ticket = self._reserve(name_key, address_key)  # Check and reserve both keys under one lock
        if ticket is None:  # A limit is reached, so no worker may start
            yield None  # The caller refuses the attempt
            return  # Nothing to release
        try:  # Release the reservation however the caller leaves the block
            yield ticket  # The caller runs one worker call and sets the outcome
        finally:  # Runs on success, refusal, and error alike
            self._release(ticket)  # Apply the outcome and free the slot

    def _reserve(self, name_key: str, address_key: str) -> AttemptTicket | None:
        """Reserve both keys when both tables admit the attempt. Reserve neither otherwise."""
        with self._lock:  # Admission and reservation are one step, so no race is possible
            now = self._clock()  # One instant for this decision
            self._names.purge(now)  # Remove ended idle names first
            self._addresses.purge(now)  # Remove ended idle addresses first
            if not (self._names.admits(name_key, now) and self._addresses.admits(address_key, now)):  # Either limit
                logger.info("Operator sign-in refused: an attempt limit is reached")  # Reason only
                return None  # Refused before any worker starts
            self._names.reserve(name_key, now)  # Count the running attempt for the name
            self._addresses.reserve(address_key, now)  # Count the running attempt for the address
            logger.debug("Operator sign-in attempt reserved")  # Count only
            return AttemptTicket(name_key=name_key, address_key=address_key)  # The caller's reservation

    def _release(self, ticket: AttemptTicket) -> None:
        """Apply the ticket outcome to both keys and free the running slot."""
        with self._lock:  # Release under the same lock as the reservation
            now = self._clock()  # One instant for the release
            self._names.finish(ticket.name_key, ticket.outcome, now)  # Apply to the name, so a success clears it
            # A success clears only the name. The address counter keeps its failures, so a known account cannot reset it
            address_outcome = AttemptOutcome.NEUTRAL if ticket.outcome is AttemptOutcome.SUCCESS else ticket.outcome
            self._addresses.finish(ticket.address_key, address_outcome, now)  # Apply to the address
        logger.debug("Operator sign-in attempt finished with outcome %s", ticket.outcome.value)  # Outcome only


class CleanupStatus(Enum):
    """Whether every challenge release that the store tracks has finished without error."""

    COMPLETE = "complete"  # No release is open, no release failed, and no release was lost
    INCOMPLETE = "incomplete"  # A release is open or failed, or the tracking table overflowed


class ReleaseState(Enum):
    """Where one challenge release stands. A failed release stays open until a later retry succeeds."""

    OWNED = "owned"  # The record still holds the challenge, so no release is due
    DEFERRED = "deferred"  # The record left the table, and the running code attempt queues the release when it ends
    QUEUED = "queued"  # Ready to run, and no thread has claimed it yet
    RUNNING = "running"  # One thread claimed it and runs the owner release now
    RELEASED = "released"  # The owner release succeeded, or the owner already ended the challenge
    FAILED = "failed"  # The owner release raised, so the challenge may still be open


_QUEUABLE_STATES = frozenset({ReleaseState.OWNED, ReleaseState.DEFERRED, ReleaseState.FAILED})  # May start a run
_OPEN_STATES = frozenset({ReleaseState.OWNED, ReleaseState.DEFERRED})  # Settled by the owner end of an attempt


class PendingCapacityError(Exception):
    """Raised when open challenges and retained releases fill the pending table, so no new challenge is kept."""


@dataclass(eq=False)  # Identity equality, so each reservation is one object
class PendingSlot:
    """One reserved place in the pending table, held from before a worker starts until it is used or released."""

    held: bool = True  # False once the slot became a record or a retained release, or was released


@dataclass(eq=False)  # Identity equality, so each release is one tracked object
class ChallengeRelease:
    """One owner release for one open challenge. It stays under its token digest until the release succeeds."""

    challenge: object  # Owner handle of the open worker
    state: ReleaseState  # Where this release stands now
    key: str  # Digest of the browser token that owns this release, which is the only retry path
    owner_thread: int | None = None  # Thread of the running attempt that defers this release, or None
    settled: threading.Event = field(default_factory=threading.Event)  # Set when the release is RELEASED or FAILED


@dataclass
class PendingSignIn:
    """One half-finished sign-in that waits for a second-factor code. It holds no password and no code."""

    name_digest: str  # SHA-256 of the lowercased login name (DM-F2.login_name_digest)
    cloud: str  # Exact catalog host that the challenge was opened against
    wrong_code_count: int  # Wrong codes so far, from 0 to WRONG_CODE_LIMIT
    in_flight: int  # Code attempts running now, which count toward the limit
    expires_at: datetime  # Time after which the record is removed (DM-L4)
    challenge: object | None = None  # Owner handle of the open worker, released when the record leaves the store
    retired: bool = False  # True when the record left the table while a code attempt still ran on it
    release: ChallengeRelease | None = None  # Release of the challenge, created with the record
    attempt_thread: int | None = None  # Thread of the running code attempt, set while in_flight is above zero


@dataclass
class CodeAttempt:
    """One reserved second-factor attempt. The caller sets ``wrong`` when Mist refused the code."""

    record_key: str  # Digest of the pending token that owns the record
    record: PendingSignIn  # The live record that this attempt reserved, so the attempt owns its challenge
    challenge: object | None = None  # The open challenge handle that this attempt must finish
    wrong: bool = False  # True when the code did not pass, so the wrong-code count rises
    limit_reached: bool = False  # Set on release when this wrong code ended the pending sign-in
    handed_over: bool = False  # True when the verified session or the service took over the challenge
    retired: bool = False  # Set on release when the record was removed while this attempt ran


class PendingSignInStore:  # pylint: disable=too-many-instance-attributes  # Each attribute holds one store fact
    """Holds the pending second-factor records and the login-name refusals, all bounded and expiring."""

    def __init__(
        self,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        max_records: int = PENDING_MAX_RECORDS,
        max_locked_names: int = DEFAULT_MAX_KEYS,
        release: Callable[[object], None] | None = None,
        release_wait_seconds: float = RELEASE_WAIT_SECONDS,
    ) -> None:
        """Store the clock, table sizes, the release, and the wait limit. Each table drops its oldest entry."""
        _check_range("max_records", max_records, 10, 1000)  # DM-L5 bounds
        _check_range("max_locked_names", max_locked_names, 100, 100000)  # DM-L6 bounds
        self._clock = clock  # Time source for expiry, injected for tests
        self._max_records = max_records  # Pending records held at once (DM-L5)
        self._max_locked_names = max_locked_names  # Refused login names held at once (DM-L6)
        self._release_challenge: Callable[[object], None] | None = release  # Owner cleanup for each open challenge
        self._release_wait_seconds = release_wait_seconds  # Longest wait for a release that another thread runs
        self._records: dict[str, PendingSignIn] = {}  # One record per pending token digest
        self._locked_until: dict[str, datetime] = {}  # Refusal end per login-name digest
        self._ready: list[ChallengeRelease] = []  # Queued releases, claimed by the first thread that flushes
        self._cleanups: dict[str, list[ChallengeRelease]] = {}  # Open releases per token digest, for that browser only
        self._cleanup_total = 0  # Open releases held in _cleanups, counted against max_records with the records
        self._reserved = 0  # Slots reserved before a worker starts, counted against max_records until used
        self._lock = threading.Lock()  # Guards both tables across request threads

    def set_release(self, release: Callable[[object], None]) -> None:
        """Install the owner cleanup that runs for every challenge whose record leaves the store."""
        self._release_challenge = release  # Called outside the lock, so it may take other locks

    def tracked_count(self) -> int:
        """Return how many pending records the store holds now."""
        with self._lock:  # Read under the lock
            return len(self._records)  # Records held, expired ones included until the next purge

    def reserve_slot(self) -> PendingSlot | None:
        """Hold one slot for a sign-in that is about to open a worker. Return None when the table is full.

        Records, retained releases, and other reservations share ``max_records``. Release the slot with
        ``release_slot`` unless ``issue`` or ``hold_challenge`` uses it.
        """
        with self._lock:  # Expire and make room under the lock
            self._purge_records(self._clock())  # Expired records leave first, and their releases are queued
            if len(self._records) >= self._max_records:  # Record table full
                self._remove_oldest_record()  # Oldest record leaves first, and its release is queued
        self._flush_removed()  # Run the queued releases outside the lock, so a success frees its slot first
        with self._lock:  # Check and reserve as one step, so the bound cannot be exceeded
            if self._open_slots_locked() >= self._max_records:  # Records, releases, and reservations are full
                return None  # The caller refuses before any worker starts
            self._reserved += 1  # One more slot is held for this sign-in
            return PendingSlot()  # The caller must release or use it

    def release_slot(self, slot: PendingSlot) -> None:
        """Give back a reserved slot that was not used. A slot that was already used or released does nothing."""
        with self._lock:  # Count under the lock
            if slot.held:  # Still reserved, so give it back
                slot.held = False  # The slot is no longer reserved
                self._reserved -= 1  # One slot is free again

    def open_slots(self) -> int:
        """Return how many slots the table counts now: records, retained releases, and reservations."""
        with self._lock:  # Read under the lock
            return self._open_slots_locked()  # Same count as the bound

    def _open_slots_locked(self) -> int:
        """Return the number of slots in use. The caller holds the lock."""
        return len(self._records) + self._cleanup_total + self._reserved  # One bound for all three

    def issue(
        self,
        name_digest: str,
        cloud: str,
        challenge: object | None = None,
        slot: PendingSlot | None = None,
    ) -> str:
        """Create one pending record and return its browser token. The token is never stored raw.

        A reserved ``slot`` becomes the record. Without one, the record takes a slot from the table now.
        Raise ``PendingCapacityError`` when the table is full, and then the slot stays reserved for the caller.
        """
        with self._lock:  # Purge and evict under the lock
            self._purge_records(self._clock())  # Remove expired records first, and their releases are queued
            if len(self._records) >= self._max_records:  # Record table full
                self._remove_oldest_record()  # Oldest record leaves first, and its release is queued
        self._flush_removed()  # Run the queued releases outside the lock, so a success frees its slot first
        with self._lock:  # Check and insert as one step, so the bound cannot be exceeded
            own = 1 if slot is not None and slot.held else 0  # The reserved slot this record will use
            if self._open_slots_locked() - own >= self._max_records:  # Full, not counting this record's own slot
                raise PendingCapacityError("pending sign-in table is full of open challenges")  # Fixed text
            if slot is not None and own:  # The reservation becomes the record, so it is used exactly once
                slot.held = False  # Used, and it is no longer reserved
                self._reserved -= 1  # The record now counts in the record table instead
            now = self._clock()  # One instant for this record
            token = secrets.token_urlsafe(TOKEN_BYTES)  # Random browser token (DM-C3)
            key = _digest(token)  # Store only the digest of the token
            self._records[key] = PendingSignIn(
                name_digest=name_digest,  # Login name digest for the match and the lock
                cloud=cloud,  # Catalog host for the match
                wrong_code_count=0,  # No wrong codes yet
                in_flight=0,  # No code attempt running yet
                expires_at=now + PENDING_LIFETIME,  # Fixed lifetime from creation
                challenge=challenge,  # The open worker that the code step will finish
                release=(
                    ChallengeRelease(challenge=challenge, state=ReleaseState.OWNED, key=key)  # Token's handle
                    if challenge is not None
                    else None
                ),
            )
            logger.info("Operator sign-in is waiting for a second-factor code")  # Event only
        return token  # The caller sets it in the pending cookie

    def find(self, token: str | None) -> PendingSignIn | None:
        """Return the live record for a browser token, or None. An expired record is removed."""
        if not token:  # No cookie means no record
            return None  # Nothing to match
        with self._lock:  # Read and expire under the lock
            record = self._records.get(_digest(token))  # Record for this token digest
            if record is None:  # Unknown or forged token
                return None  # Nothing to match
            if self._clock() >= record.expires_at:  # The lifetime has passed
                self._drop_locked(_digest(token))  # Remove the expired record and queue its challenge
                logger.info("Pending operator sign-in expired and was removed")  # Event only
                record = None  # Expired records never match
        self._flush_removed()  # Release an expired challenge outside the lock
        return record  # Live record, returned by reference for the caller's read only

    def discard(self, token: str | None) -> CleanupStatus:
        """End the record for a browser token, then retry only that browser's open releases.

        Another browser's open releases are never retried or waited for. A release that the calling thread
        must finish itself is not awaited, so the result is INCOMPLETE until that attempt ends.
        """
        if not token:  # No cookie means nothing to end
            return CleanupStatus.COMPLETE  # This browser holds nothing
        key = _digest(token)  # Only this browser's digest is read or changed
        with self._lock:  # End the record under the lock
            self._drop_locked(key)  # Missing tokens are ignored, and the release is kept under this digest
        return self._retry_key(key)  # Retry this browser's releases only

    def cleanup_open(self, token: str | None) -> bool:
        """Return True while the browser token still holds an open release that must be retried."""
        if not token:  # No cookie means no release
            return False  # Nothing is open
        with self._lock:  # Read under the lock
            return bool(self._cleanups.get(_digest(token)))  # Open releases of this token only

    def consolidate_cleanup(self, tokens: list[str | None]) -> str | None:
        """Move every open release of the given tokens under one new token, and return that token.

        Return None when no listed token holds an open release. The caller sets the returned token as the
        pending cookie, so the browser can retry. A moved release keeps its state and its wait handle.
        """
        keys = list(dict.fromkeys(_digest(token) for token in tokens if token))  # Listed digests, in caller order
        with self._lock:  # Move under the lock
            moved = [release for key in keys for release in self._cleanups.pop(key, [])]  # Open releases found
            if not moved:  # Nothing is open for these tokens
                return None  # The browser needs no cookie for cleanup
            kept = secrets.token_urlsafe(TOKEN_BYTES)  # New token for the browser to hold
            kept_key = _digest(kept)  # Digest that the moved releases now belong to
            for release in moved:  # Each open release moves under the new digest
                release.key = kept_key  # Later settles find the release under its new digest
            self._cleanups[kept_key] = moved  # One entry holds every moved release
        logger.info("Operator challenge cleanup is kept for one browser retry, with %d release(s)", len(moved))
        return kept  # Count only, never the token

    def hold_challenge(self, token: str | None, challenge: object, slot: PendingSlot) -> str:
        """Keep a challenge whose release failed, under a token, so a later retry releases it. Return that token.

        The reserved ``slot`` becomes the retained release, so the table bound still holds. Without a token,
        a new one is made. The caller sets it as the pending cookie.
        """
        kept = token if token else secrets.token_urlsafe(TOKEN_BYTES)  # Token that the browser will hold
        with self._lock:  # Use the slot and track the release under the lock
            if not slot.held:  # A used or released slot cannot hold a second challenge
                raise RuntimeError("pending slot is not reserved")  # Fail closed, the challenge stays with the caller
            slot.held = False  # The slot now counts as the retained release
            self._reserved -= 1  # Reservation given up in exchange for the tracked release
            self._track_locked(ChallengeRelease(challenge=challenge, state=ReleaseState.FAILED, key=_digest(kept)))
        logger.info("Operator challenge release failed and is kept for a retry")  # Event only
        return kept  # The browser holds this token for the retry

    def commit_transfer(self, ticket: CodeAttempt) -> bool:
        """Hand the running attempt's challenge to a verified session. Return False when the sign-in ended first.

        The check and the removal run under one lock, so a discard, an expiry, or an eviction either happens
        before this call, and the session is refused, or after it, and the record is already gone. A False
        result means the caller must close the session that it just stored. The challenge is never released
        here, because the session owns its worker.
        """
        with self._lock:  # Decide ownership and remove the record as one step
            ticket.handed_over = True  # The challenge now belongs to the session or to its close path
            key = ticket.record_key  # Digest of the browser token that owns the record
            if self._records.get(key) is not ticket.record:  # Removed while the code ran
                return False  # The caller closes the session
            del self._records[key]  # The record leaves without a release, the session keeps the worker
            if self._clock() >= ticket.record.expires_at:  # The lifetime ended while the code ran
                logger.info("Pending sign-in expired while a second-factor code ran, so no session was kept")
                return False  # The caller closes the session
            return True  # The verified session owns the challenge

    def forget_ended(self, ticket: CodeAttempt, released: bool) -> None:
        """Remove the record of an attempt whose owner already ended the challenge, and record the owner outcome.

        ``released`` is True only when the owner reports a completed release. A False result keeps the
        release open, so a later discard of the same token runs it again. No release runs here.
        """
        with self._lock:  # Same lock as the reservation
            ticket.handed_over = True  # The owner, not the store, ends the challenge
            if self._records.get(ticket.record_key) is ticket.record:  # Still in the table
                del self._records[ticket.record_key]  # Forget the record without a store release
            release = ticket.record.release  # The handle, when the record held an open challenge
            if release is not None and release.state in _OPEN_STATES:  # Not yet claimed or settled
                self._settle_locked(release, released)  # The owner outcome is the final result

    def purge_expired(self) -> int:
        """Remove every expired record, release its challenge, and return how many records were removed."""
        logger.info("Sweeping expired operator sign-ins and retrying failed challenge releases")  # Maintenance action
        with self._lock:  # Sweep under the lock
            before = len(self._records)  # Count before the sweep
            self._purge_records(self._clock())  # Expired records are queued for release
            retries = self._queue_failed_releases_locked()  # Retry releases even when their browser does not return
            removed = before - len(self._records)  # Records that the sweep removed
        self._flush_removed()  # Release each expired challenge outside the lock
        self._wait_for(retries)  # Wait only for this sweep's queued retries, within the shared time limit
        logger.debug(
            "Expired operator sign-in sweep removed %d records and retried %d failed challenge releases",
            removed,  # Number of expired records removed
            len(retries),  # Number of failed releases queued for retry
        )  # Counts only
        return removed  # Caller may report the sweep

    def is_name_locked(self, name_digest: str) -> bool:
        """Return True while a login name is refused after the second-factor limit."""
        with self._lock:  # Read and expire under the lock
            until = self._locked_until.get(name_digest)  # Refusal end for this name
            if until is None:  # Not refused
                return False  # Allowed to try
            if self._clock() >= until:  # The refusal has ended
                del self._locked_until[name_digest]  # Forget the old refusal
                return False  # Allowed again
            return True  # Still refused

    @contextmanager
    def code_attempt(self, token: str | None) -> Iterator[CodeAttempt | None]:
        """Reserve one second-factor attempt on the record. Yield None when the code limit is reached."""
        ticket = self._reserve_code(token)  # Check and reserve under one lock
        if ticket is None:  # No live record, or the limit is reached by running attempts
            self._flush_removed()  # An expired record found during the check is released now
            yield None  # The caller refuses the code
            return  # Nothing to release
        try:  # Release the reservation however the caller leaves the block
            yield ticket  # The caller runs one worker call and sets ``wrong``
        finally:  # Runs on success, refusal, and error alike
            self._release_code(ticket)  # Count a wrong code and free the slot
            self._flush_removed()  # Release a challenge that a wrong code ended

    def _reserve_code(self, token: str | None) -> CodeAttempt | None:
        """Reserve one code slot on a live record that has room under the wrong-code limit."""
        if not token:  # No cookie means no record
            return None  # Nothing to reserve
        key = _digest(token)  # Record key for this token
        with self._lock:  # Admission and reservation are one step
            record = self.find_locked(key)  # Live record, expired records removed
            if record is None:  # No live record for this browser
                return None  # Code is not accepted without a pending challenge
            if (
                record.in_flight or record.wrong_code_count >= WRONG_CODE_LIMIT
            ):  # One code step at a time, then the limit
                return None  # Refused until the running attempt finishes, and no Mist call is made
            record.in_flight += 1  # Count the running code attempt
            record.attempt_thread = threading.get_ident()  # The thread that must end a release it defers
            return CodeAttempt(record_key=key, record=record, challenge=record.challenge)  # The caller's reservation

    def find_locked(self, key: str) -> PendingSignIn | None:
        """Return a live record by digest. The caller holds the lock."""
        record = self._records.get(key)  # Record for this digest
        if record is None:  # Unknown key
            return None  # Nothing
        if self._clock() >= record.expires_at:  # Expired record
            self._drop_locked(key)  # Remove it and queue its challenge for release
            return None  # Expired records never match
        return record  # Live record

    def _release_code(self, ticket: CodeAttempt) -> None:
        """Free the code slot. A retired record releases its challenge now. A wrong code may end the sign-in."""
        with self._lock:  # Release under the same lock as the reservation
            record = ticket.record  # The record this attempt reserved, even when it has left the table
            record.in_flight = max(0, record.in_flight - 1)  # The attempt is no longer running
            ticket.retired = record.retired  # Tells the caller that a removal happened during the attempt
            if ticket.handed_over:  # The session or the service owns the challenge, so nothing is queued here
                return  # Done
            if record.retired:  # Removed while running, and its release was deferred to this point
                self._enqueue_locked(record.release)  # Queued now, and it runs after the lock is free
                return  # Done
            if not ticket.wrong:  # Only a refused code changes the count
                return  # Done
            record.wrong_code_count += 1  # Count this wrong code
            if record.wrong_code_count >= WRONG_CODE_LIMIT:  # The last allowed wrong code
                self._end_after_wrong_codes(ticket)  # Remove the record and refuse the name
                logger.info("Second-factor code limit reached, so the pending sign-in ended")  # Event only

    def _end_after_wrong_codes(self, ticket: CodeAttempt) -> None:
        """Remove the record, refuse its login name for the lock window, and flag the caller."""
        self._lock_name_locked(ticket.record.name_digest)  # Refuse the name for DM-L3w
        self._drop_locked(ticket.record_key)  # The attempt has ended, so the challenge is queued for release
        ticket.limit_reached = True  # The reply must report the limit

    def retire_attempt(self, ticket: CodeAttempt) -> None:
        """Remove the record of a running attempt without waiting. The attempt releases its challenge when it ends."""
        with self._lock:  # Remove under the lock
            if self._records.get(ticket.record_key) is ticket.record:  # Still in the table
                self._drop_locked(ticket.record_key)  # Deferred, because this attempt still runs

    def _retry_key(self, key: str) -> CleanupStatus:
        """Run the open releases of one token digest again, wait for them, and return whether that token has none.

        A release that the calling thread itself must finish is not awaited, because that wait would never end.
        """
        with self._lock:  # Choose this token's releases under the lock
            awaited: list[ChallengeRelease] = []  # Releases that this call waits for
            for release in self._cleanups.get(key, []):  # Only this browser's releases
                if release.state is ReleaseState.FAILED:  # A failed release runs again, and others are left as they are
                    self._enqueue_locked(release)  # Queued once, so the release never runs twice at the same time
                if release.state is ReleaseState.DEFERRED and release.owner_thread == threading.get_ident():
                    continue  # This thread runs the attempt that ends the release, so it cannot wait for it
                awaited.append(release)  # Another thread or the queue finishes this one
        self._flush_removed()  # Run the queued releases outside the lock
        self._wait_for(awaited)  # Bounded wait, and the lock is free
        with self._lock:  # Read this token's state after the wait
            return CleanupStatus.INCOMPLETE if self._cleanups.get(key) else CleanupStatus.COMPLETE

    def _queue_failed_releases_locked(self) -> list[ChallengeRelease]:
        """Queue every failed challenge release for the expiry sweep. The caller holds the lock."""
        retries = [release for releases in self._cleanups.values() for release in releases]  # All retained releases
        retries = [release for release in retries if release.state is ReleaseState.FAILED]  # Only settled failures
        for release in retries:  # Each previously failed release
            self._enqueue_locked(release)  # Queue one bounded retry outside the lock
        return retries  # The caller waits for these retries after it flushes

    def _wait_for(self, releases: list[ChallengeRelease]) -> None:
        """Wait, under one shared limit, until each release reaches a final state. The caller holds no lock."""
        deadline = time.monotonic() + self._release_wait_seconds  # One limit for the whole wait
        for release in releases:  # Each release in turn
            release.settled.wait(max(0.0, deadline - time.monotonic()))  # Returns at once when already settled

    def _enqueue_locked(self, release: ChallengeRelease | None) -> None:
        """Queue a release that may run now. A claimed or settled release is never queued again.

        The caller holds the lock.
        """
        if release is None or release.state not in _QUEUABLE_STATES:  # Nothing to run, or it already runs
            return  # Done
        release.state = ReleaseState.QUEUED  # Ready for the next flush
        release.settled.clear()  # A retry waits for its own outcome
        self._ready.append(release)  # The first thread that flushes claims it

    def _leave_locked(self, release: ChallengeRelease, owner_thread: int | None) -> None:
        """Track a release that left its record. A running attempt defers it, and any other release is queued."""
        self._track_locked(release)  # Kept under its token until a release succeeds
        if owner_thread is None:  # No code attempt runs on this challenge
            self._enqueue_locked(release)  # Released after the lock is free
            return  # Done
        release.owner_thread = owner_thread  # The attempt's thread ends this deferred release
        release.state = ReleaseState.DEFERRED  # Waits until the attempt ends

    def _track_locked(self, release: ChallengeRelease) -> None:
        """Keep a release under its token digest until it succeeds. The caller holds the lock."""
        entries = self._cleanups.setdefault(release.key, [])  # This token's open releases
        if release in entries:  # Already tracked
            return  # Done
        entries.append(release)  # Kept until a release succeeds
        self._cleanup_total += 1  # Counted against the table size

    def _untrack_locked(self, release: ChallengeRelease) -> None:
        """Forget a release that succeeded, and its token entry when it was the last one. The caller holds the lock."""
        entries = self._cleanups.get(release.key)  # This token's open releases
        if entries is None or release not in entries:  # Not tracked
            return  # Done
        entries.remove(release)  # Identity match, because releases compare by identity
        self._cleanup_total -= 1  # One slot is free again
        if not entries:  # No open release is left for this token
            del self._cleanups[release.key]  # Forget the empty entry

    def _settle_locked(self, release: ChallengeRelease, released: bool) -> None:
        """Record the final outcome of one release and wake every waiter. The caller holds the lock."""
        if released:  # The challenge is no longer open
            release.state = ReleaseState.RELEASED  # Final success
            self._untrack_locked(release)  # Nothing is open for this release
        else:  # The challenge may still be open
            release.state = ReleaseState.FAILED  # Kept for a retry
            self._track_locked(release)  # Still counted as open under its token
        release.settled.set()  # Wake any thread that waits for this release

    def _drop_locked(self, key: str) -> ChallengeRelease | None:
        """Remove one record and start its release. A running attempt defers it. The caller holds the lock."""
        record = self._records.pop(key, None)  # Missing keys are ignored
        if record is None:  # Nothing to remove
            return None  # Done
        record.retired = record.retired or record.in_flight > 0  # A running attempt keeps the challenge open
        release = record.release  # Handle of the open challenge, or None when there is none
        if release is None:  # No open challenge to release
            return None  # Done
        if record.in_flight:  # The running attempt owns the challenge until it ends
            self._leave_locked(release, owner_thread=record.attempt_thread)  # Deferred until the attempt ends
        else:  # No attempt runs, so the release can start now
            self._leave_locked(release, owner_thread=None)  # Queued at once
        return release  # The caller may wait on it

    def _flush_removed(self) -> None:
        """Claim every queued release and run it. Call it after the lock is free, so a release may take other locks."""
        with self._lock:  # Take the queue under the lock
            batch, self._ready = self._ready, []  # Swap the queue out
            for release in batch:  # Each queued release
                release.state = ReleaseState.RUNNING  # Claimed here, so no other thread runs it again
        for release in batch:  # Each claimed release
            self._run_release(release)  # Run outside the lock

    def _run_release(self, release: ChallengeRelease) -> None:
        """Run the owner release for one claimed challenge and record its outcome."""
        released = self._call_owner_release(release.challenge)  # Owner stops the worker and removes its files
        with self._lock:  # Record the outcome under the lock
            self._settle_locked(release, released)  # Final success, or kept open for a retry

    def _call_owner_release(self, challenge: object) -> bool:
        """Call the owner release for one challenge. Return False on a failure, which is logged by type only."""
        if self._release_challenge is None:  # No owner installed, so the challenge cannot be released
            logger.error("Operator challenge has no owner release, so it stays open")  # No identifiers
            return False  # Kept open
        try:  # A failing release must not break the store
            self._release_challenge(challenge)  # Owner stops the worker and removes its files
        except Exception as error:  # pylint: disable=broad-exception-caught  # Recorded by type only
            logger.error("Operator challenge release failed with %s", type(error).__name__)  # Type only
            return False  # Kept open for a retry
        return True  # The owner completed the release

    def _lock_name_locked(self, name_digest: str) -> None:
        """Set the refusal end for a name. The caller holds the lock."""
        now = self._clock()  # One instant for the refusal
        active = {key: until for key, until in self._locked_until.items() if until > now}  # Keep refusals still running
        self._locked_until = active  # Ended refusals are dropped on every write
        if len(self._locked_until) >= self._max_locked_names:  # Table full
            oldest = min(self._locked_until, key=lambda key: self._locked_until[key])  # Refusal that ends first
            del self._locked_until[oldest]  # Free its slot
        self._locked_until[name_digest] = now + SECOND_FACTOR_LOCK  # Refuse until the window ends

    def _purge_records(self, now: datetime) -> None:
        """Remove every expired pending record and queue its challenge. The caller holds the lock."""
        expired = [key for key, record in self._records.items() if now >= record.expires_at]  # Ended records
        for key in expired:  # Each expired record
            self._drop_locked(key)  # Forget it and queue its challenge

    def _remove_oldest_record(self) -> None:
        """Remove an idle record that expires first, or a running one when all are running. Queue its challenge."""
        oldest = min(  # Idle records sort before running ones, then the earliest expiry
            self._records,
            key=lambda key: (self._records[key].in_flight, self._records[key].expires_at),
        )
        self._drop_locked(oldest)  # Idle records release now, and a running one releases when its attempt ends
        logger.info("Pending sign-in table was full, so the oldest record was removed")  # Count only


def _check_range(name: str, value: int, low: int, high: int) -> None:
    """Raise ValueError when an integer limit is outside its inclusive bounds."""
    if not isinstance(value, int) or not low <= value <= high:  # Bounds from the data model
        raise ValueError(f"{name} must be between {low} and {high}")  # Name only, no value echoed


def _digest(text: str) -> str:
    """Return the SHA-256 hexadecimal digest of text, used as a table key."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()  # One-way key, 64 characters


def name_digest(email: str) -> str:
    """Return the table key for a login name, which is case-insensitive and trimmed."""
    return _digest(email.strip().lower())  # Same key for any letter case of the same name


def address_digest(address: str) -> str:
    """Return the table key for a client address."""
    return _digest(address)  # The address is hashed, never kept raw


def socket_peer_address(environ: Mapping[str, Any]) -> str:
    """Return the address of the TCP peer, before a proxy header rewrote it."""
    original = environ.get("werkzeug.proxy_fix.orig")  # Values that ProxyFix replaced, when it ran
    if isinstance(original, Mapping) and "REMOTE_ADDR" in original:  # ProxyFix kept the original peer
        return str(original["REMOTE_ADDR"] or "")  # The real socket peer
    return str(environ.get("REMOTE_ADDR") or "")  # No proxy rewrite, so REMOTE_ADDR is the peer


def is_loopback_address(address: str) -> bool:
    """Return True only for a loopback IPv4 or IPv6 address, including an IPv4-mapped IPv6 form."""
    try:  # A malformed address is not loopback
        parsed = ipaddress.ip_address(address)  # Parse the text
    except ValueError:  # Not an IP address
        return False  # Fail closed
    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:  # ::ffff:127.0.0.1 form
        parsed = parsed.ipv4_mapped  # Check the embedded IPv4 address
    return parsed.is_loopback  # 127.0.0.0/8 or ::1


def pending_cookie_attributes(
    max_age_seconds: int,
    secure: bool,
    cookie_name: str = PENDING_COOKIE_NAME,
) -> dict[str, Any]:
    """Return the cookie flags for the pending token. The cookie is HttpOnly and SameSite=Strict."""
    return {
        "key": cookie_name,  # Cookie name the portal reads back
        "httponly": True,  # Scripts in the page cannot read the pending token
        "samesite": "Strict",  # The browser withholds the cookie on cross-site requests
        "secure": secure,  # Set only when the request is HTTPS
        "max_age": max_age_seconds,  # The browser drops the cookie with the record
        "path": "/",  # Same path for set and delete
    }
