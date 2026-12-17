"""Periodic expiry sweep for operator sessions. One daemon thread, bounded interval, stoppable once.

The sweep calls a zero-argument callable that returns the number of removed sessions. The
callable is ``OperatorSessionService.purge_expired``, so each expired session runs the same
owner cleanup as a logout. A failed sweep is logged and the loop continues, so a later
session still expires on time.
"""

from __future__ import annotations

import logging
import math
import threading
from collections.abc import Callable

from src.mist.access.auth.operator.sessions.session_store import OperatorCleanupError

logger = logging.getLogger(__name__)  # Module logger, named after this file

DEFAULT_SWEEP_INTERVAL_SECONDS = 60.0  # Spec sweeper interval for expired operator sessions
MIN_SWEEP_INTERVAL_SECONDS = 0.001  # Lower bound that still allows short, deterministic tests
MAX_SWEEP_INTERVAL_SECONDS = 3600.0  # Upper bound so an expired session is checked at least hourly
STOP_JOIN_TIMEOUT_SECONDS = 10.0  # Longest wait for an in-flight sweep during shutdown
THREAD_NAME = "operator-session-expiry"  # Name shown in thread dumps


class SessionExpiryMaintenance:
    """Run the expiry sweep on a timer, with an idempotent start and an idempotent stop."""

    def __init__(
        self,
        sweep: Callable[[], int],
        interval_seconds: float = DEFAULT_SWEEP_INTERVAL_SECONDS,
    ) -> None:
        """Store the sweep and the interval. Raise ValueError when the interval is outside its bounds."""
        if not (
            isinstance(interval_seconds, (int, float))
            and not isinstance(interval_seconds, bool)
            and math.isfinite(interval_seconds)
            and MIN_SWEEP_INTERVAL_SECONDS <= interval_seconds <= MAX_SWEEP_INTERVAL_SECONDS
        ):  # Reject a value that could spin the CPU or never run
            raise ValueError("operator session sweep interval is outside the allowed bounds")  # No value echoed
        self._sweep = sweep  # Zero-argument sweep, returns the removed count
        self._interval = float(interval_seconds)  # Seconds between sweeps
        self._stop_event = threading.Event()  # Set once by stop, which ends the loop
        self._lock = threading.Lock()  # Guards the thread handle and the stop flag
        self._thread: threading.Thread | None = None  # Set by start, never replaced
        self._stopped = False  # True after stop, so a stopped instance cannot restart

    @property
    def is_running(self) -> bool:
        """Return True while the sweep thread is alive."""
        with self._lock:  # Read the handle under the lock
            thread = self._thread  # Current handle, if any
        return thread is not None and thread.is_alive()  # Alive means the loop has not ended

    def start(self) -> None:
        """Start the sweep thread once. A second call does nothing. A stopped instance cannot start again."""
        with self._lock:  # One start at a time
            if self._stopped:  # A stopped instance must not leak a new thread
                raise RuntimeError("operator session expiry maintenance was stopped and cannot restart")
            if self._thread is not None:  # Already started, so nothing to do
                return  # Idempotent
            self._thread = threading.Thread(
                target=self._run, name=THREAD_NAME, daemon=True
            )  # Daemon: never blocks exit
            self._thread.start()  # The loop runs until stop
        logger.info("Operator session expiry maintenance started")  # Lifecycle event only

    def stop(self) -> None:
        """Stop the loop and wait a bounded time for an in-flight sweep. A second call does nothing."""
        with self._lock:  # One stop at a time
            if self._stopped:  # Already stopped
                return  # Idempotent
            self._stopped = True  # No start is accepted after this point
            thread = self._thread  # The thread to join, if one was started
        self._stop_event.set()  # Ends the loop at its next wait
        if thread is None or thread is threading.current_thread():  # Nothing to join, or called from the sweep itself
            return  # Never join the current thread
        thread.join(STOP_JOIN_TIMEOUT_SECONDS)  # Bounded wait for an in-flight sweep
        if thread.is_alive():  # The sweep did not finish in time
            logger.error("Operator session expiry maintenance did not stop within the timeout")  # Explicit failure
        else:  # The thread ended as requested
            logger.info("Operator session expiry maintenance stopped")  # Lifecycle event only

    def sweep_once(self) -> int | None:
        """Run one sweep now. Return the removed count, or None when the sweep failed.

        A failure is logged and never stops the loop. None means the removed count is unknown.
        """
        try:  # Every failure is contained here, so the loop cannot end on one bad sweep
            removed = self._sweep()  # Expired sessions are released by the owner cleanup
        except OperatorCleanupError:  # A release step failed, and the owner already logged the step names
            logger.error("Operator session expiry cleanup failed for at least one session; sweeps continue")  # Explicit
            return None  # The removed count is unknown after a failed release
        except Exception as error:  # pylint: disable=broad-exception-caught  # The loop must survive any failed sweep
            logger.error("Operator session expiry sweep failed with %s; sweeps continue", type(error).__name__)
            return None  # Type name only, no message text, and the count is unknown
        logger.debug("Operator session expiry sweep removed %d sessions", removed)  # Count only
        return removed  # Caller may report the sweep

    def _run(self) -> None:
        """Sweep after each interval until stop is requested."""
        while not self._stop_event.wait(self._interval):  # Returns True only when stop was requested
            self.sweep_once()  # Every failure is contained inside sweep_once
