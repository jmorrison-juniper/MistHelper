"""Server-side operator sessions bound to one verified identity and one Mist client.

The browser receives only a random opaque token. The store keeps the SHA-256 digest
of that token, so a store dump or a log line never shows a usable cookie value.
"""

from __future__ import annotations

import hashlib
import logging
import os
import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from src.mist.access.auth.operator.identity.identity import OperatorIdentity  # Verified identity bound to each session

logger = logging.getLogger(__name__)  # Module logger, named after this file

SESSION_COOKIE_NAME = "misthelper_operator"  # Cookie that carries only the opaque token
EXPORT_DIRECTORY_NAME = "operator_exports"
DEFAULT_SESSION_TTL = timedelta(hours=8)  # Absolute lifetime; a session ends even when active
OPERATOR_SESSIONS_MAX = 10  # Live sessions, held logins, and removed sessions still settling never exceed this count
RETAINED_RELEASE_WAIT_SECONDS = 10.0  # Longest wait for another caller's release of the same session


class OperatorCapacityError(RuntimeError):
    """Raised when a session is stored with no free slot, so the caller must refuse the login."""


class OperatorCleanupError(RuntimeError):
    """Raised when a removed session could not be fully released. The message names only the failed steps.

    ``retry_token`` is set when the failed session is retained. It only retries the release. It never resolves.
    """

    def __init__(self, message: str, retry_token: str | None = None) -> None:
        """Store the message and the optional retry token that the browser can hold for one more release."""
        super().__init__(message)  # The message names only the failed steps
        self.retry_token = retry_token  # Release-only handle, never a session token


@dataclass(frozen=True)
class OperatorSession:
    """One live operator session with its own Mist client."""

    identity: OperatorIdentity  # Verified Mist identity that owns this session
    api_session: Any  # Mist client used only by this operator
    expires_at: datetime  # UTC instant after which the session no longer resolves
    gate: threading.Lock = field(default_factory=threading.Lock, compare=False, repr=False)  # One command at a time


