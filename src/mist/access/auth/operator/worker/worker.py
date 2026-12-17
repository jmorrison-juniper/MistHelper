"""Long-lived operator worker that keeps one authenticated SDK session and answers allowlisted reads.

The worker owns its SDK client. A caller sends JSON requests and receives JSON replies. Each
reply holds a fixed reason code and bounded, projected data. It never holds a raw Mist error body.
"""

from __future__ import annotations

import importlib
import json
import logging
import re
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.mist.access.auth.operator.identity.authorization import require_org_access
from src.mist.access.auth.operator.identity.errors import OperatorAccessDenied, OperatorAuthenticationError
from src.mist.access.auth.operator.identity.identity import OperatorIdentity
from src.mist.access.auth.operator.identity.verifier import OperatorVerifier, build_self_fetcher
from src.mist.access.auth.operator.login.sdk_login import REASON_AUTHENTICATED, login_operator_session
from src.mist.access.auth.operator.worker.licensing import LICENSING_COMMAND_DEADLINES, LicensingCommands

logger = logging.getLogger(__name__)  # Module logger, named after this file

MAX_REQUEST_BYTES = 4096  # Largest request line the worker accepts
MAX_RESULT_ITEMS = 100  # Most rows returned for one list read
MAX_RESPONSE_BYTES = 65536  # Largest serialized reply the worker sends
DEFAULT_REQUEST_TIMEOUT_SECONDS = 20.0  # Longest time one command may run, and longest wait for the lock
UUID_PATTERN = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)  # Org id shape


@dataclass(frozen=True)
class ReadSpec:
    """One allowlisted read: its path, the fields it may return, and its shape."""

    path_template: str  # Mist path, with {org_id} where an organization is needed
    fields: tuple[str, ...]  # Only these keys are copied into a reply
    is_list: bool  # True when Mist returns a list of objects
    requires_org: bool = False  # True when the caller must name an organization


READ_OPERATIONS: dict[str, ReadSpec] = {
    "self": ReadSpec("/api/v1/self", ("id", "email"), is_list=False),  # The operator's own identity
    "org_sites": ReadSpec(
        "/api/v1/orgs/{org_id}/sites", ("id", "name"), is_list=True, requires_org=True
    ),  # Sites in one org
}


def _refusal(reason: str) -> dict[str, Any]:
    """Return a reply that carries only a fixed reason code."""
    return {"ok": False, "reason": reason}  # No Mist text is included


SDK_LOGGER_NAME = "mistapi"  # Logger that the SDK writes its records to


def silence_sdk_output() -> None:
    """Stop the SDK console and the SDK logger in this process only.

    Call it before authentication in a worker process. The SDK console prints the Mist
    detail on a failed login, and the SDK logger records response data. The parent process
    keeps its own logging, because this function changes only the current interpreter.
    """
    sdk_console = importlib.import_module("mistapi.__logger").console  # The SDK console object
    sdk_console.level = 0  # Level 0 makes every console print a no-op
    sdk_logger = logging.getLogger(SDK_LOGGER_NAME)  # The SDK logger
    sdk_logger.disabled = True  # Drop every SDK log record in this process
    logger.info("SDK console and SDK logger are silenced in this worker process")  # Log only our own line


