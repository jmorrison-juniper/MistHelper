"""Operations routes for the MistHelper web portal.

Handles operation listing, execution, status tracking,
and SSE event streaming for real-time progress updates.
"""

import json
import logging
import os
import threading
import time
from collections.abc import Iterable
from typing import Any

from flask import (
    Blueprint,
    Response,
    current_app,
    jsonify,
    render_template,
    request,
)

from web_portal.routes.campus_clone import campus_clone_bp
from web_portal.routes.firmware_policy import firmware_policy_bp  # Keep destructive policy execution isolated.
from web_portal.routes.site_filtering import EmptySiteFilter  # Issue #3915: one shared filter.

# Module-level logger so every helper identifies its source file in log output.
logger = logging.getLogger(__name__)

# Seconds one event stream may hold a worker thread before it closes itself.
# Gunicorn runs a fixed thread pool, and one open stream holds one thread for
# its whole life. Without this cap, a few forgotten browser tabs take every
# thread and the portal stops answering. The browser EventSource client
# reconnects on its own, so a closed stream costs the operator nothing.
DEFAULT_STREAM_MAX_SECONDS = 300.0

# Seconds the poll waits for one event before it writes a heartbeat.
STREAM_POLL_TIMEOUT_SECONDS = 5

# Only initialization holds this lock. Operation execution and streams remain independent.
_EXECUTOR_INIT_LOCK = threading.Lock()


def _stream_max_seconds() -> float:
    """Read the stream lifetime cap from the environment."""
    raw = os.environ.get("PORTAL_STREAM_MAX_SECONDS")  # Operator override for a slow site.
    if raw is None:
        return DEFAULT_STREAM_MAX_SECONDS  # No override, so use the shipped default.
    try:
        parsed = float(raw)  # Accept a fractional value, so a test can use a short cap.
    except ValueError:
        # Name the bad value, so the operator can correct the environment file.
        logger.warning("PORTAL_STREAM_MAX_SECONDS is not a number: %r. Using %.0fs.", raw, DEFAULT_STREAM_MAX_SECONDS)
        return DEFAULT_STREAM_MAX_SECONDS
    if parsed <= 0:
        # A zero or negative cap would close every stream at once, so refuse it.
        logger.warning("PORTAL_STREAM_MAX_SECONDS must be above zero. Using %.0fs.", DEFAULT_STREAM_MAX_SECONDS)
        return DEFAULT_STREAM_MAX_SECONDS
    return parsed


# Reasons a pick list came back empty. An empty control with no explanation
# made an operator think the portal had stalled, so every empty list now
# carries one of these. Issue #3163.
NO_SESSION_REASON = "The portal holds no Mist API session. Check the API token in the environment file."
NO_ORG_REASON = "The portal holds no organization identifier. Set MIST_ORG_ID in the environment file."
NO_SITE_REASON = "No site was chosen, so the portal cannot list this data."
NO_ROWS_REASON = "The Mist API answered with no rows for this request."
API_ERROR_REASON = "The portal could not reach the Mist API. Try again."
ALL_SITES_EMPTY_REASON = "Every site holds no hardware. Add show_empty=1 to list them."
NO_MSP_SCOPE_REASON = "This account has no MSP scope."


class PickList(list):
    """A list of pick list rows that also knows why it holds no row.

    The selector endpoints used to answer with an empty list and no reason.
    An operator then read a blank control as a stalled portal. This type
    stays a plain list for every reader that counts rows or sorts them, and
    it carries the reason for the route that must explain the blank control.
    Issue #3163.
    """

    def __init__(self, items=(), reason: str | None = None) -> None:
        """Store the rows and the reason the list may be empty."""
        super().__init__(items)  # Keep list behavior, so every existing caller still works.
        self.reason = reason  # Hold the explanation for the route that renders the control.

    @classmethod
    def failure_for_response(cls, response: object, operation: str, target: str) -> PickList | None:
        """Return a failed picker when the SDK response has no usable HTTP 2xx status."""
        status = getattr(response, "status_code", None)  # Read status before any response data can look successful.
        if type(status) is int and 200 <= status < 300:  # Accept only a final integer HTTP 2xx answer.
            logger.debug(
                "Mist API pick-list read succeeded for %s target %s with status %d", operation, target, status
            )  # Record the usable response after the external request.
            return None  # Let the caller read rows, including an ordinary valid empty result.
        logger.error(
            "Failed Mist API pick-list read for %s target %s with status %r", operation, target, status
        )  # Name the safe operation context without a token or response body.
        return cls(reason=API_ERROR_REASON)  # Mark the empty list as a failed read that the operator can retry.


