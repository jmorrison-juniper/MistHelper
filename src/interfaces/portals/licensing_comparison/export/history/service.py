"""Coordinate one organization license history export for the CLI and the portal."""

from __future__ import annotations

__lazy_modules__ = (  # Login needs the export contract but does not render a file.
    "src.interfaces.portals.licensing_comparison.export.history.writers",
)

import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.interfaces.portals.licensing_comparison.api import (
    ApiOutcome,
    MistApiRequester,
    OrganizationAccess,
    ServiceContext,
)
from src.interfaces.portals.licensing_comparison.export.history.collection import LicenseHistoryCollector
from src.interfaces.portals.licensing_comparison.export.history.selection import (
    LicenseHistoryError,
    OrganizationSelector,
    ResolvedSelection,
)
from src.interfaces.portals.licensing_comparison.export.history.writers import LicenseHistoryWriter

logger = logging.getLogger(__name__)  # Module logger for export lifecycle events.

FILE_PREFIX = "mist_org_license_history"  # Common prefix of every generated export file.
FILENAME_PATTERN = re.compile(
    r"mist_org_license_history_\d{8}T\d{6}Z_[0-9a-f]{8}\.(json|yaml|csv)"
)  # Only generated names.
MEDIA_TYPES: dict[str, str] = {"json": "application/json", "yaml": "text/yaml", "csv": "text/csv"}  # Download types.
SOURCE_ATTRIBUTION = (
    "MistOrgLicensingComparison by jmorrison-juniper is licensed under "
    "CC BY-NC-SA 4.0 (https://creativecommons.org/licenses/by-nc-sa/4.0/)."
)  # Same attribution line that the existing comparison export uses.
HISTORY_SCOPE: dict[str, str] = {
    "basis": "current_snapshot",  # The state that Mist returned at the moment of the read.
    "note": (
        "Mist returned the current license records only. This export does not rebuild "
        "past subscription or amendment states. Consumption values are current, not a time series."
    ),
}


@dataclass(frozen=True, slots=True)
class ExportResult:
    """Describe the files and the counts of one completed export."""

    organization_count: int  # Organizations that were read.
    files: list[dict[str, Any]]  # One entry for each written format.
    discovery_errors: list[dict[str, Any]]  # Generic discovery failures, without response data.

    def as_response(self) -> dict[str, Any]:
        """Return a JSON-compatible description of the export."""
        return {
            "organization_count": self.organization_count,  # Count for the operator.
            "files": self.files,  # Names, formats, and sizes of the written files.
            "discovery_errors": self.discovery_errors,  # Discovery failures that stayed visible.
        }


class SnapshotFactory:
    """Build the one in-memory snapshot that every writer reads."""

    @staticmethod
    def discovery_errors(outcomes: list[ApiOutcome]) -> list[dict[str, Any]]:
        """Exclude response data from both the export and the operator report."""
        logger.info("Preparing %d license discovery errors for the report.", len(outcomes))
        errors = [_safe_outcome(outcome) for outcome in outcomes]  # Retain only the approved diagnostic fields.
        logger.debug("Prepared %d license discovery errors.", len(errors))
        return errors

    @staticmethod
    def build(
        resolved: ResolvedSelection,
        entries: list[dict[str, Any]],
        discovery_errors: list[ApiOutcome],
    ) -> dict[str, Any]:
        """Return the snapshot with its scope, selection, and organization entries."""
        logger.info("Building the license history snapshot for %d organizations.", len(entries))  # Before the build.
        snapshot = {
            "schema_version": 1,  # Version of this export layout.
            "generated_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),  # Time of the reads in UTC.
            "source_attribution": SOURCE_ATTRIBUTION,  # Attribution line for the file.
            "history_scope": dict(HISTORY_SCOPE),  # Limit of the history, stated in every file.
            "selection": {
                "mode": resolved.mode,  # "all" or "selected".
                "requested_count": resolved.requested_count,  # Number the operator asked for.
                "exported_count": len(entries),  # Number that was read.
            },
            "discovery_errors": SnapshotFactory.discovery_errors(discovery_errors),  # Generic failures only.
            "organizations": entries,  # One entry for each selected organization.
        }
        logger.debug("Built the snapshot with %d organization entries.", len(entries))  # After the build.
        return snapshot


def _safe_outcome(outcome: ApiOutcome) -> dict[str, Any]:
    """Keep the operation, the status, and the generic error, and drop response data."""
    return {"operation": outcome.operation, "status_code": outcome.status_code, "error": outcome.error}


