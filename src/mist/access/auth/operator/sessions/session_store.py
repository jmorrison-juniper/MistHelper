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
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from src.mist.access.auth.operator.identity.identity import OperatorIdentity  # Verified identity bound to each session

logger = logging.getLogger(__name__)  # Module logger, named after this file

SESSION_COOKIE_NAME = "misthelper_operator"  # Cookie that carries only the opaque token
DEFAULT_SESSION_TTL = timedelta(hours=8)  # Absolute lifetime; a session ends even when active


@dataclass(frozen=True)
class OperatorSession:
    """One live operator session with its own Mist client."""

    identity: OperatorIdentity  # Verified Mist identity that owns this session
    api_session: Any  # Mist client used only by this operator
    expires_at: datetime  # UTC instant after which the session no longer resolves


class OperatorSessionStore:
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
        self._lock = threading.Lock()  # Guards the dict across request threads
        self._owner_pid = os.getpid()  # Each session's worker handles belong to this process alone

    def set_release(self, release: Callable[[str, OperatorSession], None]) -> None:
        """Install the owner cleanup that runs for every removed session, once, before the store is used."""
        self._release = release  # Replaces the default client release

    @property
    def ttl(self) -> timedelta:
        """Return the absolute lifetime of every session, measured from its login."""
        return self._ttl  # The same value that sets each session's expiry instant

    def open_session(self, identity: OperatorIdentity, api_session: Any) -> str:
        """Bind a verified identity and a fresh Mist client, and return the browser token."""
        logger.info("Opening an operator session for %s", identity.mist_user_id)  # Log before the state change
        if os.getpid() != self._owner_pid:  # A session opened in another process has no usable worker here
            raise RuntimeError("Operator sessions must be opened by the process that owns the store")  # Fail closed
        token = self._token_factory()  # New random token for this browser
        digest = _digest(token)  # Only the digest is stored
        with self._lock:  # Keep the check and the insert atomic
            self._reject_shared_client(api_session)  # One Mist client must serve one operator
            self._sessions[digest] = OperatorSession(
                identity=identity,  # Identity from the verified Mist payload
                api_session=api_session,  # Client owned by this session alone
                expires_at=self._clock() + self._ttl,  # Absolute expiry instant
            )
        logger.debug("Operator session opened for %s", identity.mist_user_id)  # Log the outcome without the token
        return token  # Caller sends this value in the cookie only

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
        logger.info("Operator session for %s expired", expired.identity.mist_user_id)  # Log the expiry
        self._release(digest, expired)  # Owner cleanup ends the worker and its files
        return None  # An expired session does not resolve

    def close_session(self, token: str | None) -> None:
        """Remove the session for a token and release it. An unknown token does nothing."""
        if not token:  # Nothing to close without a token
            return  # Stop early
        digest = _digest(token)  # Key of the record to remove
        with self._lock:  # Remove under the lock
            removed = self._sessions.pop(digest, None)  # Delete when present
        if removed is not None:  # Release only a real close
            logger.info("Closed the operator session for %s", removed.identity.mist_user_id)  # Log the close
            self._release(digest, removed)  # Owner cleanup runs outside the lock

    def purge_expired(self) -> int:
        """Delete every expired session, release each one, and return how many were removed."""
        now = self._clock()  # One instant for the whole sweep
        with self._lock:  # Sweep under the lock
            expired_pairs = [
                (digest, session) for digest, session in self._sessions.items() if now >= session.expires_at
            ]
            for digest, _session in expired_pairs:  # Remove each expired record
                del self._sessions[digest]  # Delete under the lock
        for digest, session in expired_pairs:  # Release the sessions outside the lock
            self._release(digest, session)  # Owner cleanup for each session
        logger.debug("Purged %d expired operator sessions", len(expired_pairs))  # Log the count
        return len(expired_pairs)  # Caller may report the sweep

    def close_all(self) -> int:
        """Remove every session and release each one, for application shutdown. Return the count."""
        with self._lock:  # Take every record under one lock
            pairs = list(self._sessions.items())  # Snapshot the records
            self._sessions.clear()  # Nothing resolves after this point
        for digest, session in pairs:  # Release outside the lock
            self._release(digest, session)  # Owner cleanup for each session
        logger.info("Closed %d operator sessions at shutdown", len(pairs))  # Log the count only
        return len(pairs)  # Caller may report the shutdown

    def _reject_shared_client(self, api_session: Any) -> None:
        """Raise when a live session already owns this Mist client object."""
        for session in self._sessions.values():  # Compare with every live session
            if session.api_session is api_session:  # Same object means shared state
                raise ValueError("Mist client is already bound to another operator session")  # Fail closed


def _release_client(digest: str, session: OperatorSession) -> None:
    """End a client that owns an external resource, such as a worker process. Other clients have no close."""
    logger.debug("Releasing the client of session %s", digest[:8])  # Digest prefix only, never the token
    close = getattr(session.api_session, "close", None)  # Only clients that offer close are ended
    if callable(close):  # A callable close releases the resource
        close()  # End the client, which terminates a worker process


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
