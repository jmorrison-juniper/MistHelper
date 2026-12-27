"""Parent-side lifecycle for one isolated operator worker process.

One ``WorkerClient`` owns one worker process and serves one operator session. Every
request names its session, and a mismatch is refused before anything is sent. Requests
run one at a time under a deadline. A failed login, a timeout, or a shutdown ends the
process. The client keeps no child stderr, so a credential or a Mist body cannot persist.
"""

from __future__ import annotations

import json
import logging
import math  # Finite check for every timeout value
import os
import queue
import stat
import subprocess  # nosec B404 - The client runs the current interpreter with a fixed argument list.
import sys
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.mist.access.auth.operator.worker.campus import CampusChannel
from src.mist.access.auth.operator.worker.licensing import (
    COMMAND_GRACE_SECONDS,
    HANDOFF_FILE_PATTERN,
    HANDOFF_KIND_BY_COMMAND,
    HANDOFF_MAX_BYTES,
    HANDOFF_REASON,
    LICENSING_COMMAND_DEADLINES,
)
from src.mist.access.auth.operator.worker.worker import MAX_REQUEST_BYTES, READ_OPERATIONS

logger = logging.getLogger(__name__)  # Module logger, named after this file

DEFAULT_TIMEOUT_SECONDS = 20.0  # Deadline for a request, and for the first reply of a new process
MAX_TIMEOUT_SECONDS = max(LICENSING_COMMAND_DEADLINES.values()) + COMMAND_GRACE_SECONDS  # Includes parent grace
MAX_REPLY_BYTES = 65536 + 4096  # Largest reply line the client reads, above the worker inline bound
WORKER_MODULE = "src.mist.access.auth.operator.worker.worker_process"  # Production command for one worker
REPO_ROOT = Path(__file__).resolve().parents[6]  # The repository root, so the module path resolves
_OVERSIZED = object()  # Queue marker for a reply above the client bound
_END_OF_OUTPUT = None  # Queue marker for the worker closing its stdout
# Replies that leave an open challenge in place. code_not_confirmed is a Mist 401, and malformed_request is refused
# before any Mist call. Every other failed code reply ends the worker, as the worker itself does.
CHALLENGE_KEEPING_CODE_REASONS = frozenset({"code_not_confirmed", "malformed_request"})
EXPECTED_HANDOFF_REASONS: dict[str, str] = {  # The reason that each handing-off command returns on success
    "organizations": "organizations",
    "comparison": "comparison",
}


def _refusal(reason: str) -> dict[str, Any]:
    """Return a reply that carries only a fixed reason code."""
    return {"ok": False, "reason": reason}  # No worker text is included


@dataclass(frozen=True)
class _ExpectedHandoff:
    """The command, kind, and private directory that one handoff reply must match."""

    command: str  # The licensing command that the request named
    kind: str  # The one handoff kind that the command may write
    directory: Path  # The trusted session directory that the worker wrote into


def _is_handoff_name(file_name: object, kind: str) -> bool:
    """Return True only for an exact allowed name of the given kind."""
    return (
        isinstance(file_name, str)
        and HANDOFF_FILE_PATTERN.fullmatch(file_name) is not None
        and file_name.startswith(f"handoff_{kind}_")
    )  # Pattern first, then the kind prefix that the command requires


def _child_environment() -> dict[str, str]:
    """Return the environment without any MIST_* variable, so no shared token reaches the worker."""
    environment = {key: value for key, value in os.environ.items() if not key.startswith("MIST_")}  # Drop shared
    environment["PYTHONUNBUFFERED"] = "1"  # Replies reach the parent without waiting for a full buffer
    return environment  # Fixed environment for the worker process


def _owned_by_this_user(file_status: os.stat_result) -> bool:
    """Return True when the file or directory belongs to the current account.

    Windows has no numeric owner, so the check is skipped there. The private directory ACL guards it.
    """
    if sys.platform == "win32":  # Windows has no numeric owner, so the private directory ACL guards it
        return True  # No numeric owner to compare
    # pylint: disable=no-member  # os.getuid exists on every POSIX system, and the win32 branch above returns first
    return file_status.st_uid == os.getuid()  # Same account that created the directory