class OperatorSessionStore:  # pylint: disable=too-many-instance-attributes  # Each attribute holds one store fact
    """Thread-safe map from a digested browser token to one operator session."""

    def __init__(
        self,
        ttl: timedelta = DEFAULT_SESSION_TTL,  # How long a session stays valid
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),  # Injected so tests control time
        token_factory: Callable[[], str] = lambda: secrets.token_urlsafe(32),  # 256 bits of randomness
    ) -> None:
        """Create an empty store with the given lifetime, clock, and token source."""
        self._ttl = ttl  # Lifetime applied to each new session
        self._clock = clock  # Time source for expiry checks
        self._token_factory = token_factory  # Source of fresh browser tokens
        self._release: Callable[[str, OperatorSession], None] = _release_client  # Cleanup for each removed session
        self._sessions: dict[str, OperatorSession] = {}  # Digest of token to session
        self._reservations: set[object] = set()  # Slots held by logins that have not finished yet
        self._retained: dict[str, list[tuple[str, OperatorSession]]] = {}  # Failed releases, by handle digest
        self._retained_by_digest: dict[str, str] = {}  # Session digest to the handle that holds it
        self._held = 0  # Sessions removed from the live table whose release has not succeeded yet
        self._releasing: set[str] = set()  # Session digests that one caller is releasing right now
        self._lock = threading.Lock()  # Guards every table and count across request threads
        self._idle = threading.Condition(self._lock)  # Wakes a waiter when a claimed release settles
        self._owner_pid = os.getpid()  # Each session's worker handles belong to this process alone

    def set_release(self, release: Callable[[str, OperatorSession], None]) -> None:
        """Install the owner cleanup that runs for every removed session, once, before the store is used."""
        self._release = release  # Replaces the default client release

    @property
    def ttl(self) -> timedelta:
        """Return the absolute lifetime of every session, measured from its login."""
        return self._ttl  # The same value that sets each session's expiry instant

    def reserve_slot(self) -> object | None:
        """Hold one of the session slots for a login in progress. Return None when all slots are taken."""
        with self._lock:  # Count and add under one lock, so concurrent logins cannot overfill
            if self._occupied_locked() >= OPERATOR_SESSIONS_MAX:  # No free slot, counting retained sessions
                return None  # Caller refuses the login
            reservation = object()  # Unique handle, compared by identity only
            self._reservations.add(reservation)  # The slot is now held
        logger.debug("Reserved one operator session slot")  # Count only
        return reservation  # Caller must release it, even on failure

    def release_slot(self, reservation: object) -> None:
        """Return a held slot. Releasing a slot that is already stored or released does nothing."""
        with self._lock:  # Remove under the lock
            self._reservations.discard(reservation)  # Idempotent, so every failure path may call it

    def retain_slot(self, reservation: object) -> None:
        """Keep a slot for a worker whose release failed. The reservation becomes one retained slot, still counted.

        A later ``release_slot`` on the same reservation does nothing, so the slot is never counted twice.
        """
        with self._lock:  # Convert under the lock, so the count never drops
            self._reservations.discard(reservation)  # The reservation is no longer a login in progress
            self._held += 1  # The slot now belongs to the retained worker, and stays taken until it is released

    def free_retained_slot(self) -> None:
        """Free one slot that ``retain_slot`` kept, after its worker and folder were released."""
        with self._lock:  # Count under the lock
            if self._held <= 0:  # Nothing is retained, so the count is never driven below zero
                raise RuntimeError("no retained operator slot to free")  # Fail closed on a broken count
            self._held -= 1  # One slot is free again

    def open_session(self, identity: OperatorIdentity, api_session: Any, reservation: object | None = None) -> str:
        """Bind a verified identity and a fresh Mist client, and return the browser token.

        The reservation from ``reserve_slot`` is consumed. Without one, the store takes a slot itself,
        and it raises ``OperatorCapacityError`` when none is free.
        """
        logger.info("Opening an operator session.")
        if os.getpid() != self._owner_pid:  # A session opened in another process has no usable worker here
            raise RuntimeError("Operator sessions must be opened by the process that owns the store")  # Fail closed
        token = self._token_factory()  # New random token for this browser
        digest = _digest(token)  # Only the digest is stored
        with self._lock:  # Keep the check, the slot, and the insert atomic
            self._consume_slot(reservation)  # Raises when no valid slot is held
            self._reject_shared_client(api_session)  # One Mist client must serve one operator
            self._sessions[digest] = OperatorSession(
                identity=identity,  # Identity from the verified Mist payload
                api_session=api_session,  # Client owned by this session alone
                expires_at=self._clock() + self.effective_ttl(identity),  # Absolute expiry instant, profile-capped
            )
        logger.debug("Opened an operator session.")
        return token  # Caller sends this value in the cookie only

    def effective_ttl(self, identity: OperatorIdentity) -> timedelta:
        """Return the lifetime for one session: the configured TTL, capped by the profile lifetime when reported."""
        if identity.session_lifetime_seconds is None:  # Mist reported no profile lifetime, so the configured TTL stands
            return self._ttl  # Unchanged behavior for every session without a profile value
        return min(self._ttl, timedelta(seconds=identity.session_lifetime_seconds))  # Never longer than either

    def _consume_slot(self, reservation: object | None) -> None:
        """Turn a held slot into a stored session. Called under the lock."""
        if reservation is None:  # No reservation given, so take one now or refuse
            if self._occupied_locked() >= OPERATOR_SESSIONS_MAX:  # No free slot
                raise OperatorCapacityError("Operator session capacity is full")  # Fail closed
            return  # The slot is free, and the insert below takes it
        if reservation not in self._reservations:  # Unknown, released, or already consumed
            raise OperatorCapacityError("Operator session slot is not held")  # Fail closed
        self._reservations.discard(reservation)  # The reservation becomes the stored session

    def resolve(self, token: str | None) -> OperatorSession | None:
        """Return the live session for a token, or None when it is absent or expired."""
        if not token:  # A missing cookie resolves to nothing
            return None  # No session without a token
        if os.getpid() != self._owner_pid:  # Another process cannot reach this process's worker handles
            logger.info("Refused an operator session resolved in another process")  # Log the refusal only
            return None  # Fail closed, so the caller sees an unknown session
        digest = _digest(token)  # Look up by digest, never by the raw value
        expired: OperatorSession | None = None  # Set only when this call removes an expired record
        with self._lock:  # Read and possibly delete under one lock
            session = self._sessions.get(digest)  # Find the stored record
            if session is None:  # Unknown token, so no session
                return None  # Nothing to resolve
            if self._clock() < session.expires_at:  # The lifetime has not ended
                return session  # Live session owned by the caller
            del self._sessions[digest]  # Remove the expired record
            self._held += 1  # Still counted against capacity until its release settles
            expired = session  # Keep it to release its client outside the lock
        logger.info("Releasing an expired operator session.")
        self._release_removed(digest, expired)  # Outside the lock, and a failure is kept for a retry
        return None  # An expired session does not resolve

    def close_session(self, token: str | None) -> None:
        """Remove the session for a token and release it. An unknown token does nothing.

        The removed session counts against capacity until its release settles. A failed release is retained
        under a retry handle, which ``OperatorCleanupError`` carries. A retained session never resolves.
        """
        if not token:  # Nothing to close without a token
            return  # Stop early
        digest = _digest(token)  # Key of the record to remove
        removed: OperatorSession | None = None  # Live session taken for release, if any
        retained: OperatorSession | None = None  # Earlier failed session of this browser, if any
        with self._lock:  # Remove and count under the lock, so no slot is freed before its release settles
            removed = self._sessions.pop(digest, None)  # Delete when present
            if removed is not None:  # Still counted until the release succeeds
                self._held += 1  # One slot stays taken during the release
            elif digest in self._retained_by_digest:  # A failed session of this browser is retried
                if not self._idle.wait_for(
                    lambda: digest not in self._releasing, timeout=RETAINED_RELEASE_WAIT_SECONDS
                ):
                    raise OperatorCleanupError("operator session cleanup is still running")  # Bounded, no handle
                retained = self._claim_retained_locked(digest)  # Claimed for this caller alone
        if removed is not None:  # Release a real close outside the lock
            logger.info("Closing an operator session.")
            failure = self._release_removed(digest, removed)  # Failed releases are kept under a new handle
            if failure is not None:  # The browser receives the handle, never the session token
                raise OperatorCleanupError(failure[0], retry_token=failure[1])
            logger.debug("Closed the operator session.")
        elif retained is not None:  # Retry this one retained session, outside the lock
            failure = self._release_retained_one(digest, retained)  # Same accounting as a live release
            if failure is not None:  # Still open, so the browser receives a new handle
                raise OperatorCleanupError(failure[0], retry_token=failure[1])

    def retry_close(self, token: str | None) -> bool:
        """Release again the sessions retained under one handle. Return True when none is left open under it.

        A session that another caller is releasing right now counts as open, so the result is never a false success.
        """
        if not token:  # No handle means nothing is retained for this browser
            return True  # Nothing to release
        key = _digest(token)  # Retained entries are keyed by the digest of the handle
        with self._lock:  # Claim the sessions that are not already being released
            entries = list(self._retained.get(key, []))  # Sessions under this handle
            if not entries:  # Unknown, already released, or never retained
                return True  # Nothing is left under this handle
            claimed = [pair for pair in entries if pair[0] not in self._releasing]  # Free to release now
            busy = len(claimed) != len(entries)  # Some session is being released by another caller
            self._releasing.update(digest for digest, _session in claimed)  # Each session has one releaser
        failed = self._release_claimed(claimed)  # Owner releases, outside the lock
        self._settle_claimed(claimed, failed)  # Released sessions leave, failed ones stay under the same handle
        return not busy and not failed  # False means the handle still has an open release

    def consolidate_retained(self, tokens: list[str | None]) -> str | None:
        """Move every retained session of the given handles under one new handle, and return it.

        Return None when no listed handle holds a retained session. The browser keeps the returned handle.
        """
        keys = list(dict.fromkeys(_digest(token) for token in tokens if token))  # Listed handles, in order
        with self._lock:  # Move under the lock
            moved = [pair for key in keys for pair in self._retained.pop(key, [])]  # Retained sessions found
            if not moved:  # Nothing is retained for these handles
                return None  # The browser needs no handle
            token = secrets.token_urlsafe(32)  # New handle for the browser, never a session token
            new_key = _digest(token)  # Digest that the moved sessions now belong to
            self._retained[new_key] = moved  # One entry holds every moved session
            for digest, _session in moved:  # Each session's index follows it
                self._retained_by_digest[digest] = new_key  # Index points at the new handle
        return token  # The caller sets it as the cleanup cookie

    def _release_claimed(self, claimed: list[tuple[str, OperatorSession]]) -> list[tuple[str, OperatorSession]]:
        """Release each claimed session outside the lock. Return the sessions whose release failed."""
        failed: list[tuple[str, OperatorSession]] = []  # Sessions that still hold a worker or a folder
        for digest, session in claimed:  # Each session is released once by this caller
            if self._try_release(digest, session) is not None:  # The owner reported a failure
                failed.append((digest, session))  # Kept retained for the next retry
        return failed  # Empty when every release succeeded

    def _settle_claimed(
        self, claimed: list[tuple[str, OperatorSession]], failed: list[tuple[str, OperatorSession]]
    ) -> None:
        """Forget the released sessions and release their claims. Failed sessions stay retained."""
        failed_digests = {digest for digest, _session in failed}  # Sessions that must stay
        with self._lock:  # Settle under the lock
            for digest, _session in claimed:  # Every session this caller claimed
                self._releasing.discard(digest)  # The claim is over
                if digest not in failed_digests:  # Released now
                    self._forget_locked(digest)  # Gone from every table and from the count
            self._idle.notify_all()  # A waiting close may proceed

    def _try_release(self, digest: str, session: OperatorSession) -> str | None:
        """Run the owner release once. Return None on success, or the failure text that names only the steps."""
        try:  # Any failure is reported to the caller, never raised past the store
            self._release(digest, session)  # Owner cleanup ends the worker and its files
        except Exception as error:  # pylint: disable=broad-exception-caught  # Every failure keeps the session
            logger.error("Operator session cleanup failed with %s", type(error).__name__)  # Type only
            return str(error) if isinstance(error, OperatorCleanupError) else "operator session cleanup failed"
        return None  # Released

    def _release_removed(self, digest: str, session: OperatorSession) -> tuple[str, str] | None:
        """Release a session the caller already removed and counted. Return (failure text, handle) on failure."""
        failure = self._try_release(digest, session)  # Owner release, outside the lock
        with self._lock:  # Settle the count under the lock
            if failure is None:  # Released, so its slot is free again
                self._held -= 1  # One slot less taken
                return None  # Nothing is retained
            return failure, self._retain_locked(digest, session)  # Still taken, under a new handle

    def _release_retained_one(self, digest: str, session: OperatorSession) -> tuple[str, str] | None:
        """Release one claimed retained session. Return (failure text, new handle) when it still fails."""
        failure = self._try_release(digest, session)  # Owner release, outside the lock
        with self._lock:  # Settle the claim under the lock
            self._releasing.discard(digest)  # The claim is over
            if failure is None:  # Released, so its slot is free again
                self._forget_locked(digest)  # Gone from every table and from the count
                self._idle.notify_all()  # A waiting close may proceed
                return None  # Nothing is retained
            handle = self._rekey_single_locked(digest)  # Still held, so the browser gets a fresh handle for it
            self._idle.notify_all()  # A waiting close may proceed
            return failure, handle  # The caller raises with the handle

    def _claim_retained_locked(self, digest: str) -> OperatorSession | None:
        """Claim one retained session for this caller. Return it, or None when it is no longer retained."""
        key = self._retained_by_digest.get(digest)  # Handle that holds this session now
        if key is None:  # Released or moved by someone else
            return None  # Nothing to claim
        for entry_digest, session in self._retained.get(key, []):  # Sessions under that handle
            if entry_digest == digest:  # The one for this browser
                self._releasing.add(digest)  # One releaser at a time
                return session  # Claimed
        return None  # Not found under its handle

    def _retain_locked(self, digest: str, session: OperatorSession) -> str:
        """Keep one session under a new random handle, and return the handle. The count does not change here."""
        token = secrets.token_urlsafe(32)  # Random handle for the browser, never the session token
        key = _digest(token)  # Only the digest is stored
        self._retained[key] = [(digest, session)]  # One session under this handle
        self._retained_by_digest[digest] = key  # Index so a later close by the session token retries it
        return token  # The caller hands the handle to the browser

    def _rekey_single_locked(self, digest: str) -> str:
        """Move one retained session under a new handle, and return the handle. The count does not change."""
        old_key = self._retained_by_digest.pop(digest, None)  # Handle that held it until now
        if old_key is None:  # Not retained, so there is nothing to move
            raise RuntimeError("retained session is missing its handle")  # A broken index fails closed
        pairs = self._retained.get(old_key, [])  # Sessions under the old handle
        session = next(retained for entry_digest, retained in pairs if entry_digest == digest)  # The moved one
        remaining = [pair for pair in pairs if pair[0] != digest]  # Everything else stays where it is
        if remaining:  # Other sessions still use the old handle
            self._retained[old_key] = remaining  # Keep the others
        else:  # The old handle has nothing left
            self._retained.pop(old_key, None)  # Remove it
        return self._retain_locked(digest, session)  # Fresh handle for this session alone

    def _forget_locked(self, digest: str) -> None:
        """Remove one released session from its handle and from the count. The caller holds the lock."""
        key = self._retained_by_digest.pop(digest, None)  # Handle that held it, if any
        if key is None:  # Not retained, so nothing to forget
            return  # A live session is counted by its own release path
        remaining = [pair for pair in self._retained.get(key, []) if pair[0] != digest]  # Others under the handle
        if remaining:  # Other sessions still use this handle
            self._retained[key] = remaining  # Keep the others
        else:  # The handle is empty now
            self._retained.pop(key, None)  # Remove it
        self._held -= 1  # One slot is free again

    def purge_expired(self) -> int:
        """Delete every expired session, release each one, and return how many were removed."""
        logger.info("Releasing expired operator sessions.")
        retried = self._retry_retained()  # A sweep also retries releases that no browser can retry
        now = self._clock()  # One instant for the whole sweep
        with self._lock:  # Sweep under the lock
            expired_pairs = [
                (digest, session) for digest, session in self._sessions.items() if now >= session.expires_at
            ]
            for digest, _session in expired_pairs:  # Remove each expired record
                del self._sessions[digest]  # Delete under the lock
                self._held += 1  # Still counted against capacity until its release settles
        self._release_each(expired_pairs)  # Every session is attempted before any failure is raised
        logger.debug("Retried %d retained operator sessions", retried)  # Count only
        logger.debug("Purged %d expired operator sessions", len(expired_pairs))  # Log the count
        return len(expired_pairs)  # Caller may report the sweep

    def _retry_retained(self) -> int:
        """Retry every retained session not already claimed, and return the number released."""
        with self._lock:  # Claim each retained session once, even when handles group several sessions
            retained = [pair for entries in self._retained.values() for pair in entries]  # Snapshot retained entries
            claimed = [pair for pair in retained if pair[0] not in self._releasing]  # Skip active releases
            self._releasing.update(digest for digest, _session in claimed)  # One releaser owns each claim
        if not claimed:  # A browser or another sweep already owns every retained release
            return 0  # No release ran
        logger.info("Retrying %d retained operator session releases", len(claimed))  # Before owner cleanup
        failed = self._release_claimed(claimed)  # Stop each worker and remove each private folder
        self._settle_claimed(claimed, failed)  # Free successful slots and retain failures
        released = len(claimed) - len(failed)  # Only completed cleanup frees a slot
        logger.debug("Retried %d retained operator sessions", released)  # Count only
        return released  # The sweep reports completed releases

    def close_all(self) -> int:
        """Remove every session and release each one, for application shutdown. Return the count."""
        logger.info("Closing operator sessions for shutdown.")
        with self._lock:  # Take every record under one lock
            pairs = list(self._sessions.items())  # Snapshot the records
            self._sessions.clear()  # Nothing resolves after this point
            self._held += len(pairs)  # Still counted until each release settles
        self._release_each(pairs)  # Every session is attempted before any failure is raised
        logger.debug("Closed %d operator sessions at shutdown.", len(pairs))
        return len(pairs)  # Caller may report the shutdown

    def _release_each(self, pairs: list[tuple[str, OperatorSession]]) -> None:
        """Release each removed session outside the lock, keep each failure, then raise once when any failed."""
        failed = 0  # Count of sessions whose cleanup reported a failure
        for digest, session in pairs:  # Attempt every session, even after a failure
            if self._release_removed(digest, session) is not None:  # Kept under a handle, still counted
                failed += 1  # Count only
        if failed:  # At least one session kept a file or a worker
            raise OperatorCleanupError(f"{failed} operator session(s) failed cleanup")  # Count only, no detail

    def _occupied_locked(self) -> int:
        """Return the slots taken by live sessions, held logins, and removed sessions still settling. Under the lock."""
        return len(self._sessions) + len(self._reservations) + self._held  # One bound for all three

    def _reject_shared_client(self, api_session: Any) -> None:
        """Raise when a live session already owns this Mist client object."""
        for session in self._sessions.values():  # Compare with every live session
            if session.api_session is api_session:  # Same object means shared state
                raise ValueError("Mist client is already bound to another operator session")  # Fail closed


