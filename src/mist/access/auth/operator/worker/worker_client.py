"""Parent-side lifecycle for one isolated operator worker process.

One ``WorkerClient`` owns one worker process and serves one operator session. Every
request names its session, and a mismatch is refused before anything is sent. Requests
run one at a time under a deadline. A failed login, a timeout, or a shutdown ends the
process. The client keeps no child stderr, so a credential or a Mist body cannot persist.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import subprocess  # nosec B404 - The client runs the current interpreter with a fixed argument list.
import sys
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from src.mist.access.auth.operator.worker.licensing import LICENSING_COMMAND_DEADLINES
from src.mist.access.auth.operator.worker.worker import READ_OPERATIONS

logger = logging.getLogger(__name__)  # Module logger, named after this file

DEFAULT_TIMEOUT_SECONDS = 20.0  # Deadline for a request, and for the first reply of a new process
MAX_REQUEST_BYTES = 4096  # Largest request the client sends, matching the worker bound
MAX_REPLY_BYTES = 65536 + 4096  # Largest reply the client reads, above the worker reply bound
WORKER_MODULE = "src.mist.access.auth.operator.worker.worker_process"  # Production command for one worker
REPO_ROOT = Path(__file__).resolve().parents[6]  # The repository root, so the module path resolves
_OVERSIZED = object()  # Queue marker for a reply above the client bound
_END_OF_OUTPUT = None  # Queue marker for the worker closing its stdout


def _refusal(reason: str) -> dict[str, Any]:
    """Return a reply that carries only a fixed reason code."""
    return {"ok": False, "reason": reason}  # No worker text is included


def _child_environment() -> dict[str, str]:
    """Return the environment without any MIST_* variable, so no shared token reaches the worker."""
    return {key: value for key, value in os.environ.items() if not key.startswith("MIST_")}  # Drop shared settings


class WorkerClient:  # pylint: disable=too-many-instance-attributes  # Each attribute holds one lifecycle fact
    """Serve one operator session through one worker process."""

    def __init__(
        self,
        session_id: str,
        command: Sequence[str] | None = None,
        request_timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        startup_timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        export_directory: Path | None = None,
    ) -> None:
        """Bind the client to one operator session. The process starts on the first request."""
        if not session_id:  # An unbound client would serve anyone
            raise ValueError("session_id is required")  # Refuse to build an unbound client
        self._session_id = session_id  # The one session this worker serves
        self._export_directory = export_directory  # Private directory the parent deletes with the session
        self._command = list(command) if command else self._default_command(export_directory)  # Worker command
        self._request_timeout = request_timeout_seconds  # Deadline for each later request
        self._startup_timeout = startup_timeout_seconds  # Deadline for the first reply of a new process
        self._lock = threading.Lock()  # One request at a time
        self._process: subprocess.Popen[str] | None = None  # The worker process, when running
        self._replies: queue.Queue[Any] = queue.Queue()  # Lines read from the worker stdout
        self._threads: list[threading.Thread] = []  # Reader and stderr drain threads
        self._answered_once = False  # False until the first reply, which uses the startup deadline
        self._closed = False  # True once the process has been ended for any reason

    @staticmethod
    def _default_command(export_directory: Path | None) -> list[str]:
        """Return the production command, with the trusted export directory when one is given."""
        command = [sys.executable, "-m", WORKER_MODULE]  # The production worker module
        if export_directory is not None:  # Only the parent-chosen directory reaches the worker
            command += ["--export-dir", str(export_directory)]  # Passed as one argument, never a shell string
        return command  # Fixed command list

    @property
    def session_id(self) -> str:
        """Return the operator session this client serves."""
        return self._session_id  # Read-only binding, set once at construction

    @property
    def export_directory(self) -> Path | None:
        """Return the private export directory of this session, or None when it has none."""
        return self._export_directory  # Read-only, set once at construction

    def request(
        self, session_id: str, operation: dict[str, Any], timeout_seconds: float | None = None
    ) -> dict[str, Any]:
        """Send one allowed operation and return its reply, or a fixed refusal."""
        if session_id != self._session_id:  # Another operator must not reach this worker
            logger.info("Refused a request for another operator session")  # Log the refusal only
            return _refusal("session_mismatch")  # Nothing is sent
        if not self._is_allowed(operation):  # Writes and unlisted reads are not part of this client
            logger.info("Refused an operation outside the read-only allowlist")  # Log the refusal only
            return _refusal("operation_not_allowed")  # Nothing is sent
        if self._closed:  # A closed worker serves nothing
            return _refusal("worker_closed")  # Nothing is sent
        # pylint: disable=consider-using-with  # A bounded lock wait needs acquire(timeout), which has no with form
        if not self._lock.acquire(timeout=self._request_timeout):  # Serialize requests within a deadline
            return _refusal("busy")  # The previous request did not finish in time
        try:  # The lock is released on every path
            if self._closed:  # The worker closed while this request waited for the lock
                return _refusal("worker_closed")  # Never restart a closed worker
            return self._exchange(operation, timeout_seconds)  # One request and its reply
        finally:  # Always release the lock for the next caller
            self._lock.release()  # Let the next request start

    def close(self) -> None:
        """Ask the worker to shut down, then end the process if it is still running."""
        if self._closed:  # Nothing to end
            return  # Already closed
        if self._process is None:  # Never started, so no process needs a shutdown
            self._closed = True  # Refuse later requests
            return  # Nothing else to do
        self.request(self._session_id, {"op": "shutdown"})  # Graceful stop, under the same rules
        self._terminate(graceful=True)  # End the process if the stop did not finish it

    @staticmethod
    def _is_allowed(operation: dict[str, Any]) -> bool:
        """Return True only for login, shutdown, and reads named on the worker allowlist."""
        name = operation.get("op")  # The command the caller asked for
        if name in ("login", "shutdown"):  # Lifecycle commands
            return True  # Allowed
        if name == "read":  # Reads must name an allowlisted operation
            return operation.get("name") in READ_OPERATIONS  # Only the worker allowlist passes
        if name == "licensing":  # Licensing runs only the fixed command table
            return operation.get("command") in LICENSING_COMMAND_DEADLINES  # Unlisted commands are refused
        return False  # Writes and any other command are refused

    def _exchange(self, operation: dict[str, Any], timeout_seconds: float | None = None) -> dict[str, Any]:
        """Start the process if needed, send one request, and wait for its reply under a deadline."""
        if self._process is None and not self._start():  # Start the worker on first use
            return _refusal("start_failed")  # The process could not start
        line = self._encode(operation)  # One JSON line, bounded
        if line is None:  # The request is over the bound
            return _refusal("request_too_large")  # Nothing is sent
        timeout = (
            timeout_seconds
            if timeout_seconds is not None
            else (self._request_timeout if self._answered_once else self._startup_timeout)
        )  # A command deadline wins, otherwise startup and request deadlines apply
        if not self._send(line):  # The worker pipe is gone
            self._terminate(graceful=False)  # Clean up the dead process
            return _refusal("worker_exited")  # Report the exit only
        return self._receive(operation, timeout)  # Read the reply under the deadline

    def _receive(self, operation: dict[str, Any], timeout: float) -> dict[str, Any]:
        """Read one reply, and end the process when the reply is missing, late, or malformed."""
        try:  # Wait for the next line under the deadline
            item = self._replies.get(timeout=timeout)  # The next line, or a marker
        except queue.Empty:  # The worker did not answer in time
            logger.info("Operator worker did not answer in time and was ended")  # Log without request data
            self._terminate(graceful=False)  # Kill the process
            return _refusal("timeout")  # Fixed reason
        if item is _END_OF_OUTPUT:  # The worker closed its output
            self._terminate(graceful=False)  # Clean up
            return _refusal("worker_exited")  # Fixed reason
        if item is _OVERSIZED:  # The reply is over the bound
            self._terminate(graceful=False)  # Do not trust an oversized reply
            return _refusal("reply_too_large")  # Fixed reason
        reply = self._parse(item)  # The reply as a dictionary, or None
        if reply is None:  # The reply is not a valid object
            self._terminate(graceful=False)  # Do not trust a malformed reply
            return _refusal("malformed_reply")  # Fixed reason
        self._answered_once = True  # Later requests use the request deadline
        self._finish_if_worker_closed(operation, reply)  # End the process when the worker closed itself
        logger.info("Operator worker request returned reason %s", reply.get("reason"))  # Log the reason only
        return reply  # A reply that carries only the worker's fixed fields

    def _finish_if_worker_closed(self, operation: dict[str, Any], reply: dict[str, Any]) -> None:
        """Clean up after a failed login, or after a shutdown, which closes the worker."""
        if operation.get("op") == "shutdown":  # A shutdown stops the worker
            self._terminate(graceful=True)  # Wait briefly for the exit, then end it
        elif operation.get("op") == "login" and reply.get("ok") is not True:  # A failed login closes the worker
            self._terminate(graceful=False)  # End the process now, with no stored output

    def _start(self) -> bool:
        """Start the worker process and its readers. Return False when it cannot start."""
        # pylint: disable=consider-using-with  # The worker lives across requests, so its pipes close in _terminate
        try:  # Starting can fail when the interpreter or module is missing
            self._process = subprocess.Popen(  # nosec B603 - Fixed command list, no shell, requests only on stdin
                self._command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                cwd=str(REPO_ROOT),
                env=_child_environment(),
            )
        except OSError:  # The command could not run
            logger.error("Operator worker process could not start")  # Log the fact, not the command
            return False  # Caller reports a fixed reason
        self._threads = [  # Readers keep the pipes from blocking the worker
            threading.Thread(target=self._read_replies, args=(self._process,), daemon=True),
            threading.Thread(target=self._discard_stderr, args=(self._process,), daemon=True),
        ]
        for thread in self._threads:  # Start both readers
            thread.start()  # The reader runs until its pipe closes
        logger.info("Operator worker process started")  # Log the lifecycle event only
        return True  # The process is ready for requests

    def _read_replies(self, process: subprocess.Popen[str]) -> None:
        """Queue each stdout line, and mark the end of output or an oversized line."""
        if process.stdout is None:  # The pipe is always set when the process is started
            self._replies.put(_END_OF_OUTPUT)  # Report the missing output as the end
            return  # Nothing to read
        for line in iter(process.stdout.readline, ""):  # Read until the worker closes stdout
            self._replies.put(_OVERSIZED if len(line) > MAX_REPLY_BYTES else line)  # Bound each reply
        self._replies.put(_END_OF_OUTPUT)  # The worker is gone, so no more replies will come

    @staticmethod
    def _discard_stderr(process: subprocess.Popen[str]) -> None:
        """Read and drop stderr so the worker never blocks on it. Nothing is stored."""
        stream = process.stderr  # The narrowed pipe, so the reader below is typed
        if stream is None:  # The pipe is always set when the process is started
            return  # Nothing to drain
        for _chunk in iter(lambda: stream.read(4096), ""):  # Drop every chunk
            pass  # Intentionally kept out of memory and out of logs

    def _send(self, line: str) -> bool:
        """Write one request line. Return False when the worker pipe is gone."""
        if self._process is None or self._process.stdin is None:  # The process must be running to receive a line
            return False  # Nothing can be sent
        try:  # The pipe can close at any time
            self._process.stdin.write(line)  # One request per line
            self._process.stdin.flush()  # Deliver it now
        except (OSError, ValueError):  # The worker exited, so the pipe is broken
            return False  # Caller cleans up
        return True  # Sent

    @staticmethod
    def _encode(operation: dict[str, Any]) -> str | None:
        """Return the request as one bounded JSON line, or None when it is too large."""
        line = json.dumps(operation) + "\n"  # One request per line
        return line if len(line) <= MAX_REQUEST_BYTES else None  # Refuse an oversized request

    @staticmethod
    def _parse(line: str) -> dict[str, Any] | None:
        """Return the reply as a dictionary with a boolean ok field, or None when it is not valid."""
        try:  # The worker must send JSON
            reply = json.loads(line)  # Parse the line
        except ValueError:  # Not JSON
            return None  # Malformed
        if not isinstance(reply, dict) or not isinstance(reply.get("ok"), bool):  # Wrong shape
            return None  # Malformed
        return reply  # A valid reply

    def _terminate(self, graceful: bool) -> None:
        """End the worker process, close its pipes, and join its readers."""
        process = self._process  # The process to end, if any
        self._closed = True  # No later request is served by this process
        if process is None:  # Nothing was started
            return  # Nothing to end
        if graceful:  # Give a shutdown a short chance to finish
            try:  # The wait is bounded
                process.wait(timeout=5)  # Wait for a clean exit
            except subprocess.TimeoutExpired:  # The process did not exit in time
                logger.info("Operator worker did not exit after shutdown, so it was killed")  # Log the fact only
        if process.poll() is None:  # The process is still running
            process.kill()  # Force termination
        process.wait(timeout=30)  # Reap the process, so no zombie remains
        for pipe in (process.stdin, process.stdout, process.stderr):  # Release every pipe
            if pipe is not None and not pipe.closed:  # Skip a pipe that is already closed
                pipe.close()  # Close it
        for thread in self._threads:  # Join the readers, which end once their pipes close
            thread.join(timeout=10)  # Bounded join
        self._process = None  # The process is gone
        logger.info("Operator worker process ended")  # Log the lifecycle event only
