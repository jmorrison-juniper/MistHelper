"""Run the three fixed licensing commands for a verified operator worker.

The commands reuse the existing licensing services inside the worker process, so each Mist
call goes through the worker's own SDK client. A caller names only a command from the fixed
table, never a URL or a method. Export files go only to the directory that the trusted
constructor receives. The reply carries file metadata, never a file path.

A discovery or comparison reply above the inline bound goes to a private handoff file. The
stdout reply then names only the file, and the parent reads and removes that file.
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import tempfile
from pathlib import Path
from typing import Any

from src.interfaces.portals.licensing_comparison.api import ServiceContext
from src.interfaces.portals.licensing_comparison.export.history.selection import (
    LicenseHistoryError,
    OrganizationSelector,
)
from src.interfaces.portals.licensing_comparison.export.history.service import (
    FILE_PREFIX,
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
COMMAND_GRACE_SECONDS = 30.0  # Parent wait after a command deadline, so the worker reports its own timeout first
MAX_INLINE_REPLY_BYTES = 65536  # Largest reply that goes on stdout, larger replies use a handoff file
HANDOFF_MAX_BYTES = 16 * 1024 * 1024  # Largest handoff file, a larger reply is refused and not written
HANDOFF_REASON = "handoff"  # Reason of a stdout reply that names a handoff file
HANDOFF_KIND_BY_COMMAND: dict[str, str] = {  # Only these two commands may write a handoff file
    "organizations": "discovery",  # Discovery snapshot
    "comparison": "compare",  # Comparison result
}
HANDOFF_FILE_PATTERN = re.compile(r"^handoff_(discovery|compare)_[0-9a-f]{8}\.json$")  # Exact allowed names
INCOMPLETE_REASON = "export_incomplete"  # Fixed reason when any read or file write is not complete


def _discovery_error(outcome: Any) -> dict[str, Any]:
    """Keep the operation, the status, and the generic error from one discovery outcome."""
    return {"operation": outcome.operation, "status_code": outcome.status_code, "error": outcome.error}  # No data


def discovery_refusal_reason(errors: list[Any]) -> str:
    """Return the fixed reason for a failed discovery, from the failed step that the evidence names."""
    if any(outcome.operation == "getSelf" for outcome in errors):  # The profile read failed
        return "profile_refused"  # The account profile is the first step, so it is the cause
    return "grant_list_refused"  # Otherwise the MSP grant list was refused or invalid


def _json_size(reply: dict[str, Any]) -> int:
    """Return the serialized size of a reply in UTF-8 bytes, the size on the wire."""
    return len(json.dumps(reply).encode("utf-8"))  # Bytes, not characters


class HandoffWriter:
    """Write one oversized reply to a private handoff file, and return only its file name."""

    def __init__(self, export_directory: Path) -> None:
        """Bind the writer to the trusted session directory that the parent reads."""
        self._directory = export_directory  # Private directory chosen by the parent

    def write(self, kind: str, reply: dict[str, Any]) -> dict[str, Any]:
        """Write the whole reply, or refuse it. A reply is never cut to fit."""
        payload = json.dumps(reply).encode("utf-8")  # Serialized once, so the size check and the write agree
        if len(payload) > HANDOFF_MAX_BYTES:  # Larger than the handoff bound
            logger.info("Handoff refused: the %s reply is larger than the handoff limit", kind)  # Kind only
            return {"ok": False, "reason": "handoff_too_large"}  # Explicit refusal, nothing written
        file_name = f"handoff_{kind}_{secrets.token_hex(4)}.json"  # Exact allowed name, no path part
        logger.info("Writing a %s handoff file", kind)  # Before the write
        try:  # A failed write leaves no partial file
            self._write_atomic(file_name, payload)  # Temporary file, then one rename
        except OSError:  # Disk or permission failure during the write
            logger.error("The %s handoff file could not be written", kind)  # Kind only, no path
            return {"ok": False, "reason": INCOMPLETE_REASON}  # Explicit refusal, nothing kept
        logger.debug("Wrote a %s handoff file with %d bytes", kind, len(payload))  # After the write
        return {"ok": True, "reason": HANDOFF_REASON, "kind": kind, "handoff": file_name}  # Name only

    def _write_atomic(self, file_name: str, payload: bytes) -> None:
        """Write the payload under a temporary name, rename it, and remove the temporary file on failure."""
        handle_number, temporary_name = tempfile.mkstemp(
            dir=self._directory, prefix=".handoff-", suffix=".part"
        )  # Owner-only temporary file, with a name that the parent never reads
        temporary_path = Path(temporary_name)  # Path of the temporary file
        try:  # Remove the temporary file on any failure
            with os.fdopen(handle_number, "wb") as handle:  # Write the full payload
                handle.write(payload)  # All bytes, no truncation
            os.replace(temporary_path, self._directory / file_name)  # Publish under the exact name
        except OSError:  # The write or the rename failed
            temporary_path.unlink(missing_ok=True)  # Remove the partial temporary file
            raise  # The caller refuses the reply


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
        self._handoff = HandoffWriter(export_directory) if export_directory is not None else None  # None without one

    def run(self, command: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Run one fixed command and return its reply. Service refusals become fixed reasons."""
        logger.info("Running licensing command %s", command)  # Log the command name only
        if command == "organizations":  # Discovery takes no payload
            reply = self._organizations()  # Route to discovery
        elif command == "comparison":  # Comparison takes the selected IDs and manual rows
            reply = self._comparison(payload)  # Route to comparison
        else:  # The only remaining allowed command
            reply = self._history_export(payload)  # Route to the history export
        return self._bounded(command, reply)  # Hand off an oversized discovery or comparison reply

    def _bounded(self, command: str, reply: dict[str, Any]) -> dict[str, Any]:
        """Return the reply, or its handoff metadata when a successful reply is above the inline bound."""
        if command not in HANDOFF_KIND_BY_COMMAND or reply.get("ok") is not True:
            return reply  # Refusals keep their reason, and commands that cannot hand off go out as they are
        if _json_size(reply) <= MAX_INLINE_REPLY_BYTES:
            return reply  # A small success goes out inline
        if self._handoff is None:  # No trusted directory exists, so no handoff can be written
            logger.info("Reply too large and no export directory is configured")  # Fact only
            return {"ok": False, "reason": "reply_too_large"}  # Explicit refusal, never a cut reply
        return self._handoff.write(HANDOFF_KIND_BY_COMMAND[command], reply)  # Metadata, or a refusal

    def _organizations(self) -> dict[str, Any]:
        """Return every organization that discovery reports, or refuse when any discovery read failed."""
        organizations, errors = LicensingComparisonService(self._context).discover_organizations()  # Read-only
        logger.debug("Discovery returned %d organizations and %d errors", len(organizations), len(errors))  # Counts
        if errors:  # A partial grant list must never look complete
            logger.info("Organization discovery refused because a discovery read failed")  # Refusal, no detail
            return {
                "ok": False,
                "reason": discovery_refusal_reason(errors),
                "organizations": [],
                "discovery_errors": [_discovery_error(outcome) for outcome in errors],
            }  # Fixed shape with no organization list
        return {
            "ok": True,
            "reason": "organizations",
            "organizations": organizations,
            "discovery_errors": [],
        }  # Complete snapshot, with no discovery errors

    def _comparison(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Check the selection against complete discovery, then run the comparison service."""
        selected = payload.get("organization_ids")  # Selected IDs, checked before any read
        if not isinstance(selected, list) or not all(isinstance(item, str) for item in selected):  # Shape check
            return {"ok": False, "reason": "comparison_refused", "status": 400, "error": "Select organizations."}
        organizations, errors = LicensingComparisonService(self._context).discover_organizations()  # Grant list
        if errors:  # Comparison never runs on a partial grant list
            logger.info("Comparison refused because a discovery read failed")  # Refusal, no detail
            return {"ok": False, "reason": discovery_refusal_reason(errors), "status": 502, "result": None}
        granted_ids = {organization["org_id"] for organization in organizations}  # Complete discovered IDs
        if any(org_id not in granted_ids for org_id in selected):  # An ungranted ID is refused before any read
            logger.info("Comparison refused: a selected organization is not granted")  # Fact only
            return {"ok": False, "reason": "comparison_refused", "status": 403, "error": "Organization not granted."}
        result, error, status = LicensingComparisonService(self._context).compare(
            selected,  # Only granted IDs reach the service
            payload.get("manual_rows", []),
            payload.get("purchased_amounts", {}),
        )
        if error is not None:  # The service refused the request
            return {"ok": False, "reason": "comparison_refused", "status": status, "error": error}  # Its message
        return {"ok": True, "reason": "comparison", "status": status, "result": result}  # Full result

    def _history_export(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Export the selected organizations, and write files only when every organization read is complete."""
        if self._export_directory is None:  # Exports need a trusted directory
            return _history_reply("export_not_configured")  # Refuse before any Mist call
        try:  # A service refusal carries an HTTP status and a message
            return self._write_complete_export(payload, self._export_directory)
        except LicenseHistoryError as error:  # Explicit refusal, such as a bad selection
            reply = _history_reply("export_refused")  # Same fixed keys as every history reply
            reply.update({"status": error.status, "error": str(error)})  # Fixed service message only
            return reply

    def _write_complete_export(self, payload: dict[str, Any], export_directory: Path) -> dict[str, Any]:
        """Read the selection, and write files only when every per-organization read is complete."""
        OrganizationSelector.validate_request(payload.get("selected_ids"))  # Refuse a bad selection, no Mist call
        chosen_formats = OrganizationSelector.resolve_formats(payload.get("formats"))  # Refuse bad formats, no call
        service = LicenseHistoryService(self._context)  # Same discovery and collector as the existing export
        discovered, discovery_errors = service.discover_organizations()  # Discovery is the only source of IDs
        if discovery_errors:  # A partial grant list must not start any organization read
            logger.info("Export refused because a discovery read failed")  # Refusal, no detail
            return _history_reply(
                discovery_refusal_reason(discovery_errors),
                errors=[_discovery_error(outcome) for outcome in discovery_errors],
            )
        resolved = OrganizationSelector.resolve(discovered, payload.get("selected_ids"))  # Refuse unknown IDs
        entries = service.collector.collect(resolved.organizations)  # License reads for the selection only
        incomplete = [entry["org_id"] for entry in entries if entry["manifest"]["complete"] is not True]
        if incomplete:  # A failed summary or site read makes the export partial, so nothing is written
            logger.info("Export refused: %d organization reads were incomplete", len(incomplete))  # Count only
            return _history_reply(INCOMPLETE_REASON, count=len(entries))  # Explicit refusal, no file
        snapshot = SnapshotFactory.build(resolved, entries, [])  # One snapshot for every format
        return self._write_files(export_directory, snapshot, chosen_formats, len(entries))

    @staticmethod
    def _write_files(
        export_directory: Path, snapshot: dict[str, Any], formats: list[str], count: int
    ) -> dict[str, Any]:
        """Write every format, and remove any file from this attempt when a write fails."""
        before = _export_names(export_directory)  # Names that exist before this attempt
        try:  # A failed write must not leave a part of the export behind
            files = LicenseHistoryFiles(export_directory).write(snapshot, formats)  # One file per format
        except (OSError, LicenseHistoryError):  # Disk or path failure during the write
            logger.error("Export write failed, so the files of this attempt were removed")  # Fact only
            _remove_new_exports(export_directory, before)  # Remove only the files this attempt created
            return _history_reply(INCOMPLETE_REASON, count=count)  # Explicit refusal, no file
        return _history_reply("history_exported", ok=True, count=count, files=files)  # Metadata only


def _history_reply(
    reason: str,
    ok: bool = False,
    count: int = 0,
    files: list[dict[str, Any]] | None = None,
    errors: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Return a history reply with the fixed keys, so every outcome has one shape."""
    return {
        "ok": ok,
        "reason": reason,
        "organization_count": count,
        "files": files or [],
        "discovery_errors": errors or [],
    }  # Fixed history shape


def _export_names(export_directory: Path) -> set[str]:
    """Return the names of the export files that exist in the directory now."""
    if not export_directory.is_dir():  # The writer creates the directory, so it may not exist yet
        return set()  # No export file exists
    return {path.name for path in export_directory.glob(f"{FILE_PREFIX}_*") if path.is_file()}  # Export names only


def _remove_new_exports(export_directory: Path, before: set[str]) -> None:
    """Remove each export file that appeared after the names in before were recorded."""
    for name in _export_names(export_directory) - before:  # Only files created by this attempt
        (export_directory / name).unlink(missing_ok=True)  # Remove the partial file, if it is still there