operations_bp = Blueprint("operations", __name__)
operations_bp.register_blueprint(campus_clone_bp)  # The preview must not use the generic operation executor.
operations_bp.register_blueprint(firmware_policy_bp)  # Reuse portal CSRF and address access controls.
MSP_LICENSE_HISTORY_MENU = "238"  # Menu whose organization history workflow has its own page.
MSP_LICENSE_HISTORY_URL = "/license-history"  # Page that serves the organization selector and export.


@operations_bp.route("/operations")
def operations_page():
    """Render the operations menu page."""
    return render_template("operations.html")


@operations_bp.route("/api/operations/list")
def list_operations():
    """List safe operations and dedicated settings workflows without widening the run gate."""
    menu_actions = current_app.config.get("MENU_ACTIONS", {})
    executor = _get_executor()
    categories = executor.build_category_list(menu_actions)
    categories.append(
        {
            "name": "Firmware Policies & Recovery",
            "operations": [
                {
                    "menu_number": "305",
                    "description": "Organization auto-upgrade policy",
                    "category": "settings_workflow",
                },
                {
                    "menu_number": "306",
                    "description": "Restore firmware policies from private backups",
                    "category": "settings_workflow",
                },
            ],
        }
    )
    categories.sort(key=lambda category: category["name"])
    total = sum(len(cat["operations"]) for cat in categories)
    return jsonify({"categories": categories, "total_count": total})


@operations_bp.route("/api/operations/run", methods=["POST"])
def run_operation():
    """Start an operation execution in a background thread."""
    data = request.get_json(silent=True) or {}
    menu_number = str(data.get("menu_number", ""))
    if menu_number == MSP_LICENSE_HISTORY_MENU:  # Generic prompts cannot drive the selector, so refuse them.
        logger.info("Refused a generic run of menu 238 and named the license history page.")  # Log the refusal.
        return (
            jsonify(
                {
                    "error": "Menu 238 uses the organization license history page. Open /license-history instead.",
                    "workflow_url": MSP_LICENSE_HISTORY_URL,
                }
            ),
            400,
        )
    parameters = data.get("parameters", {})
    input_answers = parameters.get("input_answers", [])
    if input_answers:
        parameters["input_answers"] = input_answers
    executor = _get_executor()
    result = executor.start_operation(menu_number, parameters)
    if "error" in result:
        # Only a second run of the same operation is a conflict. Every other
        # refusal is a bad request, which covers an unknown menu number and an
        # operation whose safety category keeps it off the portal.
        status = 409 if "already running" in result["error"].lower() else 400
        return jsonify(result), status
    return jsonify(result), 202


@operations_bp.route("/api/operations/status/<run_id>")
def operation_status(run_id):
    """Get current status of a specific operation run."""
    executor = _get_executor()
    status = executor.get_run_status(run_id)
    if status is None:
        return jsonify({"error": "Run not found"}), 404
    return jsonify(status)


@operations_bp.route("/api/operations/active")
def active_operations():
    """List all currently running operations."""
    executor = _get_executor()
    active = executor.get_active_runs()
    return jsonify({"active": active})


@operations_bp.route("/api/operations/stop/<run_id>", methods=["POST"])
def stop_operation(run_id):
    """Request graceful stop of a running operation."""
    executor = _get_executor()
    result = executor.stop_operation(run_id)
    if "error" in result:
        return jsonify(result), 404
    return jsonify(result)


