"""Reserved session and pending tokens, kept until a sign-out takes them, their lifetime ends, or admission refuses."""

from __future__ import annotations

import hashlib  # Match a closed session without retaining its raw token in the callback
from collections.abc import Callable  # Clock type, so tests can move time by hand
from dataclasses import dataclass, field  # Policy value, one reserved entry, and the retained table
from datetime import datetime, timedelta  # Expiry arithmetic in UTC

from src.mist.access.auth.operator.login.login_policy import PENDING_LIFETIME
from src.mist.access.auth.operator.sessions.session_store import OPERATOR_SESSIONS_MAX


@dataclass(frozen=True)
class RetentionPolicy:
    """The clock and the bounds that decide how long a reserved token is kept and how many are held."""

    clock: Callable[[], datetime]  # Time source for expiry, injected for tests
    pending_retention: timedelta  # Pending lifetime plus margin, measured from the moment a record is filled
    max_per_browser: int  # Entries held for one browser. A new one is refused at the bound, never evicted
    max_total: int  # Entries held across every browser. A new one is refused at the bound, never evicted

    @classmethod
    def standard(cls, clock: Callable[[], datetime]) -> RetentionPolicy:
        """Return the production bounds: the pending lifetime plus one minute, the session limit, and 1024 total."""
        return cls(
            clock=clock,
            pending_retention=PENDING_LIFETIME + timedelta(minutes=1),  # Covers clock differences with the store
            max_per_browser=OPERATOR_SESSIONS_MAX,  # One browser can retain every session the store accepts
            max_total=1024,  # The table as a whole cannot hold more than this many reserved tokens
        )


@dataclass(eq=False)  # Identity semantics, so each reservation is its own entry
class _Entry:
    """One reserved token for a browser. Its expiry is set when the token is settled, not when it is reserved."""

    browser_key: str  # Digest of the browser that the token belongs to
    is_session: bool  # True for a session token, False for a pending record
    lifetime: timedelta | None  # Server session lifetime for a session, None when only a release ends it
    token: str | None  # None until the token is known, and never taken while None
    expires_at: datetime | None  # Instant the entry ends, set at settle time, or None when only a release ends it
    token_digest: str | None = None  # Digest lets a successful close remove only its session entry it


def _unexpired(entries: list[_Entry], now: datetime) -> list[_Entry]:
    """Return the entries that have not ended at ``now``. An entry with no expiry stays until a release takes it."""
    return [entry for entry in entries if entry.expires_at is None or entry.expires_at > now]  # Ended entries go


def _tokens_of(entries: list[_Entry], want_session: bool) -> list[str]:
    """Return the tokens of the session entries, or of the pending entries, in reservation order."""
    return [entry.token for entry in entries if entry.is_session == want_session and entry.token is not None]


@dataclass(eq=False)  # Identity semantics for the table, which is never compared by value
class RetainedTokens:
    """Keeps reserved tokens and refuses new ones at a bound. It never evicts an entry that is still held.

    An entry's lifetime starts when its token is settled, after the server object exists. That order makes each end
    instant equal to or later than the server's own end instant, so an entry never expires before its server object.
    The caller holds the table lock for every call, so this class does not lock on its own.
    """

    _policy: RetentionPolicy  # Clock and bounds, fixed for the life of the table
    _entries: list[_Entry] = field(default_factory=list)  # Reservation order, so the first entry is the oldest

    def reserve(self, browser_key: str, is_session: bool, lifetime: timedelta | None) -> _Entry | None:
        """Reserve one entry for a browser. Return None, and keep nothing, when either bound is reached."""
        now = self._policy.clock()  # One instant for the purge
        self._entries = _unexpired(self._entries, now)  # Ended entries are removed before the bounds are checked
        held = sum(1 for entry in self._entries if entry.browser_key == browser_key)  # This browser's entries
        if held >= self._policy.max_per_browser or len(self._entries) >= self._policy.max_total:  # A bound is reached
            return None  # Fail closed: a full table refuses, and no held entry is removed to make room
        entry = _Entry(browser_key, is_session, lifetime, token=None, expires_at=None)  # Not yet issued, no expiry
        self._entries.append(entry)  # Newest last
        return entry  # The caller settles the entry once its token is known, or drops it by settling None

    def settle(self, entry: _Entry, token: str | None) -> None:
        """Keep a reserved entry with its token and start its lifetime now, or drop it when no token exists."""
        if token is None:  # The issue failed, so the reservation is removed by identity and its slot returned
            self._entries = [held for held in self._entries if held is not entry]  # Identity, not equal fields
            return  # Nothing else to do
        now = self._policy.clock()  # Settle happens after the server created its session or record
        entry.token = token  # The token is kept from now on
        if entry.is_session:  # Only sessions have a successful-close callback
            entry.token_digest = hashlib.sha256(token.encode("utf-8")).hexdigest()  # Match the store's digest key
        if not entry.is_session:  # A pending record ends at its own lifetime, plus the margin
            entry.expires_at = now + self._policy.pending_retention  # Measured from settle, not from reservation
        elif entry.lifetime is not None:  # A session with a stated lifetime ends with that lifetime
            entry.expires_at = now + entry.lifetime  # Measured from settle, never shorter than the server session
        # A session without a lifetime keeps expires_at None, so only a sign-out takes it

    def discard_session_digest(self, token_digest: str) -> None:
        """Remove only the retained session whose digest the store has released successfully."""
        self._entries = [  # Keep pending entries and sessions that belong to another digest
            entry for entry in self._entries if entry.is_session is False or entry.token_digest != token_digest
        ]  # The released session no longer occupies a browser slot

    def take(self, browser_key: str) -> tuple[list[str], list[str]]:
        """Remove and return the held session and pending tokens of one browser, in reservation order."""
        self._entries = _unexpired(self._entries, self._policy.clock())  # Ended entries go first
        mine = [entry for entry in self._entries if entry.browser_key == browser_key and entry.token is not None]
        self._entries = [entry for entry in self._entries if entry.browser_key != browser_key]  # Taken, so removed
        return _tokens_of(mine, True), _tokens_of(mine, False)  # Each token is returned once: sessions, then pending