class HandoffReader:
    """Read, check, and remove one handoff file from the trusted session directory."""

    def __init__(self, export_directory: Path) -> None:
        """Bind the reader to the private directory that the worker writes into."""
        self._directory = export_directory  # Trusted directory chosen by the parent

    def read(self, file_name: str, kind: str, command: str) -> dict[str, Any]:
        """Return the validated reply from the file, or a fixed refusal. A file that this reader owns is removed."""
        if not HANDOFF_FILE_PATTERN.fullmatch(file_name) or not file_name.startswith(f"handoff_{kind}_"):
            logger.error("Handoff name is outside the allowed names")  # Fact only, the name is never logged
            return _refusal("export_incomplete")  # Nothing is read or removed for a name outside the pattern
        if not self._directory_is_private():  # A symlink or a foreign owner is never read, and never cleaned
            logger.error("Handoff directory failed the owner or link check")  # Fact only, no path
            return _refusal("export_incomplete")  # Explicit refusal, nothing read or removed
        try:  # Remove the handoff whatever the outcome, so no oversized or invalid file stays
            return self._read_checked(file_name, kind, command)
        finally:  # Removal runs on success and on every refusal
            self.remove(file_name)  # Exact allowed name, checked before this point

    def _read_checked(self, file_name: str, kind: str, command: str) -> dict[str, Any]:
        """Check the file, then validate the JSON shape of the reply."""
        raw = self._read_bytes(self._directory / file_name)  # Bounded read of one regular file
        if raw is None:  # Missing, a link, a foreign owner, or not a regular file
            logger.error("Handoff file failed the file check")  # Fact only, no name
            return _refusal("export_incomplete")  # Explicit refusal
        if len(raw) > HANDOFF_MAX_BYTES:  # Over the handoff bound, so the content is not trusted
            logger.error("Handoff file is larger than the handoff limit")  # Fact only
            return _refusal("handoff_too_large")  # Explicit refusal, the file is removed by the caller
        if not raw:  # An empty file is a partial write
            logger.error("Handoff file is empty")  # Fact only
            return _refusal("export_incomplete")  # Explicit refusal
        checked = _checked_reply(raw, kind, EXPECTED_HANDOFF_REASONS[command])  # Schema for the kind
        if checked is None:  # Malformed JSON or the wrong shape
            logger.error("Handoff file failed the JSON shape check for %s", kind)  # Kind only
            return _refusal("export_incomplete")  # Explicit refusal
        logger.debug("Read a %s handoff file with %d bytes", kind, len(raw))  # Size only
        return checked  # Validated, with unknown keys dropped

    def _directory_is_private(self) -> bool:
        """Return True when the directory is a real directory that the current account owns."""
        if self._directory.is_symlink() or not self._directory.is_dir():  # A link or a missing directory
            return False  # Refused before any file is opened
        return _owned_by_this_user(self._directory.stat())  # Owner check, when the platform has one

    def _read_bytes(self, path: Path) -> bytes | None:
        """Open the file without following a link, check it is a regular file of this account, and read it."""
        if path.is_symlink():  # A link inside the directory is never followed
            return None  # Refused before the open
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)  # No link on POSIX
        try:  # The file can vanish or be replaced between the checks
            handle_number = os.open(path, flags)  # Descriptor of the checked file
        except OSError:  # Missing or refused
            return None  # Explicit refusal by the caller
        with os.fdopen(handle_number, "rb") as handle:  # Close the descriptor on every path
            file_status = os.fstat(handle.fileno())  # Status of the descriptor, not of the name
            if not stat.S_ISREG(file_status.st_mode) or not _owned_by_this_user(file_status):  # Type and owner
                return None  # Refused: not a regular file, or another account owns it
            return handle.read(HANDOFF_MAX_BYTES + 1)  # One byte over the bound proves an oversized file

    def remove(self, file_name: str) -> None:
        """Remove the named handoff file, including a link to it, and never fail the caller."""
        try:  # A file that is already gone is not an error
            (self._directory / file_name).unlink(missing_ok=True)  # Removes the entry, not a link target
        except OSError:  # Another account or a locked file cannot be removed here
            logger.error("Handoff file could not be removed")  # Fact only, no name


def _checked_reply(raw: bytes, kind: str, reason: str) -> dict[str, Any] | None:
    """Return the reply rebuilt from known keys only, or None when the JSON does not match its kind."""
    try:  # The file must hold UTF-8 JSON
        body = json.loads(raw.decode("utf-8"))  # Parsed content
    except (UnicodeDecodeError, ValueError):  # Not JSON
        return None  # Malformed
    if not isinstance(body, dict) or body.get("ok") is not True or body.get("reason") != reason:  # Top level
        return None  # Wrong envelope
    if kind == "discovery":  # The organization snapshot
        return _checked_discovery(body)  # Rebuilt from known keys
    return _checked_compare(body)  # The comparison result, the only other kind