class LicenseHistoryFiles:
    """Write the snapshot files and resolve download names inside the data directory."""

    def __init__(self, data_directory: Path) -> None:
        """Resolve the data directory once so each later path check uses the same root."""
        self.data_directory = data_directory.resolve()  # Real path used by every containment check.

    def write(self, snapshot: dict[str, Any], formats: list[str]) -> list[dict[str, Any]]:
        """Write one file for each format from the same snapshot."""
        logger.info("Writing %d license history files to the data directory.", len(formats))  # Before the writes.
        self.data_directory.mkdir(parents=True, exist_ok=True)  # Create the data directory when it is missing.
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")  # UTC time in the file name.
        token = uuid.uuid4().hex[:8]  # Random part that prevents a name collision.
        files = [self._write_one(snapshot, file_format, f"{FILE_PREFIX}_{stamp}_{token}") for file_format in formats]
        logger.debug("Wrote %d license history files.", len(files))  # After the writes.
        return files

    def _write_one(self, snapshot: dict[str, Any], file_format: str, base_name: str) -> dict[str, Any]:
        """Render one format and write it inside the data directory."""
        filename = f"{base_name}.{file_format}"  # Server-generated name, never operator text.
        target = self._contained_target(filename)  # Refuse any path outside the data directory.
        text = LicenseHistoryWriter.render(snapshot, file_format)  # Render from the shared snapshot.
        with target.open("w", encoding="utf-8", newline="") as handle:  # Keep LF line endings on every platform.
            handle.write(text)
        size = target.stat().st_size  # Size after the write, for the operator.
        logger.debug("Wrote %s with %d bytes.", filename, size)  # After the write.
        return {"format": file_format, "filename": filename, "bytes": size}

    def _contained_target(self, filename: str) -> Path:
        """Return the target path only when it sits directly in the data directory."""
        target = (self.data_directory / filename).resolve()  # Follow any link before the check.
        if target.parent != self.data_directory:  # A link or a name that leaves the directory is refused.
            raise LicenseHistoryError("The export path is outside the data directory.", 500)
        return target

    def resolve_download(self, filename: str) -> Path | None:
        """Return the file for a generated name, or None for any other name."""
        if not FILENAME_PATTERN.fullmatch(filename):  # Refuse any name that the export did not create.
            logger.debug("Refused a download name outside the export pattern.")
            return None
        candidate = (self.data_directory / filename).resolve()  # Follow links before the containment check.
        if candidate.parent != self.data_directory or not candidate.is_file():  # Must be a real file here.
            logger.debug("Refused a download that is not a file in the data directory.")
            return None
        return candidate


class LicenseHistoryService:
    """Discover, select, read, snapshot, and write one organization license history export."""

    def __init__(self, context: ServiceContext) -> None:
        """Build the shared requester, discovery, and collector around one session."""
        self.requester = MistApiRequester(context)  # Shared pacing and error classification.
        self.access = OrganizationAccess(context, self.requester)  # Same discovery as the comparison page.
        self.collector = LicenseHistoryCollector(self.requester)  # Reads only the selected organizations.

    def discover_organizations(self) -> tuple[list[dict[str, str]], list[ApiOutcome]]:
        """Return the organizations that the session can read."""
        return self.access.discover()

    def export(self, selected_ids: Any, formats: Any, data_directory: Path) -> ExportResult:
        """Run one export: validate, discover, read the selection, snapshot, and write."""
        logger.info("Starting the organization license history export.")  # Before any work.
        OrganizationSelector.validate_request(selected_ids)  # Refuse a bad selection with no Mist call.
        chosen_formats = OrganizationSelector.resolve_formats(formats)  # Refuse a bad format list with no Mist call.
        discovered, discovery_errors = self.access.discover()  # Discovery is the only source of allowed IDs.
        resolved = OrganizationSelector.resolve(discovered, selected_ids)  # Refuse IDs that discovery did not return.
        entries = self.collector.collect(resolved.organizations)  # License reads happen only here.
        snapshot = SnapshotFactory.build(resolved, entries, discovery_errors)  # One snapshot for all formats.
        files = LicenseHistoryFiles(Path(data_directory)).write(
            snapshot, chosen_formats
        )  # Same snapshot, every format.
        logger.info("Completed the export of %d organizations into %d files.", len(entries), len(files))  # After.
        return ExportResult(len(entries), files, snapshot["discovery_errors"])  # Report the same filtered errors.
