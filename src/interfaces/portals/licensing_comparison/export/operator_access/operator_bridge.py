"""Validate browser-owned licensing requests without a shared credential fallback."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from functools import partial
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING, Any

from src.interfaces.portals.licensing_comparison.export.history.selection import (
    LicenseHistoryError,
    OrganizationSelector,
    ResolvedSelection,
)
from src.interfaces.portals.licensing_comparison.export.history.service import LicenseHistoryFiles
from src.interfaces.portals.licensing_comparison.export.operator_access.jobs.records import ExportTaskResult
from src.interfaces.portals.licensing_comparison.export.operator_access.jobs.registry import OperatorExportJobs

if TYPE_CHECKING:
    from src.mist.access.auth.operator.sessions.operator_sessions import OperatorSessionService

logger = logging.getLogger(__name__)


class OperatorExportRequest:
    """Resolve an explicit selection against the operator's discovery snapshot."""

    @staticmethod
    def resolve(payload: object, discovered: list[dict[str, str]] | None) -> tuple[ResolvedSelection, list[str]]:
        """Validate locally before an export job or an external request starts."""
        logger.info("Validating a browser-owned licensing export selection.")
        if not isinstance(payload, dict) or payload.get("organization_ids") is None:
            raise LicenseHistoryError("invalid_input", 400)
        if discovered is None:
            raise LicenseHistoryError("discovery_required", 409)
        try:
            requested_ids = payload["organization_ids"]
            OrganizationSelector.validate_request(requested_ids)
            formats = OrganizationSelector.resolve_formats(payload.get("formats"))
            if payload.get("formats") is not None and len(formats) != len(payload["formats"]):
                raise LicenseHistoryError("invalid_input", 400)
            selection = OrganizationSelector.resolve(discovered, requested_ids)
        except LicenseHistoryError as error:
            refused = error.status in (403, 404)
            reason = "organization_not_granted" if refused else "invalid_input"
            raise LicenseHistoryError(reason, 403 if refused else 400) from None
        logger.debug("Validated an export selection with %d organizations.", selection.requested_count)
        return selection, formats

    @staticmethod
    def owner(token: str) -> str:
        """Use the same opaque owner key as the session store and export registry."""
        return sha256(token.encode("utf-8")).hexdigest()

    @staticmethod
    def comparison(payload: object, discovered: list[dict[str, str]] | None) -> dict[str, Any]:
        """Permit manual rows without permitting an undiscovered organization."""
        if not isinstance(payload, dict) or not isinstance(payload.get("organization_ids"), list):
            raise LicenseHistoryError("invalid_input", 400)
        if discovered is None:
            raise LicenseHistoryError("discovery_required", 409)
        selected = payload["organization_ids"]
        if any(not isinstance(identifier, str) or not identifier for identifier in selected):
            raise LicenseHistoryError("invalid_input", 400)
        if len(set(selected)) != len(selected):
            raise LicenseHistoryError("invalid_input", 400)
        if set(selected) - {choice["org_id"] for choice in discovered}:
            raise LicenseHistoryError("organization_not_granted", 403)
        return payload


class OperatorHistoryFiles:
    """Verify complete private files before the portal publishes download links."""

    @classmethod
    def validate(cls, entries: object, directory: Path, formats: list[str]) -> list[dict[str, Any]]:
        """Require one complete file for every requested format."""
        logger.info("Verifying browser-owned license history export files.")
        if not isinstance(entries, list) or not entries or len(entries) != len(formats):
            raise LicenseHistoryError("export_incomplete", 502)
        try:
            files = [cls._validated_file(entry, directory) for entry in entries]
        except OSError:
            logger.exception("A browser-owned license history file could not be verified.")
            raise LicenseHistoryError("export_incomplete", 502) from None
        if {entry["format"] for entry in files} != set(formats):
            raise LicenseHistoryError("export_incomplete", 502)
        logger.debug("Verified %d browser-owned license history files.", len(files))
        return files

    @staticmethod
    def _validated_file(entry: object, directory: Path) -> dict[str, Any]:
        """Resolve generated names only within the current operator's directory."""
        if not isinstance(entry, dict):
            raise LicenseHistoryError("export_incomplete", 502)
        filename, file_format, size = entry.get("filename"), entry.get("format"), entry.get("bytes")
        if not isinstance(filename, str) or file_format not in ("json", "yaml", "csv"):
            raise LicenseHistoryError("export_incomplete", 502)
        if not filename.endswith(f".{file_format}") or type(size) is not int or size < 1:
            raise LicenseHistoryError("export_incomplete", 502)
        logger.info("Checking the complete private export file.")
        target = LicenseHistoryFiles(directory).resolve_download(filename)
        if target is None or target.stat().st_size != size:
            raise LicenseHistoryError("export_incomplete", 502)
        logger.debug("Verified the private export file with %d bytes.", size)
        return {"filename": filename, "format": file_format, "bytes": size}

    @classmethod
    def run(cls, service: OperatorSessionService, token: str, payload: dict[str, Any]) -> ExportTaskResult:
        """Run the isolated export and publish only verified private file metadata."""
        reply = service.run_licensing(token, "history_export", payload)
        if reply.get("ok") is not True:
            body, status = OperatorBrowserState.refusal(reply)
            return ExportTaskResult(body, status)
        directory = service.export_directory(token)
        if directory is None:
            return ExportTaskResult({"reason": "job_cancelled"}, 401)
        try:
            files = cls.validate(reply.get("files"), directory, payload["formats"])
        except LicenseHistoryError:
            logger.error("An isolated export did not produce the complete requested file set.")
            return ExportTaskResult({"reason": "export_incomplete"}, 502)
        return ExportTaskResult({"files": files}, 200)