def _release_client(_session_digest: str, session: OperatorSession) -> None:
    """End a client that owns an external resource, such as a worker process. Other clients have no close."""
    logger.info("Releasing an operator client.")
    close = getattr(session.api_session, "close", None)  # Only clients that offer close are ended
    if not callable(close):  # No resource to release for this client
        return  # Nothing to end
    try:  # A failing close must not look like a successful release
        close()  # End the client, which terminates a worker process
        logger.debug("Released the operator client.")
    except Exception as error:  # pylint: disable=broad-exception-caught  # Re-raised as a named cleanup failure
        logger.error("Operator client close failed with %s", type(error).__name__)  # Type only
        raise OperatorCleanupError("operator client close failed") from error  # Fail closed


def _digest(token: str) -> str:
    """Return the SHA-256 hex digest of a browser token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()  # Stable one-way key for the store


def session_cookie_attributes(
    max_age_seconds: int,
    secure: bool,
    cookie_name: str = SESSION_COOKIE_NAME,
) -> dict[str, Any]:
    """Return the cookie flags that protect the operator token."""
    return {
        "key": cookie_name,  # Cookie name the portal reads back
        "httponly": True,  # Scripts in the page cannot read the token
        "samesite": "Strict",  # The browser withholds the cookie on cross-site requests
        "secure": secure,  # Required when the portal runs behind TLS
        "max_age": max_age_seconds,  # Browser drops the cookie at the same time as the store
    }
