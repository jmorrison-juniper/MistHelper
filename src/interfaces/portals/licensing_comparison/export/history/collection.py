"""Read license sources for selected organizations and build one snapshot entry for each organization."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

import mistapi.api.v1.orgs.licenses as licenses_api

from src.interfaces.portals.licensing_comparison.api import ApiOutcome, MistApiRequester

logger = logging.getLogger(__name__)  # Module logger for collection progress.

_TIME_FIELDS: tuple[str, ...] = ("start_time", "end_time", "created_time", "modified_time")  # Epoch fields to mirror.
_RECORD_SECTIONS: tuple[str, ...] = ("licenses", "amendments")  # Root keys that hold record arrays.
_MAP_SECTIONS: tuple[str, ...] = ("entitled", "summary", "usages", "fully_loaded")  # Root keys that hold counters.


def epoch_to_utc_text(value: Any) -> str | None:
    """Return an ISO 8601 UTC text for an integer epoch, or None for any other value."""
    if type(value) is not int:  # A missing or non-integer epoch has no UTC text.
        return None
    try:
        return datetime.fromtimestamp(value, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")  # Format in UTC with a Z suffix.
    except (OverflowError, OSError, ValueError):  # An epoch outside the platform range has no safe text.
        logger.debug("An epoch value is outside the supported UTC range.")
        return None


class RecordEnricher:
    """Add UTC text next to each raw epoch without changing the raw field."""

    @staticmethod
    def with_utc_times(record: dict[str, Any]) -> dict[str, Any]:
        """Return a copy of one record with a derived UTC field for each epoch field."""
        enriched = dict(record)  # Copy so the raw record stays unchanged.
        for field in _TIME_FIELDS:  # Derive text for each known epoch field.
            derived_name = f"{field}_utc"  # Name of the derived field next to the raw one.
            if derived_name not in enriched:  # Never overwrite a field that Mist already sent.
                enriched[derived_name] = epoch_to_utc_text(record.get(field))  # Keep the raw epoch unchanged.
        return enriched


class OrganizationEntryBuilder:
    """Turn two API outcomes into one organization entry with a complete manifest."""

    @classmethod
    def build(cls, choice: dict[str, str], summary: ApiOutcome, site_usage: ApiOutcome) -> dict[str, Any]:
        """Assemble the organization entry, keeping failed sources explicit."""
        root = summary.data if summary.succeeded and isinstance(summary.data, dict) else None  # Valid root only.
        summary_manifest = cls._summary_manifest(summary, root)  # Describe the summary read.
        site_records, site_manifest = cls._site_block(site_usage)  # Describe the site usage read.
        entry: dict[str, Any] = {
            "org_id": choice["org_id"],  # Identifier from discovery.
            "name": choice["name"],  # Display name from discovery.
            "source": choice["source"],  # Access path reported by discovery.
            "manifest": {
                "summary": summary_manifest,  # Result of the license summary read.
                "site_usage": site_manifest,  # Result of the site usage read.
                "complete": summary_manifest["complete"]
                and site_manifest["complete"],  # True only when both are whole.
            },
            "raw_summary": _raw_summary(summary),  # Complete root, kept even when a section is malformed.
            "licenses": cls._records(root, "licenses"),  # Subscription records with UTC text added.
            "amendments": cls._records(root, "amendments"),  # Amendment records with UTC text added.
            "site_usage": site_records,  # Site usage records kept as Mist sent them.
        }
        for section in _MAP_SECTIONS:  # Copy each counter map, or an empty map when the read failed.
            entry[section] = cls._map(root, section)
        logger.debug("Built the organization entry with complete=%s.", entry["manifest"]["complete"])
        return entry

    @staticmethod
    def _summary_manifest(outcome: ApiOutcome, root: dict[str, Any] | None) -> dict[str, Any]:
        """Describe the license summary read, with its counts, invalid sections, and skipped entries."""
        if not outcome.succeeded or root is None:  # A failed or malformed read cannot be complete.
            error = outcome.error or "Mist returned an invalid license summary."
            return _failed_manifest(outcome, error)
        invalid = _invalid_sections(root)  # Sections whose shape differs from the schema.
        skipped = _skipped_entries(root)  # Record-array items that were not objects and were not kept.
        counts = {section: _count(root.get(section)) for section in _RECORD_SECTIONS + _MAP_SECTIONS}  # Raw counts.
        problem = bool(invalid) or any(skipped.values())  # Any malformed shape or entry makes the read incomplete.
        complete = not problem and not outcome.has_more  # More pages or bad shapes make the read incomplete.
        return {
            "status": "failed" if problem else "ok",  # Failed when a section or entry is malformed.
            "http_status": outcome.status_code,  # HTTP status from Mist.
            "error": "Mist returned invalid license sections or entries." if problem else None,  # Generic text only.
            "invalid_sections": invalid,  # Names of the malformed sections.
            "skipped_entries": skipped,  # Count of non-object items in each record array.
            "record_counts": counts,  # Raw count of each section, including skipped items.
            "next_page": outcome.has_more,  # True when Mist reported more data.
            "complete": complete,  # True only for a whole, valid read.
        }

    @staticmethod
    def _site_block(outcome: ApiOutcome) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Return valid site usage records and a manifest for the site usage read."""
        if not outcome.succeeded:  # A failed read has no records.
            return [], _failed_manifest(outcome, outcome.error or "Mist returned no site license use.")
        if not isinstance(outcome.data, list):  # The schema requires a list.
            error = "Mist returned invalid site license use."
            return [], _failed_manifest(outcome, error)
        records = [dict(item) for item in outcome.data if isinstance(item, dict)]  # Keep dict rows only.
        skipped = len(outcome.data) - len(records)  # Rows that were not objects.
        complete = skipped == 0 and not outcome.has_more  # Any skipped row or next page makes it incomplete.
        manifest = {
            "status": "ok" if skipped == 0 else "failed",  # Failed when a row was malformed.
            "http_status": outcome.status_code,  # HTTP status from Mist.
            "error": None if skipped == 0 else "Mist returned malformed site license records.",  # Generic text.
            "skipped_records": skipped,  # Count of rows that were not kept.
            "record_counts": {"site_usage": len(records)},  # Count of kept rows.
            "next_page": outcome.has_more,  # True when Mist reported more data.
            "complete": complete,  # True only for a whole, valid read.
        }
        return records, manifest

    @staticmethod
    def _records(root: dict[str, Any] | None, section: str) -> list[dict[str, Any]]:
        """Return the dict records of one record section with UTC text added."""
        if root is None or not isinstance(root.get(section), list):  # Missing or malformed section is empty.
            return []
        return [RecordEnricher.with_utc_times(item) for item in root[section] if isinstance(item, dict)]

    @staticmethod
    def _map(root: dict[str, Any] | None, section: str) -> dict[str, Any]:
        """Return a copy of one counter map, or an empty map when it is absent or malformed."""
        value = root.get(section) if root is not None else None  # Read the section only from a valid root.
        return dict(value) if isinstance(value, dict) else {}  # Copy so the raw root is not changed.


