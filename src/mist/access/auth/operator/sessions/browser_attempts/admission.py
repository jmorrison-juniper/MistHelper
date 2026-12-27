"""One attempt's admission steps, taken inside its browser section.

Each step checks the attempt's generation and changes the retained tokens under the ledger lock, as one step.
The browser lock is held by the section that yields this object, so no other request for the same browser runs.
"""

from __future__ import annotations

import threading  # Guards the ledger fields below
from collections.abc import Callable  # Issue callback for a pending record
from dataclasses import dataclass, field  # Attempt and ledger, with no separate constructor
from datetime import timedelta  # Optional session lifetime, in the server's own units

from src.mist.access.auth.operator.login.login_policy import PendingCapacityError
from src.mist.access.auth.operator.sessions.browser_attempts.attempt import SignInAttempt
from src.mist.access.auth.operator.sessions.browser_attempts.retained import RetainedTokens


@dataclass(eq=False)  # Identity semantics, so each ledger is one table, compared by identity only
class Ledger:
    """The table's shared state. Lock order: a browser lock first, then this lock."""

    retained: RetainedTokens  # Reserved session and pending tokens, bounded and never evicted
    max_in_flight: int  # Attempts held at once across every browser
    lock: threading.Lock = field(default_factory=threading.Lock)  # Guards every field of this ledger
    live: dict[str, list[SignInAttempt]] = field(default_factory=dict)  # In-flight attempts per browser digest
    generations: dict[str, int] = field(
        default_factory=dict
    )  # Current generation per browser digest, while attempts run


@dataclass(eq=False)  # Identity semantics, so each admission is one section's view
class Admission:
    """One attempt's admission steps: each method takes the ledger lock for one short step."""

    attempt: SignInAttempt  # The request this view belongs to
    ledger: Ledger  # Generations and retained tokens, guarded by the ledger lock

    def is_current(self) -> bool:
        """Return True while no sign-out has cancelled this attempt's generation."""
        with self.ledger.lock:  # Read the generation under the ledger lock
            return self.ledger.generations.get(self.attempt.browser_key, 0) == self.attempt.generation  # Not cancelled

    def keep_session(self, session_token: str, lifetime: timedelta | None) -> bool:
        """Keep a session token for the browser. Return False, and keep nothing, when stale or at a bound."""
        with self.ledger.lock:  # Check, reserve, and fill as one step
            if self.ledger.generations.get(self.attempt.browser_key, 0) != self.attempt.generation:  # Cancelled
                return False  # The caller must close the session instead
            entry = self.ledger.retained.reserve(self.attempt.browser_key, True, lifetime)  # Fail closed at a bound
            if entry is None:  # A bound is reached, so the session is refused and the caller closes it
                return False  # Nothing is kept
            self.ledger.retained.settle(entry, session_token)  # The lifetime starts now, after the session exists
            return True  # The session was kept

    def issue_pending(self, issue: Callable[[], str]) -> str | None:
        """Reserve, issue, and settle one pending record. Return None when stale, and raise at a bound before issuing.

        The issue runs with no ledger lock held, so only this browser waits behind a slow issue.
        """
        with self.ledger.lock:  # Check and reserve as one step, before any record exists
            if self.ledger.generations.get(self.attempt.browser_key, 0) != self.attempt.generation:  # Cancelled
                return None  # Nothing is issued, and the caller releases its challenge
            entry = self.ledger.retained.reserve(self.attempt.browser_key, False, None)  # Reserved, not yet issued
            if entry is None:  # A bound is reached, so no record is issued
                raise PendingCapacityError("pending sign-in capacity reached")  # The blueprint maps this signal
        token: str | None = None  # Stays None when the issue raises, so the reserved slot is returned
        try:  # A failed or interrupted issue must return its reserved slot
            token = issue()  # The pending store issues the record, with no ledger lock held
            return token  # Kept for a later sign-out to discard, with its lifetime from the issue
        finally:  # Runs on success and on every error alike
            with self.ledger.lock:  # Settle as one short step
                self.ledger.retained.settle(entry, token)  # None drops the slot, a token keeps the record
