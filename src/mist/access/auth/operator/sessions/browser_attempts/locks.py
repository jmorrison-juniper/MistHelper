"""Per-browser locks for the sign-in attempt table. One lock per browser that has a request inside a section."""

from __future__ import annotations

import threading  # Lock objects and the mutex that guards the lock table
from dataclasses import dataclass, field  # One reference-counted lock entry, and the lock table itself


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
