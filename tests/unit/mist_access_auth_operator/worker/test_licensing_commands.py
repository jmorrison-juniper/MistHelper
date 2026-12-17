"""Tests that the worker's licensing export writes nothing when any organization read is incomplete.

Mocked collaborators only. Each test replaces the discovery and the Mist reads, so no request leaves the process.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from src.interfaces.portals.licensing_comparison.api import ApiOutcome
from src.interfaces.portals.licensing_comparison.export.history.collection import (
    LicenseHistoryCollector,
    OrganizationEntryBuilder,
)
from src.interfaces.portals.licensing_comparison.export.history.service import (
    LicenseHistoryFiles,
    LicenseHistoryService,
)
from src.mist.access.auth.operator.worker.licensing import LicensingCommands

ORG_ID = "11111111-1111-1111-1111-111111111111"  # Synthetic organization that discovery returns
CHOICE = {"org_id": ORG_ID, "name": "synthetic-org", "source": "msp"}  # Discovery entry for that organization
PAYLOAD: dict[str, Any] = {"selected_ids": [ORG_ID], "formats": ["csv"]}  # One organization, one format


def _good_outcome(operation: str) -> ApiOutcome:
    """Return a whole, valid read: a root for the summary and a list of rows for the site usage."""
    data: Any = [] if operation == "site_usage" else {"licenses": [], "amendments": []}  # Shape per read
    return ApiOutcome(operation=operation, status_code=200, data=data)  # Complete


def _failed_outcome(operation: str) -> ApiOutcome:
    """Return a read that Mist refused with a status and no data."""
    return ApiOutcome(operation=operation, status_code=500, error="synthetic failure")  # Not complete


def _entries_with(summary: ApiOutcome, site_usage: ApiOutcome) -> list[dict[str, Any]]:
    """Build one organization entry through the real entry builder, as the collector does."""
    return [OrganizationEntryBuilder.build(CHOICE, summary, site_usage)]  # Same shape the export receives


@pytest.fixture
def no_mist_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace discovery so the selection resolves without any request."""
    monkeypatch.setattr(
        LicenseHistoryService, "discover_organizations", lambda self: ([dict(CHOICE)], [])
    )  # One discovered organization, no discovery errors


def test_failed_summary_read_writes_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_mist_reads: None
) -> None:
    """A failed license summary makes the organization incomplete, so the worker writes no export file."""
    entries = _entries_with(_failed_outcome("summary"), _good_outcome("site_usage"))  # Summary read failed
    monkeypatch.setattr(LicenseHistoryCollector, "collect", lambda self, organizations: entries)  # Synthetic reads
    reply = LicensingCommands(object(), tmp_path).run("history_export", PAYLOAD)
    assert reply["ok"] is False and reply["reason"] == "export_incomplete"  # Explicit refusal
    assert reply["incomplete_organization_ids"] == [ORG_ID]  # The failed organization is named
    assert list(tmp_path.iterdir()) == []  # No partial file exists


def test_failed_site_usage_read_writes_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_mist_reads: None
) -> None:
    """A failed site usage read makes the organization incomplete, so the worker writes no export file."""
    entries = _entries_with(_good_outcome("summary"), _failed_outcome("site_usage"))  # Site read failed
    monkeypatch.setattr(LicenseHistoryCollector, "collect", lambda self, organizations: entries)  # Synthetic reads
    reply = LicensingCommands(object(), tmp_path).run("history_export", PAYLOAD)
    assert reply["reason"] == "export_incomplete"  # Refused even though discovery had no errors
    assert list(tmp_path.iterdir()) == []  # No partial file exists


def test_complete_reads_write_the_export_and_return_metadata_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_mist_reads: None
) -> None:
    """When every read is complete, the export is written once per format and only metadata is returned."""
    entries = _entries_with(_good_outcome("summary"), _good_outcome("site_usage"))  # Both reads whole
    written: list[list[str]] = []  # Formats that the writer received
    monkeypatch.setattr(LicenseHistoryCollector, "collect", lambda self, organizations: entries)  # Synthetic reads

    def fake_write(self: LicenseHistoryFiles, snapshot: dict[str, Any], formats: list[str]) -> list[dict[str, Any]]:
        """Record the formats and return the metadata that a real writer returns."""
        written.append(formats)  # Keep the evidence
        return [{"format": "csv", "filename": "mist_org_license_history_x.csv", "bytes": 12}]  # Metadata only

    monkeypatch.setattr(LicenseHistoryFiles, "write", fake_write)
    reply = LicensingCommands(object(), tmp_path).run("history_export", PAYLOAD)
    assert written == [["csv"]], reply  # Exactly one write for the requested format
    assert reply["ok"] is True and reply["reason"] == "history_exported"  # Success marker
    assert reply["files"] == [{"format": "csv", "filename": "mist_org_license_history_x.csv", "bytes": 12}]
    assert str(tmp_path) not in str(reply)  # No absolute path in the reply