class OperatorWorker:
    """Hold one operator's SDK client and answer requests for it."""

    def __init__(
        self,
        api_session: Any,
        request_timeout_seconds: float = DEFAULT_REQUEST_TIMEOUT_SECONDS,
        export_directory: Path | None = None,
    ) -> None:
        """Bind the worker to one SDK client. The client is never shared."""
        self._api = api_session  # Authenticated client owned by this worker alone
        self._identity: OperatorIdentity | None = None  # Set only after a verified login
        self._closed = False  # True after a failed login, a shutdown, or a timeout
        self._request_timeout = request_timeout_seconds  # Bound on one command and on the wait for the lock
        self._lock = threading.Lock()  # Serializes commands, so concurrent callers never share a request
        self._licensing = LicensingCommands(api_session, export_directory)  # Fixed licensing commands

    @property
    def is_closed(self) -> bool:
        """Return True once the worker refuses every further command."""
        return self._closed  # Read the lifecycle flag

    def handle(self, request: dict[str, Any]) -> dict[str, Any]:
        """Run one command at a time, with a deadline, and return the reply."""
        # pylint: disable=consider-using-with  # A bounded lock wait needs acquire(timeout), which has no with form
        if self._closed:  # A closed worker refuses every command
            return _refusal("worker_closed")  # No command runs after a failure, a shutdown, or a timeout
        acquired = self._lock.acquire(timeout=self._request_timeout)  # Bounded wait for the previous command
        if not acquired:  # The previous command did not finish in time
            return _refusal("busy")  # Refuse instead of queueing without limit
        try:  # The lock is released on every path
            return self._run_bounded(request)  # The command runs under its deadline
        finally:  # Always release the lock for the next caller
            self._lock.release()  # Let the next command start

    def _run_bounded(self, request: dict[str, Any]) -> dict[str, Any]:
        """Run one command on a daemon thread, and close the worker when it misses its deadline."""
        outcome: dict[str, Any] = {}  # The reply, set by the command thread
        finished = threading.Event()  # Set when the command thread has a reply

        def run_command() -> None:
            """Run the command and record its reply, without any exception text."""
            try:  # Catch every failure, so no exception text leaves the worker
                outcome["reply"] = self._dispatch(request)  # The command's own reply
            except Exception as error:  # pylint: disable=broad-exception-caught  # Only the error type name is kept
                logger.info("Operator worker command failed with %s", type(error).__name__)  # Type only, no message
                outcome["reply"] = _refusal("internal_error")  # Fixed reason, no exception text
            finally:  # Signal the waiting caller on every path
                finished.set()  # The reply is ready

        threading.Thread(target=run_command, daemon=True).start()  # A daemon thread cannot hold the process open
        if not finished.wait(self._deadline_for(request)):  # The command missed its deadline
            self._closed = True  # The worker stops, so the SDK call cannot be followed by another command
            logger.error("Operator worker command timed out and the worker was closed")  # Log without request data
            return _refusal("timeout")  # Fixed reason for the caller
        reply: dict[str, Any] = outcome["reply"]  # The command finished in time
        return reply  # The command's reply

    def _deadline_for(self, request: dict[str, Any]) -> float:
        """Return the command deadline: the licensing table for a licensing command, else the default."""
        command = request.get("command") if request.get("op") == "licensing" else None  # Only licensing has its own
        if isinstance(command, str) and command in LICENSING_COMMAND_DEADLINES:  # A fixed licensing command
            return LICENSING_COMMAND_DEADLINES[command]  # Its own, longer deadline
        return self._request_timeout  # Every other command keeps the short deadline

    def _dispatch(self, request: dict[str, Any]) -> dict[str, Any]:
        """Route one request to its handler and return the reply."""
        operation = request.get("op")  # The command name chosen by the caller
        if operation == "shutdown":  # Stop the worker on request
            return self._shutdown()  # Close the worker
        if operation == "login":  # Verify the operator once
            return self._login(request)  # Password and MFA path
        if operation == "read":  # Run an allowlisted read
            return self._read(request)  # Read path
        if operation == "licensing":  # Run one fixed licensing command
            return self._licensing_command(request)  # Licensing path
        return _refusal("unknown_command")  # Any other command is refused

    def _licensing_command(self, request: dict[str, Any]) -> dict[str, Any]:
        """Run one fixed licensing command for the verified operator, and bound its reply."""
        if self._identity is None:  # Licensing commands need a verified login
            return _refusal("not_authenticated")  # Refuse before any Mist call
        command = request.get("command")  # Fixed command name chosen by the caller
        if not isinstance(command, str) or command not in LICENSING_COMMAND_DEADLINES:  # Not on the table
            return _refusal("command_not_allowed")  # Refuse before any Mist call
        payload = request.get("payload")  # Command arguments, validated by each service
        if not isinstance(payload, dict):  # The payload must be an object
            return _refusal("malformed_request")  # Refuse before any Mist call
        reply = self._licensing.run(command, payload)  # The existing service runs the command
        if len(json.dumps(reply)) > MAX_RESPONSE_BYTES:  # Refuse a reply that the parent cannot carry
            logger.info("Licensing reply exceeded the reply bound and was refused")  # Log the fact only
            return _refusal("reply_too_large")  # Explicit refusal, never a truncated reply
        return reply  # The bounded reply from the service

    def _shutdown(self) -> dict[str, Any]:
        """Close the worker and drop its reference to the client."""
        self._closed = True  # Refuse every later command
        self._identity = None  # Drop the verified identity from memory
        logger.info("Operator worker shut down")  # Log the lifecycle change
        return {"ok": True, "reason": "shutdown"}  # Confirm the stop

    def _login(self, request: dict[str, Any]) -> dict[str, Any]:
        """Run the password and MFA login, then verify the identity once."""
        if self._identity is not None:  # A second login would replace a verified session
            return _refusal("already_logged_in")  # Refuse without a request
        credentials = request.get("credentials")  # Synthetic or operator credentials
        if not isinstance(credentials, dict):  # The payload must be an object
            return self._fail_login("credentials_missing")  # Close after a bad payload
        outcome = login_operator_session(
            self._api,
            str(credentials.get("email", "")),  # Blank values are refused by the wrapper
            str(credentials.get("password", "")),  # Blank values are refused by the wrapper
            credentials.get("two_factor"),  # Optional MFA code
        )
        if outcome.reason != REASON_AUTHENTICATED:  # The SDK path did not authenticate
            return self._fail_login(outcome.reason)  # Close and return only the reason
        return self._verify_identity()  # Confirm the identity from the self read

    def _verify_identity(self) -> dict[str, Any]:
        """Read the self endpoint, then store the identity if it is complete."""
        try:  # Any verification failure closes the worker
            identity = OperatorVerifier(build_self_fetcher(self._api)).verify()  # One read-only self request
        except OperatorAuthenticationError:  # The self response did not verify the operator
            return self._fail_login("not_verified")  # Close the worker
        self._identity = identity  # Keep the verified identity for org checks
        logger.info("Operator worker authenticated for %s", identity.mist_user_id)  # Log without the email
        identity_reply = {  # Verified identity evidence the parent needs for org and MSP checks
            "mist_user_id": identity.mist_user_id,
            "email": identity.email,
            "org_roles": dict(identity.org_roles),
            "msp_operator": identity.msp_operator,
        }
        return {"ok": True, "reason": REASON_AUTHENTICATED, "identity": identity_reply}

    def _fail_login(self, reason: str) -> dict[str, Any]:
        """Close the worker after a failed login, so later commands are refused."""
        self._closed = True  # A failed login ends the worker
        logger.info("Operator worker login failed: reason %s", reason)  # Log the reason only
        return _refusal(reason)  # Reply with the fixed reason

    def _read(self, request: dict[str, Any]) -> dict[str, Any]:
        """Run one allowlisted read for the verified operator."""
        if self._identity is None:  # Reads need a verified login
            return _refusal("not_authenticated")  # Refuse before any request
        name = request.get("name")  # Operation name chosen by the caller
        spec = READ_OPERATIONS.get(name) if isinstance(name, str) else None  # Allowlist lookup, string names only
        if spec is None:  # The name is not on the allowlist
            return _refusal("operation_not_allowed")  # Refuse before any request
        try:  # Validate the path arguments and the organization grant
            path = self._build_path(spec, request.get("args"))  # Expand the path template
        except ValueError:  # A malformed argument
            return _refusal("invalid_arguments")  # Refuse before any request
        except OperatorAccessDenied:  # The organization is not in the verified grants
            return _refusal("org_not_permitted")  # Refuse before any request
        response = self._api.mist_get(path)  # One GET to the allowlisted path
        if response.proxy_error or response.status_code != 200:  # Mist did not return a usable reply
            return {"ok": False, "reason": "upstream_error", "status": response.status_code}  # Status only, no body
        return _project(spec, response.data)  # Copy only the allowed fields, within bounds

    def _build_path(self, spec: ReadSpec, args: Any) -> str:
        """Return the concrete path, or raise for a bad argument or an org the operator may not reach."""
        if not spec.requires_org:  # Paths without an organization need no argument check
            return spec.path_template  # The fixed path
        if not isinstance(args, dict) or not isinstance(args.get("org_id"), str):  # The org id must be a string
            raise ValueError("org_id is required")  # Reject a missing org id
        org_id = args["org_id"]  # Organization UUID supplied by the caller
        if not UUID_PATTERN.match(org_id):  # Reject anything that is not a UUID, such as a path fragment
            raise ValueError("org_id is not a UUID")  # Reject a malformed org id
        if self._identity is None:  # Defensive check, the caller already verified the login
            raise OperatorAccessDenied("no verified identity")  # Fail closed
        require_org_access(self._identity, org_id)  # Raises when the org is not granted
        return spec.path_template.format(org_id=org_id)  # Expanded path for the granted org


