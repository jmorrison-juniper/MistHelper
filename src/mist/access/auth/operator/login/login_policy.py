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
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager  # Reserves and releases attempt slots around one worker call
from dataclasses import dataclass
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


@dataclass
class PendingSignIn:
    """One half-finished sign-in that waits for a second-factor code. It holds no password and no code."""

    name_digest: str  # SHA-256 of the lowercased login name (DM-F2.login_name_digest)
    cloud: str  # Exact catalog host that the challenge was opened against
    wrong_code_count: int  # Wrong codes so far, from 0 to WRONG_CODE_LIMIT
    in_flight: int  # Code attempts running now, which count toward the limit
    expires_at: datetime  # Time after which the record is removed (DM-L4)


@dataclass
class CodeAttempt:
    """One reserved second-factor attempt. The caller sets ``wrong`` when Mist refused the code."""

    record_key: str  # Digest of the pending token that owns the record
    wrong: bool = False  # True when the code did not pass, so the wrong-code count rises
    limit_reached: bool = False  # Set on release when this wrong code ended the pending sign-in


class PendingSignInStore:
    """Holds the pending second-factor records and the login-name refusals, all bounded and expiring."""

    def __init__(
        self,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        max_records: int = PENDING_MAX_RECORDS,
        max_locked_names: int = DEFAULT_MAX_KEYS,
    ) -> None:
        """Store the clock and the table sizes. Each table removes its oldest entry when full."""
        _check_range("max_records", max_records, 10, 1000)  # DM-L5 bounds
        _check_range("max_locked_names", max_locked_names, 100, 100000)  # DM-L6 bounds
        self._clock = clock  # Time source for expiry, injected for tests
        self._max_records = max_records  # Pending records held at once (DM-L5)
        self._max_locked_names = max_locked_names  # Refused login names held at once (DM-L6)
        self._records: dict[str, PendingSignIn] = {}  # One record per pending token digest
        self._locked_until: dict[str, datetime] = {}  # Refusal end per login-name digest
        self._lock = threading.Lock()  # Guards both tables across request threads

    def tracked_count(self) -> int:
        """Return how many pending records the store holds now."""
        with self._lock:  # Read under the lock
            return len(self._records)  # Records held, expired ones included until the next purge

    def issue(self, name_digest: str, cloud: str) -> str:
        """Create one pending record and return its browser token. The token is never stored raw."""
        with self._lock:  # Insert and bound the table as one step
            now = self._clock()  # One instant for this record
            self._purge_records(now)  # Remove expired records first
            if len(self._records) >= self._max_records:  # Table full
                self._remove_oldest_record()  # Oldest record leaves first
            token = secrets.token_urlsafe(TOKEN_BYTES)  # Random browser token (DM-C3)
            self._records[_digest(token)] = PendingSignIn(  # Store only the digest of the token
                name_digest=name_digest,  # Login name digest for the match and the lock
                cloud=cloud,  # Catalog host for the match
                wrong_code_count=0,  # No wrong codes yet
                in_flight=0,  # No code attempt running yet
                expires_at=now + PENDING_LIFETIME,  # Fixed lifetime from creation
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
                del self._records[_digest(token)]  # Remove the expired record
                logger.info("Pending operator sign-in expired and was removed")  # Event only
                return None  # Expired records never match
            return record  # Live record, returned by reference for the caller's read only

    def discard(self, token: str | None) -> None:
        """Remove the record for a browser token. Unknown tokens are ignored."""
        if not token:  # No cookie means nothing to remove
            return  # Done
        with self._lock:  # Remove under the lock
            self._records.pop(_digest(token), None)  # Missing tokens are ignored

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
            yield None  # The caller refuses the code
            return  # Nothing to release
        try:  # Release the reservation however the caller leaves the block
            yield ticket  # The caller runs one worker call and sets ``wrong``
        finally:  # Runs on success, refusal, and error alike
            self._release_code(ticket)  # Count a wrong code and free the slot

    def _reserve_code(self, token: str | None) -> CodeAttempt | None:
        """Reserve one code slot on a live record that has room under the wrong-code limit."""
        if not token:  # No cookie means no record
            return None  # Nothing to reserve
        key = _digest(token)  # Record key for this token
        with self._lock:  # Admission and reservation are one step
            record = self.find_locked(key)  # Live record, expired records removed
            if record is None:  # No live record for this browser
                return None  # Code is not accepted without a pending challenge
            if record.wrong_code_count + record.in_flight >= WRONG_CODE_LIMIT:  # Limit reached by running attempts
                return None  # Refused until another attempt finishes
            record.in_flight += 1  # Count the running code attempt
            return CodeAttempt(record_key=key)  # The caller's reservation

    def find_locked(self, key: str) -> PendingSignIn | None:
        """Return a live record by digest. The caller holds the lock."""
        record = self._records.get(key)  # Record for this digest
        if record is None:  # Unknown key
            return None  # Nothing
        if self._clock() >= record.expires_at:  # Expired record
            del self._records[key]  # Remove it
            return None  # Expired records never match
        return record  # Live record

    def _release_code(self, ticket: CodeAttempt) -> None:
        """Free the code slot. A wrong code adds one, and the last allowed wrong code ends the pending sign-in."""
        with self._lock:  # Release under the same lock as the reservation
            record = self._records.get(ticket.record_key)  # Record may have been discarded during the attempt
            if record is None:  # Nothing to update
                return  # Done
            record.in_flight = max(0, record.in_flight - 1)  # The attempt is no longer running
            if not ticket.wrong:  # Only a refused code changes the count
                return  # Done
            record.wrong_code_count += 1  # Count this wrong code
            if record.wrong_code_count >= WRONG_CODE_LIMIT:  # The last allowed wrong code
                self._end_after_wrong_codes(ticket)  # Remove the record and refuse the name
                logger.info("Second-factor code limit reached, so the pending sign-in ended")  # Event only

    def _end_after_wrong_codes(self, ticket: CodeAttempt) -> None:
        """Remove the record, refuse its login name for the lock window, and flag the caller."""
        record = self._records.pop(ticket.record_key)  # The pending sign-in ends
        self._lock_name_locked(record.name_digest)  # Refuse the name for DM-L3w
        ticket.limit_reached = True  # The reply must report the limit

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
        """Remove every expired pending record. The caller holds the lock."""
        expired = [key for key, record in self._records.items() if now >= record.expires_at]  # Ended records
        for key in expired:  # Each expired record
            del self._records[key]  # Forget it

    def _remove_oldest_record(self) -> None:
        """Remove the record that expires first. The caller holds the lock."""
        oldest = min(self._records, key=lambda key: self._records[key].expires_at)  # Earliest expiry
        del self._records[oldest]  # Free its slot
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


def pending_cookie_attributes(max_age_seconds: int, secure: bool) -> dict[str, Any]:
    """Return the cookie flags for the pending token. The cookie is HttpOnly and SameSite=Strict."""
    return {
        "key": PENDING_COOKIE_NAME,  # Cookie name the portal reads back
        "httponly": True,  # Scripts in the page cannot read the pending token
        "samesite": "Strict",  # The browser withholds the cookie on cross-site requests
        "secure": secure,  # Set only when the request is HTTPS
        "max_age": max_age_seconds,  # The browser drops the cookie with the record
        "path": "/",  # Same path for set and delete
    }