def _checked_discovery(body: dict[str, Any]) -> dict[str, Any] | None:
    """Return the organization snapshot with only the known keys, or None when a row does not match."""
    organizations = body.get("organizations")  # The complete list
    if not isinstance(organizations, list) or body.get("discovery_errors") != []:  # Errors never hand off
        return None  # Refused, the worker only hands off a clean snapshot
    rows: list[dict[str, str]] = []  # Rebuilt rows, unknown keys dropped
    for row in organizations:  # Each row is checked on its own
        if not isinstance(row, dict) or not _is_text(row.get("org_id")) or not _is_text(row.get("name")):
            return None  # A row without an ID or a name is refused
        if row.get("source") not in ("direct", "msp"):  # The only two grant sources
            return None  # Refused
        rows.append({"org_id": row["org_id"], "name": row["name"], "source": row["source"]})  # Known keys only
    return {"ok": True, "reason": "organizations", "organizations": rows, "discovery_errors": []}  # Clean snapshot


def _checked_compare(body: dict[str, Any]) -> dict[str, Any] | None:
    """Return the comparison result with its status and result object, or None when either is missing."""
    status = body.get("status")  # HTTP status from the service
    result = body.get("result")  # The comparison result object
    if type(status) is not int or not isinstance(result, dict):  # Both must have the expected type
        return None  # Malformed comparison
    return {"ok": True, "reason": "comparison", "status": status, "result": result}  # Known keys only