def _failed_manifest(outcome: ApiOutcome, error: str) -> dict[str, Any]:
    """Build the manifest for a source that did not return a complete valid response."""
    return {
        "status": "failed",  # A failed source is never reported as empty.
        "http_status": outcome.status_code,  # HTTP status from Mist, or None when no response arrived.
        "error": error,  # Generic operator text.
        "record_counts": {},  # No count exists for a failed read.
        "next_page": outcome.has_more,  # Carry the paging flag for the operator.
        "complete": False,  # A failed read is never complete.
    }


def _invalid_sections(root: dict[str, Any]) -> list[str]:
    """Name each root section whose shape differs from the expected list or map."""
    invalid: list[str] = []  # Collect the malformed section names.
    for section in _RECORD_SECTIONS:  # Record sections must be lists when present.
        if root.get(section) is not None and not isinstance(root.get(section), list):
            invalid.append(section)
    for section in _MAP_SECTIONS:  # Counter sections must be maps when present.
        if root.get(section) is not None and not isinstance(root.get(section), dict):
            invalid.append(section)
    return invalid


def _count(value: Any) -> int:
    """Count entries in a list or a map, and return zero for any other value."""
    return len(value) if isinstance(value, (list, dict)) else 0  # Other shapes count as zero.


def _skipped_entries(root: dict[str, Any]) -> dict[str, int]:
    """Count the non-object items in each record array, which the export does not keep as records."""
    return {
        section: sum(not isinstance(item, dict) for item in root[section]) if isinstance(root.get(section), list) else 0
        for section in _RECORD_SECTIONS
    }  # Each count is raw evidence that the source was not complete.


def _raw_summary(outcome: ApiOutcome) -> dict[str, Any]:
    """Return the complete raw root, or wrap a non-object payload so the CSV keeps its value."""
    if isinstance(outcome.data, dict):  # The normal case: keep every root key unchanged.
        return dict(outcome.data)
    if outcome.data is None:  # A failed read has no payload.
        return {}
    return {"non_object_payload": outcome.data}  # Keep a malformed payload instead of dropping it.


class LicenseHistoryCollector:
    """Call the two license endpoints for each selected organization, and nothing else."""

    def __init__(self, requester: MistApiRequester) -> None:
        """Keep the shared requester, which owns the session and the request pacing."""
        self.requester = requester  # Reuse the request-scoped session and pacing state.

    def collect(self, organizations: list[dict[str, str]]) -> list[dict[str, Any]]:
        """Read each selected organization in order and return one entry for each."""
        logger.info("Reading license history for %d selected organizations.", len(organizations))  # Before reads.
        entries = [self._collect_one(choice) for choice in organizations]  # Only selected IDs reach the SDK.
        logger.debug("Collected %d organization entries.", len(entries))  # After reads.
        return entries

    def _collect_one(self, choice: dict[str, str]) -> dict[str, Any]:
        """Read the summary and the site usage for one organization."""
        org_id = choice["org_id"]  # Identifier that scopes both reads.
        session = self.requester.context.api_session  # Shared Mist session from the caller.
        summary = self.requester.request(
            "getOrgLicensesSummary",
            org_id,
            lambda: licenses_api.getOrgLicensesSummary(session, org_id),
        )  # Read the entitlement, subscriptions, amendments, and consumption.
        site_usage = self.requester.request(
            "getOrgLicensesBySite",
            org_id,
            lambda: licenses_api.getOrgLicensesBySite(session, org_id),
        )  # Read site-level license use.
        return OrganizationEntryBuilder.build(choice, summary, site_usage)  # Assemble the entry with its manifest.
