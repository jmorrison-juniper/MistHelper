"""Keep one authenticated SDK session for fixed reads and reviewed campus commands.

The worker owns its SDK client. A caller sends JSON requests and receives JSON replies. Each
reply holds a fixed reason code and bounded, projected data. It never holds a raw Mist error body.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import mistapi.__api_session as sdk_session  # The SDK module that holds the cloud catalog, read when called
import mistapi.__logger as sdk_logging  # The SDK module that holds the console, changed only when called

from src.interfaces.portals.licensing_comparison.api import ServiceContext
from src.interfaces.portals.licensing_comparison.service import LicensingComparisonService
from src.mist.access.auth.operator.identity.authorization import require_org_access
from src.mist.access.auth.operator.identity.errors import OperatorAccessDenied, OperatorAuthenticationError
from src.mist.access.auth.operator.identity.identity import OperatorIdentity
from src.mist.access.auth.operator.identity.verifier import OperatorVerifier, build_self_fetcher
from src.mist.access.auth.operator.login.sdk_login import (
    REASON_AUTHENTICATED,
    REASON_CODE_ACCEPTED,
    REASON_CODE_NOT_CONFIRMED,
    REASON_MFA_REQUIRED,
    REASON_RATE_LIMITED,
    REASON_WORKER_UNAVAILABLE,
    complete_second_factor,
    login_operator_session,
)
from src.mist.access.auth.operator.worker.licensing import (
    LICENSING_COMMAND_DEADLINES,
    MAX_INLINE_REPLY_BYTES,
    LicensingCommands,
)

logger = logging.getLogger(__name__)  # Module logger, named after this file

MAX_REQUEST_BYTES = 16 * 1024 * 1024  # Largest request line in UTF-8 bytes, the shared control-data bound
MAX_RESULT_ITEMS = 100  # Most rows returned for one list read
SESSION_LIFETIME_MIN_SECONDS = 10 * 60  # SDK minimum of 10 minutes, as seconds
SESSION_LIFETIME_MAX_SECONDS = 20160 * 60  # SDK maximum of 20160 minutes, as seconds
MAX_RESPONSE_BYTES = MAX_INLINE_REPLY_BYTES  # Largest serialized reply on stdout, the same bound as a licensing reply
SECOND_FACTOR_PATTERN = re.compile(r"[0-9]{4,16}")  # Shape of a second-factor code, checked again in the worker
SDK_CLOUD_LITERAL_HOSTS = frozenset(
    {"api.mistsys.com", "api.ac99.mist.com", "api.gc1.mistsys.com", "api.us.mist-federal.com"}
)  # Hosts that the SDK set_cloud method accepts outside its CLOUDS table
DEFAULT_REQUEST_TIMEOUT_SECONDS = 20.0  # Longest time one command may run, and longest wait for the lock
MSP_SITE_READ_TIMEOUT_SECONDS = LICENSING_COMMAND_DEADLINES["organizations"] + DEFAULT_REQUEST_TIMEOUT_SECONDS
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


def _site_paging_complete(response: Any) -> bool:
    """Require a complete first page before the worker returns a site list."""
    if not isinstance(response.data, list):
        return True  # The projection reports the invalid response shape.
    headers = response.headers
    if not isinstance(headers, Mapping):
        return False
    values: list[int] = []
    for key in ("X-Page-Total", "X-Page-Limit", "X-Page-Page"):
        value = headers.get(key)
        if not isinstance(value, str) or re.fullmatch(r"[0-9]{1,9}", value) is None:
            return False
        values.append(int(value))
    total, limit, page = values
    return page == 1 and limit > 0 and total <= limit and total == len(response.data)


def _paging_complete(spec: ReadSpec, response: Any) -> bool:
    """Reject continuation markers and unproven site list completeness."""
    if response.next:
        return False
    return spec != READ_OPERATIONS["org_sites"] or _site_paging_complete(response)


def allowed_cloud_hosts() -> frozenset[str]:
    """Return every Mist host that the installed SDK accepts, read from its catalog when called."""
    catalog_hosts = {str(entry["host"]) for entry in sdk_session.CLOUDS}  # The host of each regional cloud
    return frozenset(catalog_hosts | SDK_CLOUD_LITERAL_HOSTS)  # Catalog hosts plus the set_cloud literals


def session_lifetime_seconds(identity: Any) -> int | None:
    """Return the optional verified lifetime in seconds, or None when it is absent or outside the bounds.

    The SDK contract gives minutes between 10 and 20160. The identity layer converts them to seconds,
    so the valid range here is 600 to 1209600. A bool or a string is refused, even when it looks numeric.
    """
    value = (
        identity.get("session_lifetime_seconds")
        if isinstance(identity, dict)
        else getattr(identity, "session_lifetime_seconds", None)
    )  # Dictionary or object, whichever the identity layer returns
    if type(value) is not int or not SESSION_LIFETIME_MIN_SECONDS <= value <= SESSION_LIFETIME_MAX_SECONDS:
        return None  # Absent or unsafe values are dropped, never guessed
    return value  # A valid integer number of seconds


def validated_cloud_host(value: Any) -> str | None:
    """Return the host when it is exactly one catalog host, or None for anything else."""
    if not isinstance(value, str) or value not in allowed_cloud_hosts():  # Exact match, no normalizing
        return None  # Refuse an unknown host before any SDK call
    return value  # The validated regional host


SDK_LOGGER_NAME = "mistapi"  # Logger that the SDK writes its records to


def silence_sdk_output() -> None:
    """Stop the SDK console and the SDK logger in this process only.

    Call it before authentication in a worker process. The SDK console prints the Mist
    detail on a failed login, and the SDK logger records response data. The parent process
    keeps its own logging, because this function changes only the current interpreter.
    """
    sdk_console = sdk_logging.console  # The SDK console object, read when the function runs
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
        from src.mist.access.auth.operator.worker.campus import CampusChannel

        self._api = api_session  # Authenticated client owned by this worker alone
        self._identity: OperatorIdentity | None = None  # Set only after a verified login
        self._closed = False  # True after a failed login, a shutdown, or a timeout
        self._challenge_open = False  # True while Mist waits for a second-factor code on this session
        self._request_timeout = request_timeout_seconds  # Bound on one command and on the wait for the lock
        self._lock = threading.Lock()  # Serializes commands, so concurrent callers never share a request
        self._licensing = LicensingCommands(api_session, export_directory)  # Fixed licensing commands
        self._campus = CampusChannel(export_directory)  # Retain one review for this login only.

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
        if self._needs_msp_discovery(request):  # Discovery and the site read need a longer shared deadline.
            return MSP_SITE_READ_TIMEOUT_SECONDS  # Keep the operation bounded.
        return self._campus.deadline(request) or self._request_timeout

    def _needs_msp_discovery(self, request: dict[str, Any]) -> bool:
        """Return whether the requested site read needs an MSP authorization snapshot."""
        args = request.get("args")  # Check the organization before assigning the discovery deadline.
        return (
            request.get("op") == "read"
            and request.get("name") == "org_sites"
            and isinstance(args, dict)
            and isinstance(args.get("org_id"), str)
            and self._identity is not None
            and self._identity.msp_operator
            and not self._identity.has_org(args["org_id"])
        )  # Only foreign organizations need discovery.

    def _dispatch(self, request: dict[str, Any]) -> dict[str, Any]:
        """Route one request to its handler and return the reply."""
        operation = request.get("op")  # The command name chosen by the caller
        if operation == "shutdown":  # Stop the worker on request
            return self._shutdown()  # Close the worker
        if operation == "login":  # Verify the operator once, or open a second-factor challenge
            return self._login(request)  # Password step
        if operation == "second_factor":  # Finish the open challenge with one code
            return self._second_factor(request)  # Code step, no password
        if operation == "read":  # Run an allowlisted read
            return self._read(request)  # Read path
        if operation in ("campus", "campus_switch"):
            return self._campus.run(self._api, self._identity, request)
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
        self._campus.close()
        self._identity = None  # Drop the verified identity from memory
        logger.info("Operator worker shut down")  # Log the lifecycle change
        return {"ok": True, "reason": "shutdown"}  # Confirm the stop

    def _login(self, request: dict[str, Any]) -> dict[str, Any]:
        """Run the password step. Keep the session open for a second factor, or verify the identity once."""
        if self._identity is not None or self._challenge_open:  # A second password step would replace a live login
            return _refusal("already_logged_in")  # Refuse without a request
        credentials = request.get("credentials")  # Synthetic or operator credentials
        if not isinstance(credentials, dict):  # The payload must be an object
            return self._fail_login("credentials_missing")  # Close after a bad payload
        if not self._select_cloud(credentials):  # The host must be a catalog host that the SDK accepted
            return self._fail_login("cloud_rejected")  # Refused before any login request
        outcome = login_operator_session(
            self._api,
            str(credentials.get("email", "")),  # Blank values are refused by the wrapper
            str(credentials.get("password", "")),  # Blank values are refused by the wrapper
        )
        if outcome.reason == REASON_MFA_REQUIRED:  # Mist opened a challenge on this session, so keep it
            self._challenge_open = True  # Only the second-factor operation may run now
            logger.info("Operator worker is waiting for a second-factor code")  # Event only, no code
            return {"ok": False, "reason": REASON_MFA_REQUIRED}  # The worker and its cookies stay open
        if outcome.reason != REASON_AUTHENTICATED:  # The password step did not authenticate
            return self._fail_login(outcome.reason)  # Close and return only the reason
        return self._verify_identity()  # Confirm the identity from the self read

    def _select_cloud(self, credentials: dict[str, Any]) -> bool:
        """Point the SDK at the validated regional host. Return False when the host is refused."""
        cloud_host = validated_cloud_host(credentials.get("cloud_host"))  # Regional host, checked against the catalog
        if cloud_host is None:  # An unknown host could send the password to an arbitrary destination
            return False  # Refused before any SDK call
        self._api.set_cloud(cloud_host)  # Point the SDK at the validated regional host
        return bool(self._api.get_cloud() == cloud_host)  # The SDK must confirm the same host it was given

    def _second_factor(self, request: dict[str, Any]) -> dict[str, Any]:
        """Finish the open challenge with one code, without sending the password again."""
        if not self._challenge_open or self._identity is not None:  # Only an open challenge accepts a code
            return self._fail_login("no_challenge")  # Close, because nothing valid is open
        credentials = request.get("credentials")  # The code travels in the credentials object
        code = credentials.get("two_factor") if isinstance(credentials, dict) else None  # Optional field
        if not isinstance(code, str) or SECOND_FACTOR_PATTERN.fullmatch(code) is None:  # Shape check first
            return _refusal("malformed_request")  # Nothing is sent, and the challenge stays open
        reason = complete_second_factor(self._api, code)  # Public SDK method on the same session object
        if reason == REASON_CODE_ACCEPTED:  # Mist answered 200, so the identity decides the outcome
            self._challenge_open = False  # The challenge is no longer open
            return self._verify_identity(require_two_factor=True)  # Require explicit proof from the identity read
        if reason == REASON_CODE_NOT_CONFIRMED:  # Only an unconfirmed code keeps the challenge open
            return {"ok": False, "reason": REASON_CODE_NOT_CONFIRMED}  # The caller may send another code
        self._challenge_open = False  # Every other outcome ends the challenge
        if reason == REASON_RATE_LIMITED:  # Mist throttled the request, so it is not a wrong code
            return self._fail_login(REASON_RATE_LIMITED)  # Close and report the throttle
        return self._fail_login(REASON_WORKER_UNAVAILABLE)  # Unconfirmed upstream result, closed

    def _verify_identity(self, require_two_factor: bool = False) -> dict[str, Any]:
        """Read the self endpoint, then store the identity if it is complete."""
        try:  # Any verification failure closes the worker
            identity = OperatorVerifier(build_self_fetcher(self._api)).verify(require_two_factor)  # Verify identity
        except OperatorAuthenticationError:  # The self response did not verify the operator
            return self._fail_login("not_verified")  # Close the worker
        self._identity = identity  # Keep the verified identity for org checks
        logger.info("Operator worker authenticated.")
        identity_reply = {  # Verified identity evidence the parent needs for org and MSP checks
            "mist_user_id": identity.mist_user_id,
            "email": identity.email,
            "org_roles": dict(identity.org_roles),
            "msp_operator": identity.msp_operator,
        }
        lifetime = session_lifetime_seconds(identity)  # Optional safe field, present only when valid
        if lifetime is not None:  # Keep the verified lifetime so the parent can end the session on time
            identity_reply["session_lifetime_seconds"] = lifetime  # Integer seconds, bounds checked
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
        path, reason = self._checked_path(spec, request.get("args"))  # Validate arguments and organization grants.
        if path is None:  # A denied request never reaches the organization endpoint.
            return _refusal(reason)  # Keep the specific refusal without response data.
        response = self._api.mist_get(path)  # One GET to the allowlisted path
        if response.proxy_error or response.status_code != 200:  # Mist did not return a usable reply
            return {"ok": False, "reason": "upstream_error", "status": response.status_code}  # Status only, no body
        if not _paging_complete(spec, response):
            logger.info("Read refused: pagination evidence is incomplete")
            return _refusal("pagination_incomplete")
        org_id = request["args"]["org_id"] if spec.requires_org else None  # The validated organization scope
        return _project(spec, response.data, org_id)  # Copy only the allowed fields, within bounds

    def _checked_path(self, spec: ReadSpec, args: Any) -> tuple[str | None, str]:
        """Return an authorized path or a fixed refusal reason."""
        try:  # Preserve the reason for each authorization failure.
            return self._build_path(spec, args), ""  # A validated path has no refusal.
        except ValueError:  # A malformed argument cannot form a safe path.
            return None, "invalid_arguments"
        except OperatorAccessDenied:  # No verified grant names the organization.
            return None, "org_not_permitted"
        except OperatorAuthenticationError:  # Incomplete discovery cannot grant access.
            return None, "msp_discovery_incomplete"

    def _build_path(self, spec: ReadSpec, args: Any) -> str:
        """Return the concrete path, or raise for a bad argument or an org the operator may not reach."""
        if not spec.requires_org:  # Paths without an organization need no argument check
            return spec.path_template  # The fixed path
        if not isinstance(args, dict) or not isinstance(args.get("org_id"), str):  # The org id must be a string
            raise ValueError("org_id is required")  # Reject a missing org id
        org_id = args["org_id"]  # Organization UUID supplied by the caller
        if not UUID_PATTERN.fullmatch(org_id):  # Reject anything that is not a UUID, such as a path fragment
            raise ValueError("org_id is not a UUID")  # Reject a malformed org id
        if self._identity is None:  # Defensive check, the caller already verified the login
            raise OperatorAccessDenied("no verified identity")  # Fail closed
        try:  # A direct grant is checked by the shared helper and needs no MSP discovery.
            require_org_access(self._identity, org_id)  # Raises when no direct privilege names the org
        except OperatorAccessDenied:  # Only a complete MSP snapshot can grant this read.
            self._require_msp_org_access(org_id)  # Discovery decides, and raises when it does not grant
        return spec.path_template.format(org_id=org_id)  # Expanded path for the granted org

    def _require_msp_org_access(self, org_id: str) -> None:
        """Require complete discovery through the authenticated worker before a site read."""
        if self._identity is None or not self._identity.msp_operator:  # An MSP flag alone never grants an org.
            raise OperatorAccessDenied("No verified MSP grant")  # Refuse before discovery.
        context = ServiceContext(
            self._api, None, None, {}, verified_operator_id=self._identity.mist_user_id
        )  # Bind discovery to the worker's verified identity.
        logger.info("Checking the MSP organization grants before a site read.")  # Do not log account data.
        organizations, errors = LicensingComparisonService(context).discover_organizations()  # Read-only discovery.
        logger.debug("MSP discovery returned %d organizations and %d errors.", len(organizations), len(errors))
        if errors:  # Partial discovery cannot prove access, even if it includes the selected organization.
            raise OperatorAuthenticationError("MSP organization discovery is incomplete")  # No response body.
        if not any(row.get("org_id") == org_id and row.get("source") == "msp" for row in organizations):
            raise OperatorAccessDenied("Organization is not in the MSP grant")  # Refuse before a site read.


def _scalar(value: Any) -> Any:
    """Keep a scalar value, and replace any nested value with None."""
    if value is None or isinstance(value, (str, int, float, bool)):  # Only flat values are returned
        return value  # Keep the scalar
    return None  # Drop nested structures, so no nested Mist data leaves the worker


def _valid_site_fields(rows: list[Any], org_id: str) -> bool:
    """Reject invalid, duplicate, or foreign sites before the output limit."""
    seen: set[str] = set()  # Each site must appear only once
    for row in rows:  # Check the whole source before applying the output limit
        site_id, site_org, name = row.get("id"), row.get("org_id"), row.get("name")  # Read required evidence
        if not isinstance(site_id, str) or not UUID_PATTERN.fullmatch(site_id):  # The site ID must be a UUID
            return False  # No malformed site can enter a selection
        if not isinstance(site_org, str) or site_org.lower() != org_id.lower():  # The site must belong to this org
            return False  # Missing or foreign organization evidence refuses the full list
        if not isinstance(name, str) or not name.strip() or site_id.lower() in seen:  # Name and unique ID required
            return False  # Refuse missing names and duplicate IDs
        seen.add(site_id.lower())  # UUID letter case cannot hide a duplicate
    return True  # Every site has both required text fields


def _valid_list_rows(spec: ReadSpec, rows: list[Any], org_id: str | None) -> bool:
    """Validate all list rows before returning any projected data."""
    if any(not isinstance(row, dict) for row in rows):  # A non-object would lose data during projection
        return False  # Refuse the full list
    if spec == READ_OPERATIONS["org_sites"]:  # Site rows need verified organization scope
        return org_id is not None and _valid_site_fields(rows, org_id)  # Refuse without the requested scope
    return True  # Other list operations retain their existing row validation


def _project(spec: ReadSpec, data: Any, org_id: str | None = None) -> dict[str, Any]:
    """Copy the allowed fields of a Mist result, limit the row count, and check the size."""
    if not spec.is_list:  # One object, such as the self read
        if not isinstance(data, dict):  # Any other shape is refused
            return _refusal("unexpected_shape")  # Do not guess a shape
        rows: Any = {field: _scalar(data.get(field)) for field in spec.fields}  # Copy allowed scalar fields only
        truncated = False  # A single object cannot be truncated
    else:  # A list, such as the site list
        if not isinstance(data, list):  # Any other shape is refused
            return _refusal("unexpected_shape")  # Do not guess a shape
        if not _valid_list_rows(spec, data, org_id):  # Check every source row, including those beyond the output limit
            logger.info("Read refused: a list row has invalid fields")  # Do not log site data
            return _refusal("unexpected_shape")  # Refuse the full list
        rows = [
            {field: _scalar(row.get(field)) for field in spec.fields} for row in data[:MAX_RESULT_ITEMS]
        ]  # Bounded rows, taken from the complete validated list
        truncated = len(data) > MAX_RESULT_ITEMS  # Describes the entire source list, not the page
    reply = {"ok": True, "reason": "read", "data": rows, "truncated": truncated}  # The complete reply
    if len(json.dumps(reply)) > MAX_RESPONSE_BYTES:  # A reply over the bound is refused, not cut mid-value
        return _refusal("result_too_large")  # Refuse the oversized reply
    return reply  # Bounded, projected reply


def serve_lines(worker: OperatorWorker, lines: Iterable[str], write_line: Callable[[str], None]) -> None:
    """Answer one JSON request per line until the worker closes or the input ends."""
    for raw_line in lines:  # Read one request at a time
        if (
            len(raw_line.encode("utf-8")) > MAX_REQUEST_BYTES
        ):  # Refuse an oversized request, in bytes, before parsing it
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