def _scalar(value: Any) -> Any:
    """Keep a scalar value, and replace any nested value with None."""
    if value is None or isinstance(value, (str, int, float, bool)):  # Only flat values are returned
        return value  # Keep the scalar
    return None  # Drop nested structures, so no nested Mist data leaves the worker


def _project(spec: ReadSpec, data: Any) -> dict[str, Any]:
    """Copy the allowed fields of a Mist result, limit the row count, and check the size."""
    if not spec.is_list:  # One object, such as the self read
        if not isinstance(data, dict):  # Any other shape is refused
            return _refusal("unexpected_shape")  # Do not guess a shape
        rows: Any = {field: _scalar(data.get(field)) for field in spec.fields}  # Copy allowed scalar fields only
        truncated = False  # A single object cannot be truncated
    else:  # A list, such as the site list
        if not isinstance(data, list):  # Any other shape is refused
            return _refusal("unexpected_shape")  # Do not guess a shape
        objects = [row for row in data if isinstance(row, dict)]  # Skip non-object rows
        rows = [
            {field: _scalar(row.get(field)) for field in spec.fields} for row in objects[:MAX_RESULT_ITEMS]
        ]  # Bounded rows
        truncated = len(objects) > MAX_RESULT_ITEMS  # Tell the caller that rows were cut
    reply = {"ok": True, "reason": "read", "data": rows, "truncated": truncated}  # The complete reply
    if len(json.dumps(reply)) > MAX_RESPONSE_BYTES:  # A reply over the bound is refused, not cut mid-value
        return _refusal("result_too_large")  # Refuse the oversized reply
    return reply  # Bounded, projected reply


