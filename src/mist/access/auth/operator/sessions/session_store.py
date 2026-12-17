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
OPERATOR_SESSIONS_MAX = 10  # Live sessions plus pending logins never exceed this count


class OperatorCapacityError(RuntimeError):
    """Raised when a session is stored with no free slot, so the caller must refuse the login."""


class OperatorCleanupError(RuntimeError):
    """Raised when a removed session could not be fully released. The message names only the failed steps."""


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
        self._lock = threading.Lock()  # Guards the dict and the reservations across request threads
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
            if len(self._sessions) + len(self._reservations) >= OPERATOR_SESSIONS_MAX:  # No free slot
                logger.info("Operator session capacity reached, so a login was refused")  # Log only
                return None  # Caller refuses the login
            reservation = object()  # Unique handle, compared by identity only
            self._reservations.add(reservation)  # The slot is now held
        logger.debug("Reserved one operator session slot")  # Count only
        return reservation  # Caller must release it, even on failure

    def release_slot(self, reservation: object) -> None:
        """Return a held slot. Releasing a slot that is already stored or released does nothing."""
        with self._lock:  # Remove under the lock
            self._reservations.discard(reservation)  # Idempotent, so every failure path may call it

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
            if len(self._sessions) + len(self._reservations) >= OPERATOR_SESSIONS_MAX:  # No free slot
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
            expired = session  # Keep it to release its client outside the lock
        logger.info("Releasing an expired operator session.")
        try:  # A failed release is logged, and the expired session still does not resolve
            self._release(digest, expired)  # Owner cleanup ends the worker and its files
        except OperatorCleanupError:  # The cleanup error already names the failed steps
            logger.error("Cleanup of an expired operator session failed")  # Log the fact only
        else:
            logger.debug("Released the expired operator session.")
        return None  # An expired session does not resolve

    def close_session(self, token: str | None) -> None:
        """Remove the session for a token and release it. An unknown token does nothing.

        Raises ``OperatorCleanupError`` when the session is removed but a release step failed.
        """
        if not token:  # Nothing to close without a token
            return  # Stop early
        digest = _digest(token)  # Key of the record to remove
        with self._lock:  # Remove under the lock
            removed = self._sessions.pop(digest, None)  # Delete when present
        if removed is not None:  # Release only a real close
            logger.info("Closing an operator session.")
            self._release(digest, removed)  # Owner cleanup runs outside the lock
            logger.debug("Closed the operator session.")

    def purge_expired(self) -> int:
        """Delete every expired session, release each one, and return how many were removed."""
        logger.info("Releasing expired operator sessions.")
        now = self._clock()  # One instant for the whole sweep
        with self._lock:  # Sweep under the lock
            expired_pairs = [
                (digest, session) for digest, session in self._sessions.items() if now >= session.expires_at
            ]
            for digest, _session in expired_pairs:  # Remove each expired record
                del self._sessions[digest]  # Delete under the lock
        self._release_each(expired_pairs)  # Every session is attempted before any failure is raised
        logger.debug("Purged %d expired operator sessions", len(expired_pairs))  # Log the count
        return len(expired_pairs)  # Caller may report the sweep

    def close_all(self) -> int:
        """Remove every session and release each one, for application shutdown. Return the count."""
        logger.info("Closing operator sessions for shutdown.")
        with self._lock:  # Take every record under one lock
            pairs = list(self._sessions.items())  # Snapshot the records
            self._sessions.clear()  # Nothing resolves after this point
        self._release_each(pairs)  # Every session is attempted before any failure is raised
        logger.debug("Closed %d operator sessions at shutdown.", len(pairs))
        return len(pairs)  # Caller may report the shutdown

    def _release_each(self, pairs: list[tuple[str, OperatorSession]]) -> None:
        """Release each removed session outside the lock, then raise once when any release failed."""
        failed = 0  # Count of sessions whose cleanup reported a failure
        for digest, session in pairs:  # Attempt every session, even after a failure
            try:  # Collect the failure instead of stopping the sweep
                self._release(digest, session)  # Owner cleanup for this session
            except OperatorCleanupError:  # Named steps were already logged by the owner
                failed += 1  # Count only
        if failed:  # At least one session kept a file or a worker
            raise OperatorCleanupError(f"{failed} operator session(s) failed cleanup")  # Count only, no detail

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


def session_cookie_attributes(max_age_seconds: int, secure: bool) -> dict[str, Any]:
    """Return the cookie flags that protect the operator token."""
    return {
        "key": SESSION_COOKIE_NAME,  # Cookie name the portal reads back
        "httponly": True,  # Scripts in the page cannot read the token
        "samesite": "Strict",  # The browser withholds the cookie on cross-site requests
        "secure": secure,  # Required when the portal runs behind TLS
        "max_age": max_age_seconds,  # Browser drops the cookie at the same time as the store
    }
