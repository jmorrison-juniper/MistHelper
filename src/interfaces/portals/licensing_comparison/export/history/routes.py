"""Serve the organization license history page, export, and download routes through the licensing blueprint."""

from __future__ import annotations

import logging
from pathlib import Path

from flask import Response, abort, current_app, jsonify, render_template, request, send_file, url_for

from src.interfaces.portals.licensing_comparison import licensing_comparison_bp
from src.interfaces.portals.licensing_comparison.api import ServiceContext
from src.interfaces.portals.licensing_comparison.export.history.selection import LicenseHistoryError
from src.interfaces.portals.licensing_comparison.export.history.service import (
    MEDIA_TYPES,
    LicenseHistoryFiles,
    LicenseHistoryService,
)
from src.mist.access.api import api_usage_cache

logger = logging.getLogger(__name__)  # Module logger for portal history requests.


def _data_directory() -> Path:
    """Return the configured data directory, or the runtime default when none is set."""
    return Path(current_app.config.get("DATA_DIR", "data"))  # Same directory as the comparison export.


def _service() -> LicenseHistoryService:
    """Build the history service around the shared Mist session and rate-limit cache."""
    context = ServiceContext(
        current_app.config.get("APISESSION"),
        current_app.config.get("ORG_ID"),
        current_app.config.get("ORG_NAME"),
        api_usage_cache.api_usage_cache,
    )  # Same session source as the comparison routes.
    return LicenseHistoryService(context)


@licensing_comparison_bp.get("/license-history")
def history_page() -> tuple[str, int]:
    """Render the organization selector and identify a missing shared session."""
    session_available = current_app.config.get("APISESSION") is not None  # Session check before rendering.
    status = 200 if session_available else 503  # Missing session means the page cannot read Mist.
    logger.debug("Rendering the license history page with session_available=%s.", session_available)
    return render_template("license_history.html", session_available=session_available), status


@licensing_comparison_bp.post("/api/license-history/export")
def export_history() -> tuple[Response, int]:
    """Export the selected organizations in the requested formats from one snapshot."""
    payload = request.get_json(silent=True)  # Parse the JSON body without raising on bad input.
    if not isinstance(payload, dict):  # The body must be an object with the selection fields.
        return jsonify({"error": "The request body must be a JSON object."}), 400
    if current_app.config.get("APISESSION") is None:  # Refuse before any Mist call without a session.
        return jsonify({"error": "The Mist API session is unavailable."}), 503
    logger.info("Starting a license history export from the portal.")  # Before the export.
    try:
        result = _service().export(payload.get("organization_ids"), payload.get("formats"), _data_directory())
    except LicenseHistoryError as error:  # A refusal keeps its status and its generic text.
        logger.warning("Rejected a license history export with HTTP %d.", error.status)
        return jsonify({"error": error.message}), error.status
    except OSError:  # A write problem returns a generic message, not the exception text.
        logger.error("The license history export could not write to the data directory.")
        return jsonify({"error": "The export files could not be written."}), 500
    body = result.as_response()  # Files, counts, and discovery problems.
    for entry in body["files"]:  # Add a download link for each written file.
        entry["url"] = url_for("licensing_comparison.download_history", filename=entry["filename"])
    logger.debug("Returned %d license history files from the portal.", len(body["files"]))  # After the export.
    return jsonify(body), 200


@licensing_comparison_bp.get("/api/license-history/download/<filename>")
def download_history(filename: str) -> Response:
    """Send one generated export file when its name and location pass the guard."""
    path = LicenseHistoryFiles(_data_directory()).resolve_download(filename)  # Pattern and containment check.
    if path is None:  # Any other name or location is not a file that the export created.
        abort(404)
    extension = filename.rsplit(".", 1)[1]  # Format from the generated name, already checked by the pattern.
    logger.info("Sending a license history export file to the portal.")  # Before the send.
    return send_file(path, as_attachment=True, download_name=filename, mimetype=MEDIA_TYPES[extension])