def _is_valid_timeout(value: object) -> bool:
    """Return True for a finite number above zero that does not exceed the longest allowed wait."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):  # Booleans and text are not durations
        return False  # Refuse the value before any wait is set
    if isinstance(value, int):  # Integers compare exactly, so a huge value never converts to float
        return 0 < value <= MAX_TIMEOUT_SECONDS  # Positive and bounded
    return math.isfinite(value) and 0 < value <= MAX_TIMEOUT_SECONDS  # Finite, positive, and bounded


def _is_text(value: Any) -> bool:
    """Return True for a non-empty string."""
    return isinstance(value, str) and bool(value)  # Empty and non-string values are refused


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
        for label, timeout in (  # Each constructor deadline must bound a real wait
            ("request_timeout_seconds", request_timeout_seconds),  # Deadline for later requests
            ("startup_timeout_seconds", startup_timeout_seconds),  # Deadline for the first reply
        ):
            if not _is_valid_timeout(timeout):  # Zero, negative, NaN, infinite, or non-numeric
                bound = MAX_TIMEOUT_SECONDS  # The longest allowed wait, named in the message
                raise ValueError(f"{label} must be a finite number above 0 and at most {bound}")  # Fixed message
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
        if not self._is_allowed(operation):
            logger.info("Refused an operation outside the private worker command list.")
            return _refusal("operation_not_allowed")  # Nothing is sent
        if timeout_seconds is not None and not _is_valid_timeout(timeout_seconds):  # A bad deadline cannot bound a wait
            logger.info("Refused a request with an invalid timeout")  # Fact only, no value
            return _refusal("invalid_timeout")  # Nothing is sent and no lock is taken
        if self._closed:  # A closed worker serves nothing
            return _refusal("worker_closed")  # Nothing is sent
        # pylint: disable=consider-using-with  # A bounded lock wait needs acquire(timeout), which has no with form
        if not self._lock.acquire(timeout=self._lock_wait(operation, timeout_seconds)):  # Wait for the command deadline
            return _refusal("busy")  # The previous request did not finish in time
        try:  # The lock is released on every path
            if self._closed:  # The worker closed while this request waited for the lock
                return _refusal("worker_closed")  # Never restart a closed worker
            return self._exchange(operation, timeout_seconds)  # One request and its reply
        finally:  # Always release the lock for the next caller
            self._lock.release()  # Let the next request start

    def _lock_wait(self, operation: dict[str, Any], timeout_seconds: float | None) -> float:
        """Return how long a caller waits for the lock: the command deadline for a licensing command."""
        if timeout_seconds is not None:  # A caller-chosen deadline wins
            return timeout_seconds  # Used for the lock wait too
        command = self._licensing_command(operation)  # The fixed command, or None
        if command is not None:  # A licensing command waits as long as its own deadline
            return LICENSING_COMMAND_DEADLINES[command]  # The spec deadline for this command
        return self._request_timeout  # Every other request keeps the request deadline

    @staticmethod
    def _licensing_command(operation: dict[str, Any]) -> str | None:
        """Return the licensing command name when the operation is one, else None."""
        command = operation.get("command")  # Named by the caller
        if operation.get("op") == "licensing" and command in LICENSING_COMMAND_DEADLINES:  # Fixed table only
            return str(command)  # The table key
        return None  # Not a licensing command

    def close(self) -> None:
        """End the worker. An active request is interrupted at once, so a running export is cancelled."""
        if self._process is None:  # Never started, or already ended, so nothing needs a shutdown
            self._closed = True  # Refuse later requests
            return  # Nothing else to do
        if not self._lock.acquire(blocking=False):  # A request is in flight, so do not wait for it
            logger.info("Ending the operator worker while a request is active")  # Fact only, no request data
            self._terminate(graceful=False)  # The closed pipe ends the active reply wait at once
            return  # The active request returns worker_exited
        try:  # The lock is held, so no other request can start during the shutdown
            if not self._closed and self._process is not None:  # Only a live worker gets the shutdown
                self._exchange({"op": "shutdown"})  # Graceful stop, sent under the lock
        finally:  # Always release the lock
            self._lock.release()  # Let any queued request see the closed worker
        self._terminate(graceful=True)  # End the process if the stop did not finish it

    @staticmethod
    def _is_allowed(operation: dict[str, Any]) -> bool:
        """Permit only lifecycle commands, fixed reads, licensing, and validated campus commands."""
        name = operation.get("op")  # The command the caller asked for
        if name in ("login", "shutdown", "second_factor"):  # Lifecycle and challenge commands
            return True  # Allowed
        if name == "read":  # Reads must name an allowlisted operation
            return operation.get("name") in READ_OPERATIONS  # Only the worker allowlist passes
        if name == "licensing":  # Licensing runs only the fixed command table
            return operation.get("command") in LICENSING_COMMAND_DEADLINES  # Unlisted commands are refused
        return CampusChannel.deadline(operation) is not None

    def _exchange(self, operation: dict[str, Any], timeout_seconds: float | None = None) -> dict[str, Any]:
        """Start the process if needed, send one request, and wait for its reply under a deadline."""
        if self._closed:  # A closed client never starts or talks to a process again
            return _refusal("worker_closed")  # Nothing is sent
        if self._process is None and not self._start():  # Start the worker on first use
            return _refusal("start_failed")  # The process could not start
        line = self._encode(operation)  # One JSON line, bounded
        if line is None:  # The request is over the bound
            return _refusal("request_too_large")  # Nothing is sent
        timeout = self._reply_deadline(operation, timeout_seconds)  # Command deadline, or startup and request deadlines
        if not self._send(line):  # The worker pipe is gone
            self._terminate(graceful=False)  # Clean up the dead process
            return _refusal("worker_exited")  # Report the exit only
        reply = self._receive(operation, timeout)  # Read the reply under the deadline
        if reply.get("ok") is True and reply.get("reason") == HANDOFF_REASON:  # The reply names a handoff file
            return self._resolve_handoff(operation, reply)  # Read the full result from the private file
        return reply  # A small reply goes to the caller as it is

    def _reply_deadline(self, operation: dict[str, Any], timeout_seconds: float | None) -> float:
        """Return the deadline for one reply: the caller's, the command's, or the startup or request deadline."""
        if timeout_seconds is not None:  # A caller-chosen deadline wins
            return timeout_seconds  # Used as given
        command = self._licensing_command(operation)  # The fixed command, or None
        if command is not None:  # A licensing command has its own deadline
            return LICENSING_COMMAND_DEADLINES[command]  # The spec deadline for this command
        return self._request_timeout if self._answered_once else self._startup_timeout  # Other requests

    def _resolve_handoff(self, operation: dict[str, Any], reply: dict[str, Any]) -> dict[str, Any]:
        """Check the handoff metadata against the request, then read the private file it names."""
        expected = self._expected_handoff(operation, reply)  # Command, kind, and directory, when the request allows one
        file_name = reply.get("handoff")  # The file name, never a path
        if expected is None or not _is_handoff_name(file_name, expected.kind):  # Any mismatch is a malformed reply
            return self._refuse_handoff(file_name)  # Remove the named file, end the worker, refuse
        logger.info("Reading the %s handoff from the private session directory", expected.kind)  # Before the read
        return HandoffReader(expected.directory).read(str(file_name), expected.kind, expected.command)

    def _expected_handoff(self, operation: dict[str, Any], reply: dict[str, Any]) -> _ExpectedHandoff | None:
        """Return what a handoff reply must match for this request, or None when no handoff is allowed."""
        command = self._licensing_command(operation)  # Only a handing-off command may name a file
        kind = HANDOFF_KIND_BY_COMMAND.get(command) if command is not None else None  # The one allowed kind
        if command is None or kind is None or reply.get("kind") != kind or self._export_directory is None:
            return None  # The reply does not answer a request that may hand off
        return _ExpectedHandoff(command, kind, self._export_directory)  # Everything the read needs

    def _refuse_handoff(self, file_name: object) -> dict[str, Any]:
        """Remove the file that a mismatched reply named, end the worker, and refuse with a fixed reason."""
        logger.error("Operator worker named a handoff that does not match its request")  # Fact only, no name
        if (
            self._export_directory is not None
            and isinstance(file_name, str)
            and HANDOFF_FILE_PATTERN.fullmatch(file_name)
        ):
            HandoffReader(self._export_directory).remove(file_name)  # The worker-written file is not kept
        self._terminate(graceful=False)  # A malformed reply ends the worker, as for any other
        return _refusal("malformed_reply")  # Fixed reason, no file read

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
        logger.info("Operator worker request returned ok=%s", reply.get("ok") is True)  # Outcome only, no worker text
        return reply  # A reply that carries only the worker's fixed fields

    def _finish_if_worker_closed(self, operation: dict[str, Any], reply: dict[str, Any]) -> None:
        """End the process after a shutdown or a failed step. An open challenge keeps the process alive."""
        if operation.get("op") == "shutdown":  # A shutdown stops the worker
            self._terminate(graceful=True)  # Wait briefly for the exit, then end it
        elif operation.get("op") == "login" and reply.get("ok") is not True and reply.get("reason") != "mfa_required":
            self._terminate(graceful=False)  # A failed password step closes the worker, a challenge does not
        elif operation.get("op") == "second_factor" and reply.get("ok") is not True:
            if reply.get("reason") not in CHALLENGE_KEEPING_CODE_REASONS:  # Only these replies keep the challenge open
                self._terminate(graceful=False)  # Every other failed code step ends the worker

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
        return line if len(line.encode("utf-8")) <= MAX_REQUEST_BYTES else None  # Refuse an oversized request in bytes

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
        """End the worker process, then release its pipes once every reader has finished."""
        process = self._process  # The process to end, if any
        self._closed = True  # No later request is served by this process
        if process is None:  # Nothing was started
            return  # Nothing to end
        self._stop_process(process, graceful)  # The process is stopped and reaped
        self._release_pipes(process)  # Pipes are released only after the readers end
        self._replies.put(_END_OF_OUTPUT)  # Wake an in-flight reply wait now, even if a reader is slow to end
        self._process = None  # The process is gone
        logger.info("Operator worker process ended")  # Log the lifecycle event only

    @staticmethod
    def _stop_process(process: subprocess.Popen[str], graceful: bool) -> None:
        """Give a shutdown a short chance to exit, then kill the process if it still runs, and reap it."""
        if graceful:  # Give a shutdown a short chance to finish
            try:  # The wait is bounded
                process.wait(timeout=5)  # Wait for a clean exit
            except subprocess.TimeoutExpired:  # The process did not exit in time
                logger.info("Operator worker did not exit after shutdown, so it was killed")  # Log the fact only
        if process.poll() is None:  # The process is still running
            process.kill()  # Force termination
        process.wait(timeout=30)  # Reap the process, so no zombie remains

    def _release_pipes(self, process: subprocess.Popen[str]) -> None:
        """Close the request pipe, join the readers, then close the reply pipes only if no reader still blocks."""
        if process.stdin is not None and not process.stdin.closed:  # No reader owns stdin, so it closes now
            process.stdin.close()  # Close the request pipe
        for thread in self._threads:  # Join the readers first, so no pipe is closed under a blocked read
            thread.join(timeout=10)  # Bounded join, the reader ends once its pipe reports end of file
        if any(thread.is_alive() for thread in self._threads):  # A reader still blocks, so its pipe stays open
            logger.error("Operator worker reader did not finish, so its pipe was left to the process end")  # Fact only
            return  # Closing a pipe under a blocked read would hang the caller
        for pipe in (process.stdout, process.stderr):  # Release the reply and stderr pipes
            if pipe is not None and not pipe.closed:  # Skip a pipe that is already closed
                pipe.close()  # Close it
