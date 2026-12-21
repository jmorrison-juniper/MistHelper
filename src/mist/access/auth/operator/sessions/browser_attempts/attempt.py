"""One in-flight sign-in request for a browser, and the cancel result that a sign-out receives."""

from __future__ import annotations

from collections.abc import Callable  # Issue callback for a pending record
from dataclasses import dataclass  # Attempt record and the cancel result
from datetime import timedelta  # Optional session lifetime, in the server's own units
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # Only for annotations, so the table module can import this module at run time
    from src.mist.access.auth.operator.sessions.browser_attempts.table import AttemptTable


@dataclass(eq=False)  # Identity semantics, so two attempts with equal fields are still two attempts
class SignInAttempt:
    """One password or code request in flight for one browser identity. Compared by identity only."""

    browser_key: str  # Digest of the browser identity that started the request
    generation: int  # Browser generation when the request started

    def is_current(self, table: AttemptTable) -> bool:
        """Return True while no sign-out has cancelled this attempt's generation."""
        with table.core.section(self) as admission:  # Read the generation inside this browser's section
            return admission.is_current()  # True until a sign-out cancels this request

    def record_session(self, table: AttemptTable, session_token: str, lifetime: timedelta | None = None) -> bool:
        """Keep a session that this attempt created. Return False when stale or at a bound, and the caller closes it.

        ``lifetime`` is the server's session lifetime. When it is None, the session is kept until a sign-out takes it.
        """
        with table.core.section(self) as admission:  # One browser at a time, and the ledger lock inside the admission
            return admission.keep_session(session_token, lifetime)  # Refused when stale or at a bound

    def record_pending(self, table: AttemptTable, issue: Callable[[], str]) -> str | None:
        """Issue a pending record through the callback. Return None when stale, and raise at a bound before issuing.

        The issue runs while this browser's section is held, and no table-wide lock is held. A slow release for one
        browser therefore delays only that browser's sign-in and sign-out.
        """
        with table.core.section(self) as admission:  # Only this browser waits behind this issue
            return admission.issue_pending(issue)  # Reserve, issue, and settle; raises before issuing at a bound


@dataclass(frozen=True)
class CancelledAttempts:
    """Tokens that a cancel takes back from the attempts it made stale."""

    session_tokens: tuple[str, ...] = ()  # Sessions to close, each created by a stale attempt
    pending_tokens: tuple[str, ...] = ()  # Pending records to discard, each created by a stale attempt
