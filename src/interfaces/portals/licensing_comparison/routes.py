"""Serve licensing comparisons through a blueprint for the existing portal."""

from __future__ import annotations

import logging
from pathlib import Path

from flask import Blueprint, Response, current_app, jsonify, request

from src.interfaces.portals.licensing_comparison.export import ComparisonExportRows, CsvExportService
from src.interfaces.portals.licensing_comparison.export.history import routes as history
from src.interfaces.portals.licensing_comparison.export.history.selection import LicenseHistoryError
from src.interfaces.portals.licensing_comparison.export.operator_access.operator_routes import (
    OperatorPortalRuntime,
    OperatorPortalSetup,
)
from src.interfaces.portals.licensing_comparison.service import LicensingComparisonService

logger = logging.getLogger(__name__)

licensing_comparison_bp = Blueprint(
    "licensing_comparison",
    __package__,  # Keep the original package root for templates and static files.
    template_folder="templates",
    static_folder="static",
    static_url_path="/licensing-comparison/static",
)


def _service() -> LicensingComparisonService:
    """Build the service from the shared Mist session and rate-limit cache."""
    return LicensingComparisonService(history.shared_context())  # Use the active request, not a cached login.


@licensing_comparison_bp.get("/license-comparison")
def comparison_page() -> tuple[str, int]:
    """Render the dashboard with an explicit browser or shared account source."""
    return OperatorPortalRuntime.current().page("licensing_comparison.html")


@licensing_comparison_bp.get("/api/license-comparison/organizations")
def organizations() -> tuple[Response, int]:
    """Select the account source before reading any shared credentials."""
    runtime = OperatorPortalRuntime.current()
    if runtime.bridge is not None:
        body, status = runtime.bridge.discover(runtime.token())
        return jsonify(body), status
    choices, errors = _service().discover_organizations()
    session_missing = current_app.config.get("APISESSION") is None
    status = 503 if session_missing else 502 if errors and not choices else 200
    logger.debug("Returned %d organization choices with %d discovery errors.", len(choices), len(errors))
    return jsonify({"organizations": choices, "errors": [error.as_dict() for error in errors]}), status


@licensing_comparison_bp.post("/api/license-comparison")
def compare_organizations() -> tuple[Response, int]:
    """Compare authorized Mist organizations and validated manual rows."""
    payload = request.get_json(silent=True)
    runtime = OperatorPortalRuntime.current()
    if runtime.bridge is not None:
        body, status = runtime.bridge.compare(runtime.token(), payload)
        return jsonify(body), status
    if not isinstance(payload, dict):
        return jsonify({"error": "The request body must be a JSON object."}), 400
    result, error, status = _service().compare(
        payload.get("organization_ids"),
        payload.get("manual_rows", []),
        payload.get("purchased_amounts", {}),
    )
    if error:
        logger.warning("Rejected licensing comparison with HTTP %d: %s", status, error)
        return jsonify({"error": error}), status
    return jsonify(result), status


@licensing_comparison_bp.post("/api/license-comparison/export")
def export_comparison() -> Response | tuple[Response, int]:
    """Write comparison rows inside the selected account's output directory."""
    runtime = OperatorPortalRuntime.current()
    directory = (
        runtime.bridge.service.export_directory(runtime.token())
        if runtime.bridge is not None
        else Path(current_app.config.get("DATA_DIR", "data"))
    )
    if directory is None:
        return jsonify({"reason": "session_not_found"}), 401
    payload = request.get_json(silent=True)
    rows, error = ComparisonExportRows.build(payload)
    if error:
        return jsonify({"error": error}), 400
    response, error = CsvExportService(directory).write(rows)
    if error:
        return jsonify({"error": error}), 500
    if response is None:
        logger.error("The CSV export completed without a download response.")
        return jsonify({"error": "The CSV export failed. Try again."}), 500
    return response


# Register history here so its views can load without importing a partially initialized blueprint.
licensing_comparison_bp.get("/license-history")(history.history_page)
licensing_comparison_bp.post("/api/license-history/export")(history.export_history)
licensing_comparison_bp.get("/api/license-history/download/<filename>")(history.download_history)
licensing_comparison_bp.record_once(OperatorPortalSetup.register)
licensing_comparison_bp.after_request(OperatorPortalSetup.no_store)
licensing_comparison_bp.register_error_handler(LicenseHistoryError, OperatorPortalSetup.refused)