@operations_bp.route("/api/operations/stream")
def operation_stream():
    """SSE endpoint for real-time operation progress events.

    Handles the race condition where fast operations complete before the
    SSE subscriber connects by checking run status on initial connect
    and on each heartbeat timeout.

    The stream closes itself after a fixed time. One stream holds one worker
    thread, so an unbounded stream lets a few browser tabs take the whole
    pool. The browser reconnects on its own after the close.
    """
    run_id = request.args.get("run_id")
    event_bus = current_app.config.get("EVENT_BUS")
    executor = _get_executor()  # Build the executor if no earlier request built it, matching the other routes.
    if event_bus is None:
        return jsonify({"error": "Event bus not available"}), 503
    if executor.get_run_status(run_id) is None:
        # An unknown run never sends an event, so the stream would heartbeat
        # forever and hold a thread for nothing. Refuse it instead.
        logger.warning("Refused an event stream for the unknown run %r.", run_id)
        return jsonify({"error": "Unknown run_id"}), 404

    max_seconds = _stream_max_seconds()  # Read the cap once, so the whole stream uses one value.

    def generate():
        subscriber_id = event_bus.subscribe(run_id)
        deadline = time.monotonic() + max_seconds  # Fix the close time before the first poll.
        try:
            # Check if operation already completed before SSE connected
            replay = _build_replay(executor, run_id)
            if replay:
                yield from replay
                return

            while True:
                if time.monotonic() >= deadline:
                    # Report the close, so a reader can tell it apart from a crash.
                    logger.info("Closing the event stream for run %s after %.0fs.", run_id, max_seconds)
                    yield _format_sse("stream_timeout", {"run_id": run_id})
                    break
                event = event_bus.poll(subscriber_id, timeout=STREAM_POLL_TIMEOUT_SECONDS)
                if event is None:
                    # Check if operation completed while waiting
                    replay = _build_replay(executor, run_id)
                    if replay:
                        yield from replay
                        break
                    yield _format_sse("heartbeat", {"timestamp": ""})
                    continue
                yield _format_sse(event["type"], event["data"])
                if event["type"] in ("complete", "error_event"):
                    break
        finally:
            event_bus.unsubscribe(subscriber_id)

    return Response(
        generate(),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@operations_bp.route("/api/operations/parameters/<menu_number>")
def operation_parameters(menu_number):
    """Get required parameters for an operation."""
    executor = _get_executor()
    params = executor.get_operation_parameters(menu_number)
    if params is None:
        return jsonify({"error": "Operation not found"}), 404
    return jsonify(params)


@operations_bp.route("/api/operations/sites")
def list_sites():
    """Return org sites for site selector dropdowns."""
    apisession = current_app.config.get("APISESSION")  # The portal holds one Mist session.
    org_id = current_app.config.get("ORG_ID")  # The portal serves one organization.
    show_empty = EmptySiteFilter.read_show_empty(request.args.get("show_empty"))  # Issue #3840: read the override.
    logger.info("Listing sites for org %s with show_empty=%s", org_id, show_empty)  # Log before the read.
    sites = _fetch_org_sites(apisession, org_id, show_empty)  # Read the sites, then drop the empty ones.
    payload = _pick_list_payload("sites", sites)  # Build the standard pick list body.
    hidden = getattr(sites, "empty_hidden", 0)  # Read the count of the sites that the filter removed.
    payload["empty_sites_hidden"] = hidden  # State the hidden count, so the page can explain it.
    logger.debug("Listed %d sites and hid %d", len(sites), payload["empty_sites_hidden"])  # Log after the read.
    return jsonify(payload)


@operations_bp.route("/api/operations/sites/<site_id>/devices")
def list_site_devices(site_id):
    """Return devices at a site, filtered by type."""
    device_type = request.args.get("type", "all")
    apisession = current_app.config.get("APISESSION")
    devices = _fetch_site_devices(apisession, site_id, device_type)
    payload = _pick_list_payload("devices", devices)
    payload["site_id"] = site_id  # Echo the site, so the page can prove which request answered.
    return jsonify(payload)


@operations_bp.route("/api/operations/sites/<site_id>/clients")
def list_site_clients(site_id):
    """Return clients at a site (wireless + wired merged)."""
    apisession = current_app.config.get("APISESSION")
    clients = _fetch_site_clients(apisession, site_id)
    payload = _pick_list_payload("clients", clients)
    payload["site_id"] = site_id  # Echo the site, so the page can prove which request answered.
    return jsonify(payload)


@operations_bp.route("/api/operations/msps")
def list_msps():
    """Return MSP grants from the authenticated Mist session."""
    apisession = current_app.config.get("APISESSION")  # The portal holds one Mist session.
    logger.info("Listing permitted MSP grants")  # Log before the external read.
    msps = _fetch_msp_grants(apisession)  # Read only the grants the session permits.
    payload = _pick_list_payload("msps", msps)  # Match the existing selector response shape.
    logger.debug("Listed %d permitted MSP grants", len(msps))  # Log after the transform.
    return jsonify(payload)


def _get_executor():
    """Retrieve or create the OperationExecutor singleton."""
    executor = current_app.config.get("OPERATION_EXECUTOR")
    if executor is None:
        with _EXECUTOR_INIT_LOCK:
            # A different request may have initialized this application while we waited.
            executor = current_app.config.get("OPERATION_EXECUTOR")
            if executor is None:
                from web_portal.services.operation import OperationExecutor

                executor = OperationExecutor(
                    menu_actions=current_app.config.get("MENU_ACTIONS", {}),
                    apisession=current_app.config.get("APISESSION"),
                    org_id=current_app.config.get("ORG_ID"),
                    event_bus=current_app.config.get("EVENT_BUS"),
                )
                current_app.config["OPERATION_EXECUTOR"] = executor
    return executor


def _build_replay(executor: Any, run_id: str) -> list[str] | None:
    """Build replay events if the operation already finished.

    Returns a list of SSE-formatted strings (log lines + final event)
    if the run is terminal, or None if still in progress.
    """
    if not run_id or not executor:  # A replay requires both the run and its executor.
        return None  # Do not query incomplete replay requests.
    status = executor.get_run_status(run_id)  # Read the existing terminal state.
    if not status or status["status"] not in ("completed", "failed"):  # Ignore absent and active runs.
        return None  # The live stream remains responsible for active runs.
    events = _build_replay_log_events(run_id, status)  # Restore both kinds of saved log messages.
    events.append(_build_replay_terminal_event(run_id, status))  # Finish with the saved terminal event.
    return events  # Preserve the log-first replay order.


def _build_replay_log_events(run_id: str, status: dict[str, Any]) -> list[str]:
    """Build the saved standard and debug log events for one completed run."""
    log_events = _build_replay_messages(run_id, status.get("log_messages"), "log", "info")  # Restore standard logs.
    debug_events = _build_replay_messages(
        run_id, status.get("debug_messages"), "debug_log", "debug"
    )  # Restore debug logs.
    return log_events + debug_events  # Keep standard logs before debug logs.


def _build_replay_messages(
    run_id: str, messages: Iterable[Any] | None, event_type: str, default_level: str
) -> list[str]:
    """Format saved messages as replay events with the same default level as live messages."""
    events = []  # Collect each saved message in its original order.
    for entry in messages or []:  # Empty or missing message collections produce no event.
        message = entry.get("message", entry) if isinstance(entry, dict) else entry  # Keep legacy string entries.
        level = (
            entry.get("level", default_level) if isinstance(entry, dict) else default_level
        )  # Preserve level defaults.
        events.append(
            _format_sse(event_type, {"run_id": run_id, "message": message, "level": level})
        )  # Match SSE shape.
    return events  # Return each formatted message event.


def _build_replay_terminal_event(run_id: str, status: dict[str, Any]) -> str:
    """Select the completion or failure event for a terminal operation run."""
    if status["status"] == "completed":  # Completed runs retain their output and success message.
        return _build_replay_completion_event(run_id, status)  # Preserve the completion event shape.
    return _build_replay_failure_event(run_id, status)  # All other terminal runs retain the failure event.


def _build_replay_completion_event(run_id: str, status: dict[str, Any]) -> str:
    """Format the saved completion result for a replaying browser."""
    return _format_sse(
        "complete",
        {
            "run_id": run_id,
            "status": "completed",
            "message": status.get("completion_message") or "Operation completed",  # Preserve no-output reason.
            "output_files": status.get("output_files", []),
            "duration_seconds": _calc_duration(status),
        },
    )  # Preserve the completion payload fields.


def _build_replay_failure_event(run_id: str, status: dict[str, Any]) -> str:
    """Format the saved failure result for a replaying browser."""
    return _format_sse(
        "error_event",
        {
            "run_id": run_id,
            "status": "failed",
            "message": status.get("error_message", "Operation failed"),
            "duration_seconds": _calc_duration(status),
        },
    )  # Preserve the failure payload fields.


def _calc_duration(status: dict[str, Any]) -> float:
    """Calculate operation duration from started/completed timestamps."""
    started = status.get("started_at") or 0
    completed = status.get("completed_at") or 0
    if started and completed:
        return round(completed - started, 1)
    return 0


def _format_sse(event_type: str, data: dict[str, Any]) -> str:
    """Format a dict as an SSE event string."""
    payload = json.dumps(data)
    return f"event: {event_type}\ndata: {payload}\n\n"


def display_label(entry: dict, fields: tuple[str, ...]) -> str:
    """Return the text the dropdown shows for one entry.

    Why:
        A sort must order the list by the text the operator reads. Sorting by a
        hidden field would leave the visible list in no order at all, which is
        the defect this helper repairs.

    Args:
        entry: One dropdown row.
        fields: The label fields, in the order the page prefers them.

    Returns:
        The first field that holds text, or an empty string.
    """
    for field in fields:  # The page shows the first of these that carries text.
        value = str(entry.get(field) or "").strip()
        if value:
            return value
    return ""


def sort_by_name(entries: list, fields: tuple[str, ...] = ("name",)) -> list:
    """Return dropdown entries in the order of the label the page shows.

    Why:
        The Mist API returns a site, a device, and a client in its own order,
        and that order is neither the name order nor stable between calls. An
        engineer who looks for one site then reads the whole list. Issue #3083
        records the defect.

    Warning: the label fields must match the fields that
    ``web_portal/static/js/operations.js`` renders. A client carries its name in
    ``hostname`` and not in ``name``, so a sort that read ``name`` alone would
    treat every client as unnamed and change nothing.

    Rules:
        The order ignores letter case, so ``alpha`` and ``Alpha`` sit together.
        An entry with no label sorts last, because a blank row must never hide a
        named one at the top of the list. An unlabelled entry stays in the list,
        because it carries an identifier that an operator may still need.

    Args:
        entries: The dropdown rows.
        fields: The label fields, in the order the page prefers them.

    Returns:
        A new list in label order.
    """
    return sorted(
        entries,
        key=lambda entry: (not display_label(entry, fields), display_label(entry, fields).casefold()),
    )


# WHY: the page renders `device.name || device.mac`, so the sort reads both.
DEVICE_LABEL_FIELDS = ("name", "mac")

# WHY: the page renders the client hostname and falls back to the MAC address.
CLIENT_LABEL_FIELDS = ("hostname", "mac")


def _pick_list_payload(key: str, items: PickList) -> dict:
    """Return the JSON body for one pick list, naming the reason it is empty."""
    payload = {key: list(items), "total_count": len(items)}  # The page reads the count to size the control.
    if not items:
        # An empty control with no reason made an operator think the portal
        # had stalled. Name the cause, so the page can show it. Issue #3163.
        payload["reason"] = items.reason or NO_ROWS_REASON
    return payload


def _build_site_row(site: dict) -> dict:
    """Return the five fields that the site picker shows for one site."""
    return {
        "id": site.get("id", ""),  # The picker posts this identifier back to the portal.
        "name": site.get("name", ""),  # The operator reads the name, not the identifier.
        "address": site.get("address", ""),  # The address separates two sites with one name.
        "country_code": site.get("country_code", ""),  # The country helps a global operator.
        "timezone": site.get("timezone", ""),  # The time zone explains an odd event time.
    }


def _fetch_org_sites(apisession, org_id: str, show_empty: bool = False) -> PickList:
    """Fetch organization sites from Mist API, hiding the sites that hold no hardware."""
    if not apisession:
        # Name the missing piece, so an operator does not read an empty list as a stall.
        logger.warning("Cannot list the sites, because the portal holds no Mist API session.")
        return PickList(reason=NO_SESSION_REASON)
    if not org_id:
        logger.warning("Cannot list the sites, because the portal holds no organization identifier.")
        return PickList(reason=NO_ORG_REASON)
    try:
        import mistapi

        logger.info("Reading Mist API sites for org %s", org_id)  # Log before the external read.
        response = mistapi.api.v1.orgs.sites.listOrgSites(apisession, org_id)
        failure = PickList.failure_for_response(response, "listOrgSites", org_id)  # Validate before data extraction.
        if failure is not None:  # A missing or refused response cannot become a valid empty organization.
            return failure  # Return the explicit retry reason without reading response data.
        sites = response.data if hasattr(response, "data") else []
        rows = sort_by_name([_build_site_row(site) for site in sites])  # Issue #3083: list by name.
        logger.debug("Prepared %d Mist API site rows for org %s", len(rows), org_id)  # Log the transform result.
        site_filter = EmptySiteFilter(apisession, org_id)  # Issue #3915: use the shared filter.
        kept, hidden = site_filter.apply(rows, show_empty)  # Issue #3840: hide a proven empty site.
        picks = PickList(kept, reason=ALL_SITES_EMPTY_REASON if hidden and not kept else None)
        picks.empty_hidden = hidden  # Carry the hidden count, so the route can state it.
        return picks
    except Exception as error:  # Keep the site selector usable when the Mist API request fails.
        # Use logger.exception() so the full traceback appears at ERROR level.
        # Name the org ID so the operator can find the failing request in logs.
        logger.exception(
            "Failed to list sites for org %s with %s: %s", org_id, type(error).__name__, error
        )  # Log the exception class and text for issue triage.
        # Return an empty list because the route reads len() directly and cannot
        # handle a non-list. The log record above makes the failure visible.
        return PickList(reason=API_ERROR_REASON)


def _fetch_msp_grants(apisession: Any) -> PickList:
    """Fetch permitted MSP grants from the authenticated user's self response."""
    if not apisession:
        logger.warning("Cannot list MSP grants, because the portal holds no Mist API session.")
        return PickList(reason=NO_SESSION_REASON)
    try:
        import mistapi

        response = mistapi.api.v1.self.self.getSelf(apisession)
        status = getattr(response, "status_code", None)
        if type(status) is not int or not 200 <= status < 300:
            logger.error("Failed Mist API MSP grant read with status %r", status)
            return PickList(reason=f"The Mist API returned status {status} while reading MSP access.")
        user_data = getattr(response, "data", None)
        privileges = user_data.get("privileges", []) if isinstance(user_data, dict) else []
        rows = _build_msp_grant_rows(privileges)
        picks = PickList(sort_by_name(rows), reason=NO_MSP_SCOPE_REASON if not rows else None)
        logger.debug("Prepared %d permitted MSP rows", len(picks))
        return picks
    except Exception as error:
        logger.exception("Failed to list permitted MSP grants with %s: %s", type(error).__name__, error)
        return PickList(reason=API_ERROR_REASON)


def _build_msp_grant_rows(privileges: Iterable[Any]) -> list[dict[str, Any]]:
    """Keep only valid MSP grants and use the same name fallback for each row."""
    rows = []  # Store only grant records with a usable MSP identifier.
    for privilege in privileges:  # Read each privilege once to preserve API order before sorting.
        if not isinstance(privilege, dict):  # Ignore entries that cannot hold grant fields.
            continue  # Malformed entries were ignored by the former comprehension.
        msp_id = privilege.get("msp_id")  # Read the natural key once for validation and row creation.
        if not isinstance(msp_id, str) or not msp_id:  # Reject a missing or invalid natural key.
            continue  # The selector cannot submit a grant without its identifier.
        rows.append(
            {
                "id": msp_id,
                "name": privilege.get("msp_name") or privilege.get("name") or msp_id,
            }
        )  # Preserve the existing display-name preference.
    return rows  # Return the valid grants for the stable name sort.


def _fetch_site_devices(apisession, site_id: str, device_type: str) -> PickList:
    """Fetch devices for a site from Mist API."""
    if not apisession:
        # Name the missing piece, so an operator does not read an empty list as a stall.
        logger.warning("Cannot list the devices, because the portal holds no Mist API session.")
        return PickList(reason=NO_SESSION_REASON)
    if not site_id:
        logger.warning("Cannot list the devices, because no site was chosen.")
        return PickList(reason=NO_SITE_REASON)
    try:
        import mistapi

        kwargs = {"site_id": site_id}
        if device_type and device_type != "all":
            kwargs["type"] = device_type
        else:
            kwargs["type"] = "all"
        logger.info("Reading Mist API devices for site %s", site_id)  # Log before the external read.
        response = mistapi.api.v1.sites.devices.listSiteDevices(apisession, **kwargs)
        failure = PickList.failure_for_response(response, "listSiteDevices", site_id)  # Validate before data access.
        if failure is not None:  # A missing or refused response cannot look like a site with no devices.
            return failure  # Return the explicit retry reason without reading response data.
        devices = response.data if hasattr(response, "data") else []
        picks = PickList(
            sort_by_name(
                [
                    {
                        "id": device.get("id", ""),
                        "mac": device.get("mac", ""),
                        "name": device.get("name", ""),
                        "model": device.get("model", ""),
                        "type": device.get("type", ""),
                        "status": device.get("status", ""),
                    }
                    for device in devices
                ],
                DEVICE_LABEL_FIELDS,
            )
        )
        logger.debug("Prepared %d Mist API device rows for site %s", len(picks), site_id)  # Log the transform result.
        return picks  # Return sorted device rows for the dropdown.
    except Exception as error:  # Keep the device selector usable when the Mist API request fails.
        # Use logger.exception() so the full traceback appears at ERROR level.
        # Name the site ID and device type so the operator can trace the request.
        logger.exception(
            "Failed to list devices for site %s type %s with %s: %s", site_id, device_type, type(error).__name__, error
        )  # Log the exception class and text for issue triage.
        # Return an empty list because the route reads len() directly on this result.
        return PickList(reason=API_ERROR_REASON)


def _fetch_site_clients(apisession, site_id: str) -> PickList:
    """Fetch wireless and wired clients for a site."""
    if not apisession:
        # Name the missing piece, so an operator does not read an empty list as a stall.
        logger.warning("Cannot list the clients, because the portal holds no Mist API session.")
        return PickList(reason=NO_SESSION_REASON)
    if not site_id:
        logger.warning("Cannot list the clients, because no site was chosen.")
        return PickList(reason=NO_SITE_REASON)
    try:
        import mistapi

        wireless = _fetch_wireless_clients(mistapi, apisession, site_id)
        wired = _fetch_wired_clients(mistapi, apisession, site_id)
        # Issue #3083: a plain concatenation put every wireless client before
        # every wired one, whatever its name. One sort interleaves both types.
        # A client carries its name in `hostname`, so the sort must read that.
        merged = sort_by_name(list(wireless) + list(wired), CLIENT_LABEL_FIELDS)
        if merged:
            return PickList(merged)  # At least one source answered, so the control has rows.
        # Both sources came back empty. Issue #3163: report a failed source as a
        # failure, never as "no rows". A caught failure in both helpers used to
        # reach the operator as an empty control with a misleading reason.
        failure = wireless.reason or wired.reason
        return PickList(reason=failure) if failure else PickList()
    except Exception as client_error:
        # This was a debug record on the root logger, so an operator never saw
        # the cause of an empty client list. Report it at ERROR. Issue #3163.
        logger.exception(
            "Failed to list clients for site %s with %s: %s", site_id, type(client_error).__name__, client_error
        )
        return PickList(reason=API_ERROR_REASON)


def _fetch_wireless_clients(mistapi, apisession, site_id: str) -> PickList:
    """Fetch wireless clients for a site."""
    try:
        logger.info("Reading Mist API wireless clients for site %s", site_id)  # Log before the external read.
        response = mistapi.api.v1.sites.clients.searchSiteWirelessClients(apisession, site_id)
        failure = PickList.failure_for_response(
            response, "searchSiteWirelessClients", site_id
        )  # Validate before client data access.
        if failure is not None:  # A missing or refused response cannot look like no wireless clients.
            return failure  # Preserve the failed source for the client merger.
        raw = response.data if hasattr(response, "data") else []
        results = raw.get("results", []) if isinstance(raw, dict) else raw
        picks = PickList(
            {
                "mac": client.get("mac", ""),
                "hostname": client.get("hostname", ""),
                "ip": client.get("ip", ""),
                "type": "wireless",
                "ssid": client.get("ssid", ""),
                "ap_name": (
                    client.get("ap", [None])[0] if isinstance(client.get("ap"), list) else client.get("ap_name", "")
                ),
            }
            for client in results
        )
        logger.debug("Prepared %d wireless client rows for site %s", len(picks), site_id)  # Log the transform result.
        return picks  # Return the validated and transformed wireless client rows.
    except Exception as error:  # Keep the client list usable when the wireless query fails.
        # Use logger.exception() so the full traceback appears at ERROR level.
        # Name the site ID so the operator can cross-reference with the Mist portal.
        logger.exception(
            "Failed to list wireless clients for site %s with %s: %s", site_id, type(error).__name__, error
        )  # Log the exception class and text for issue triage.
        # Carry the reason, so the caller can tell a failure from a true zero count.
        return PickList(reason=API_ERROR_REASON)


def _fetch_wired_clients(mistapi, apisession, site_id: str) -> PickList:
    """Fetch wired clients for a site."""
    try:
        # Issue #3233: this call named `mistapi.api.v1.sites.clients`, which holds
        # no wired search in mistapi 0.64.0. The call raised AttributeError, so
        # every client pick list lost its wired half, and a site with only wired
        # clients offered an empty list. The function lives in `wired_clients`.
        logger.info("Reading Mist API wired clients for site %s", site_id)  # Log before the external read.
        response = mistapi.api.v1.sites.wired_clients.searchSiteWiredClients(apisession, site_id)
        failure = PickList.failure_for_response(
            response, "searchSiteWiredClients", site_id
        )  # Validate before client data access.
        if failure is not None:  # A missing or refused response cannot look like no wired clients.
            return failure  # Preserve the failed source for the client merger.
        raw = response.data if hasattr(response, "data") else []
        results = raw.get("results", []) if isinstance(raw, dict) else raw
        picks = PickList(
            {
                "mac": client.get("mac", ""),
                "hostname": client.get("hostname", ""),
                "ip": client.get("ip", ""),
                "type": "wired",
                "ssid": "",
                "ap_name": "",
            }
            for client in results
        )
        logger.debug("Prepared %d wired client rows for site %s", len(picks), site_id)  # Log the transform result.
        return picks  # Return the validated and transformed wired client rows.
    except Exception as error:  # Keep the client list usable when the wired query fails.
        # Use logger.exception() so the full traceback appears at ERROR level.
        # Name the site ID so the operator knows which site's wired query failed.
        logger.exception(
            "Failed to list wired clients for site %s with %s: %s", site_id, type(error).__name__, error
        )  # Log the exception class and text for issue triage.
        # Carry the reason, so the caller can tell a failure from a true zero count.
        return PickList(reason=API_ERROR_REASON)