@dataclass(slots=True)
class OperatorBrowserState:
    """Keep the complete discovery snapshot and current job identifier for one owner."""

    organizations: list[dict[str, str]]
    job_identifier: str | None = None
    allowed_files: set[str] = field(default_factory=set)

    def busy(self, jobs: OperatorExportJobs, owner: str) -> bool:
        """Include queued exports when refusing concurrent work from another page."""
        result = jobs.get(owner, self.job_identifier) if self.job_identifier else None
        return result is not None and result["status"] in ("queued", "running")

    @staticmethod
    def refusal(reply: dict[str, Any]) -> tuple[dict[str, Any], int]:
        """Map isolated failures to fixed browser reasons without upstream text."""
        reasons = {
            "session_not_found": ("session_not_found", 401),
            "not_authenticated": ("session_expired", 401),
            "busy": ("job_in_progress", 409),
            "handoff_too_large": ("handoff_too_large", 413),
            "profile_refused": ("profile_refused", 502),
            "grant_list_refused": ("grant_list_refused", 502),
            "export_incomplete": ("export_incomplete", 502),
            "timeout": ("job_deadline_exceeded", 504),
            "export_refused": ("invalid_input", 400),
            "comparison_refused": ("invalid_input", 400),
        }
        raw_reason = reply.get("reason")
        reason, status = (
            reasons.get(raw_reason, ("worker_unavailable", 503))
            if isinstance(raw_reason, str)
            else (
                "worker_unavailable",
                503,
            )
        )
        return {"reason": reason, "error": "The licensing request could not be completed."}, status


class OperatorLicensingBridge:
    """Dispatch licensing requests without reading the server's shared Mist session."""

    def __init__(
        self,
        service: OperatorSessionService,
        jobs: OperatorExportJobs,
        snapshots: dict[str, OperatorBrowserState],
    ) -> None:
        """Share only owner-keyed discovery metadata and the bounded job registry."""
        self.service = service
        self.jobs = jobs
        self.snapshots = snapshots

    def _owner(self, token: str | None) -> str:
        """Require a live session before consulting its discovery or queued job."""
        if not token or self.service.status(token).get("signed_in") is not True:
            raise LicenseHistoryError("session_not_found", 401)
        owner = OperatorExportRequest.owner(token)
        snapshot = self.snapshots.get(owner)
        if snapshot is not None and snapshot.busy(self.jobs, owner):
            raise LicenseHistoryError("job_in_progress", 409)
        return owner

    def discover(self, token: str | None) -> tuple[dict[str, Any], int]:
        """Cache the entire successful grant list, or refuse the incomplete snapshot."""
        owner = self._owner(token)
        reply = self.service.run_licensing(token, "organizations", {})
        if reply.get("ok") is not True:
            self.snapshots.pop(owner, None)
            return OperatorBrowserState.refusal(reply)
        choices = reply.get("organizations")
        if reply.get("discovery_errors") or not isinstance(choices, list):
            self.snapshots.pop(owner, None)
            return {"reason": "grant_list_refused", "organizations": [], "errors": []}, 502
        if self.service.status(token).get("signed_in") is not True:
            raise LicenseHistoryError("session_not_found", 401)
        snapshot = self.snapshots.get(owner)
        if snapshot is None:
            self.snapshots[owner] = OperatorBrowserState(choices)
        else:
            snapshot.organizations = choices
        return {"organizations": choices, "errors": []}, 200

    def compare(self, token: str | None, payload: object) -> tuple[dict[str, Any], int]:
        """Authorize the selection before the worker validates and compares its rows."""
        owner = self._owner(token)
        snapshot = self.snapshots.get(owner)
        validated = OperatorExportRequest.comparison(payload, snapshot.organizations if snapshot else None)
        reply = self.service.run_licensing(token, "comparison", validated)
        if reply.get("ok") is not True:
            return OperatorBrowserState.refusal(reply)
        if not isinstance(reply.get("result"), dict) or type(reply.get("status")) is not int:
            return {"reason": "upstream_error"}, 502
        return reply["result"], reply["status"]

    def start_export(self, token: str | None, payload: object) -> tuple[dict[str, Any], int]:
        """Validate a complete explicit selection before reserving background capacity."""
        owner = self._owner(token)
        snapshot = self.snapshots.get(owner)
        selection, formats = OperatorExportRequest.resolve(payload, snapshot.organizations if snapshot else None)
        worker_payload = {"selected_ids": [choice["org_id"] for choice in selection.organizations], "formats": formats}
        operation = partial(OperatorHistoryFiles.run, self.service, str(token), worker_payload)
        body, reason = self.jobs.submit(owner, selection.requested_count, operation)
        if body is None:
            return {"reason": reason or "export_capacity"}, 409
        if snapshot is not None:
            snapshot.job_identifier = body["job_id"]
        return body, 202
