"""Run the three fixed licensing commands for a verified operator worker.

The commands reuse the existing licensing services inside the worker process, so each Mist
call goes through the worker's own SDK client. A caller names only a command from the fixed
table, never a URL or a method. Export files go only to the directory that the trusted
constructor receives. The reply carries file metadata, never a file path.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from src.interfaces.portals.licensing_comparison.api import ServiceContext
from src.interfaces.portals.licensing_comparison.export.history.selection import (
    LicenseHistoryError,
    OrganizationSelector,
)
from src.interfaces.portals.licensing_comparison.export.history.service import (
    LicenseHistoryFiles,
    LicenseHistoryService,
    SnapshotFactory,
)
from src.interfaces.portals.licensing_comparison.service import LicensingComparisonService

logger = logging.getLogger(__name__)  # Module logger, named after this file

LICENSING_COMMAND_DEADLINES: dict[str, float] = {  # Seconds allowed for each command, measured in the worker
    "organizations": 60.0,  # Discovery of every organization the operator can read
    "comparison": 120.0,  # Comparison of the selected organizations and manual rows
    "history_export": 900.0,  # Complete history export of the selected organizations
}


def _discovery_error(outcome: Any) -> dict[str, Any]:
    """Keep the operation, the status, and the generic error from one discovery outcome."""
    return {"operation": outcome.operation, "status_code": outcome.status_code, "error": outcome.error}  # No data


class LicensingCommands:
    """Route one licensing command to its existing service and shape a bounded reply."""

    def __init__(self, api_session: Any, export_directory: Path | None) -> None:
        """Bind the commands to one SDK client and to the directory that receives exports."""
        self._context = ServiceContext(
            api_session=api_session,  # The worker's own authenticated client
            organization_id=None,  # Discovery and exports name their organizations in the payload
            organization_name=None,  # No organization is bound to this worker
            api_usage_cache={},  # A fresh pacing cache for this worker
        )
        self._export_directory = export_directory  # Trusted directory from the parent, or None

    def run(self, command: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Run one fixed command and return its reply. Service refusals become fixed reasons."""
        logger.info("Running licensing command %s", command)  # Log the command name only
        if command == "organizations":  # Discovery takes no payload
            return self._organizations()  # Route to discovery
        if command == "comparison":  # Comparison takes the selected IDs and manual rows
            return self._comparison(payload)  # Route to comparison
        return self._history_export(payload)  # The only remaining allowed command

    def _organizations(self) -> dict[str, Any]:
        """Return every organization that discovery reports for this session."""
        organizations, errors = LicensingComparisonService(self._context).discover_organizations()  # Read-only
        logger.debug("Discovery returned %d organizations", len(organizations))  # Count only
        reply = {  # Complete snapshot, with no cap on the count
            "ok": True,
            "reason": "organizations",
            "organizations": organizations,
            "discovery_errors": [_discovery_error(outcome) for outcome in errors],
        }
        return reply  # The worker checks the reply size

    def _comparison(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Run the comparison service and return its result or its fixed error."""
        result, error, status = LicensingComparisonService(self._context).compare(
            payload.get("organization_ids"),  # Selected IDs, validated by the service
            payload.get("manual_rows"),  # Manual rows, validated by the service
            payload.get("purchased_amounts"),  # Purchased amounts, validated by the service
        )
        if error is not None:  # The service refused the request
            return {"ok": False, "reason": "comparison_refused", "status": status, "error": error}  # Its message
        return {"ok": True, "reason": "comparison", "status": status, "result": result}  # Full result

    def _history_export(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Export the selected organizations, and write files only when every organization read is complete."""
        if self._export_directory is None:  # Exports need a trusted directory
            return {"ok": False, "reason": "export_not_configured"}  # Refuse before any Mist call
        try:  # A service refusal carries an HTTP status and a message
            return self._write_complete_export(payload, self._export_directory)
        except LicenseHistoryError as error:  # Explicit refusal, such as a bad selection
            return {"ok": False, "reason": "export_refused", "status": error.status, "error": str(error)}

    def _write_complete_export(self, payload: dict[str, Any], export_directory: Path) -> dict[str, Any]:
        """Read the selection, and write files only when every per-organization read is complete."""
        OrganizationSelector.validate_request(payload.get("selected_ids"))  # Refuse a bad selection, no Mist call
        chosen_formats = OrganizationSelector.resolve_formats(payload.get("formats"))  # Refuse bad formats, no call
        service = LicenseHistoryService(self._context)  # Same discovery and collector as the existing export
        discovered, discovery_errors = service.discover_organizations()  # Discovery is the only source of IDs
        resolved = OrganizationSelector.resolve(discovered, payload.get("selected_ids"))  # Refuse unknown IDs
        entries = service.collector.collect(resolved.organizations)  # License reads for the selection only
        incomplete = [entry["org_id"] for entry in entries if entry["manifest"]["complete"] is not True]
        if incomplete:  # A failed summary or site read makes the export partial, so nothing is written
            logger.info("Export refused: %d organization reads were incomplete", len(incomplete))  # Count only
            return {
                "ok": False,
                "reason": "export_incomplete",
                "organization_count": len(entries),
                "incomplete_organization_ids": incomplete,
            }  # Explicit refusal, no file
        snapshot = SnapshotFactory.build(resolved, entries, discovery_errors)  # One snapshot for every format
        files = LicenseHistoryFiles(export_directory).write(snapshot, chosen_formats)  # Written only when complete
        return {  # File metadata only, and the discovery failures that stayed visible
            "ok": True,
            "reason": "history_exported",
            "organization_count": len(entries),
            "files": files,
            "discovery_errors": [_discovery_error(outcome) for outcome in discovery_errors],
        }