def serve_lines(worker: OperatorWorker, lines: Iterable[str], write_line: Callable[[str], None]) -> None:
    """Answer one JSON request per line until the worker closes or the input ends."""
    for raw_line in lines:  # Read one request at a time
        if len(raw_line) > MAX_REQUEST_BYTES:  # Refuse an oversized request before parsing it
            write_line(json.dumps(_refusal("request_too_large")))  # Reply with the fixed reason
            continue  # Keep reading after a refused line
        try:  # Parse one JSON object
            request = json.loads(raw_line)  # The request as Python data
        except ValueError:  # Malformed JSON gets a fixed reply
            write_line(json.dumps(_refusal("malformed_request")))  # Reply without echoing the input
            continue  # Keep reading
        if not isinstance(request, dict):  # A request must be an object
            write_line(json.dumps(_refusal("malformed_request")))  # Reply with the fixed reason
            continue  # Keep reading
        write_line(json.dumps(worker.handle(request)))  # One reply per request
        if worker.is_closed:  # Stop reading once the worker is closed
            break  # The loop ends and the process can exit


def run_stdio_worker(
    api_session: Any,
    lines: Iterable[str],
    write_line: Callable[[str], None],
    request_timeout_seconds: float = DEFAULT_REQUEST_TIMEOUT_SECONDS,
    export_directory: Path | None = None,
) -> int:
    """Run the worker entry point for one process and return its exit code.

    The SDK is silenced before anything else runs. No exception leaves this function, so a
    traceback that could carry request data never reaches stderr. A crash gets one fixed reply.
    """
    silence_sdk_output()  # Silence the SDK before any authentication in this process
    worker = OperatorWorker(  # The one client
        api_session, request_timeout_seconds=request_timeout_seconds, export_directory=export_directory
    )
    try:  # Every failure in the loop becomes a fixed reply
        serve_lines(worker, lines, write_line)  # Answer requests until shutdown or end of input
    except Exception as error:  # pylint: disable=broad-exception-caught  # Traceback text could carry request data
        logger.error("Operator worker stopped after %s", type(error).__name__)  # Type only, no message
        try:  # A broken output pipe must not raise a traceback either
            write_line(json.dumps(_refusal("internal_error")))  # Fixed reason for the caller
        except OSError:  # The caller is gone, so there is no one to answer
            logger.info("Operator worker could not write the crash reply")  # Log the fact only
        return 1  # Non-zero exit code for the parent
    return 0  # Normal end: shutdown or end of input
