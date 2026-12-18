"""Shared bookkeeping of one attempt table: the in-flight attempts, their generations, and the reserved tokens.

Every field is guarded by ``lock``. The lock is taken for short steps only, and it is never held across an issue.
"""

from __future__ import annotations

import threading  # Creates the lock that guards every field below
from dataclasses import dataclass, field  # Dataclass fields, with a fresh lock and empty dictionaries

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
