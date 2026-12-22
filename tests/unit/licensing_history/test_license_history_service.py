"""Verify the organization license history selection, collection, writers, and file guards."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import mistapi.api.v1.msps.orgs as msp_orgs_sdk
import mistapi.api.v1.orgs.licenses as licenses_sdk
import pytest
import yaml

import src.interfaces.portals.licensing_comparison.api as licensing_api
from src.foundation.support.utils.input_utils import InputUtils
from src.interfaces.portals.licensing_comparison.api import ApiOutcome, ServiceContext
from src.interfaces.portals.licensing_comparison.export.cli import DeselectionParser, LicenseHistoryConsole
from src.interfaces.portals.licensing_comparison.export.history.collection import (
    OrganizationEntryBuilder,
    epoch_to_utc_text,
)
from src.interfaces.portals.licensing_comparison.export.history.selection import (
    LicenseHistoryError,
    OrganizationSelector,
)
from src.interfaces.portals.licensing_comparison.export.history.service import (
    LicenseHistoryFiles,
    LicenseHistoryService,
)
from src.interfaces.portals.licensing_comparison.export.history.writers import FormulaGuard, LicenseHistoryWriter

ORG_A = {"org_id": "11111111-1111-1111-1111-111111111111", "name": "=Alpha Corp", "source": "msp"}
ORG_B = {"org_id": "22222222-2222-2222-2222-222222222222", "name": "Beta", "source": "msp"}
ORG_C = {"org_id": "33333333-3333-3333-3333-333333333333", "name": "Gamma", "source": "msp"}
EXTRA_SUB = {
    "id": "sub-1",
    "subscription_id": "SUB-123",
    "order_id": "ORD-9",
    "org_id": ORG_A["org_id"],
    "type": "SUB-MAN",
    "quantity": 10,
    "remaining_quantity": 4,
    "start_time": 1767225600,  # 2026-01-01T00:00:00Z
    "end_time": 1798761600,
    "created_time": 1767225600,
    "modified_time": 1767225600,
    "vendor_future_field": {"nested": [1, "two"], "flag": True},  # Unknown nested field from a future Mist release.
}


class FakeMist:
    """Serve synthetic license responses and record every SDK call by organization."""

    def __init__(self, summaries: dict[str, Any], site_usage: dict[str, Any]) -> None:
        """Keep the per-organization responses and an ordered call log."""
        self.summaries = summaries  # Root summary response for each organization.
        self.site_usage = site_usage  # Site usage response for each organization.
        self.calls: list[tuple[str, str]] = []  # (operation, org_id) for every license read.

    def summary(self, _session: object, org_id: str) -> SimpleNamespace:
        """Return the summary response for one organization and record the call."""
        self.calls.append(("getOrgLicensesSummary", org_id))  # Record the license request.
        return self.summaries[org_id]

    def site(self, _session: object, org_id: str) -> SimpleNamespace:
        """Return the site usage response for one organization and record the call."""
        self.calls.append(("getOrgLicensesBySite", org_id))  # Record the license request.
        return self.site_usage[org_id]


def _ok(data: Any) -> SimpleNamespace:
    """Build a successful SDK-shaped response."""
    return SimpleNamespace(status_code=200, data=data, next=None)


def _orgs_page(rows: list[dict[str, str]]) -> SimpleNamespace:
    """Build a successful organization list with one complete page of Mist paging evidence."""
    paging = {"X-Page-Limit": "1000", "X-Page-Page": "1", "X-Page-Total": str(len(rows))}  # One complete page.
    return SimpleNamespace(status_code=200, data=rows, next=None, headers=paging)


@pytest.fixture
def discovery(monkeypatch: pytest.MonkeyPatch) -> None:
    """Expose three MSP organizations through the real discovery code with no network."""
    monkeypatch.setattr(licensing_api.RateLimitingUtils, "get_rate_limited_delay", lambda *_a: (None, 0.0))  # No waits.
    monkeypatch.setattr(
        licensing_api.self_api, "getSelf", lambda _s: _ok({"privileges": [{"scope": "msp", "msp_id": "msp-1"}]})
    )
    monkeypatch.setattr(
        msp_orgs_sdk,
        "listMspOrgs",
        lambda _s, _m: _orgs_page(
            [
                {"id": ORG_A["org_id"], "name": ORG_A["name"]},
                {"id": ORG_B["org_id"], "name": ORG_B["name"]},
                {"id": ORG_C["org_id"], "name": ORG_C["name"]},
            ]
        ),
    )  # Three accessible organizations.


@pytest.fixture
def fake_mist(monkeypatch: pytest.MonkeyPatch, discovery: None) -> FakeMist:
    """Replace the two license SDK calls with a recorder that returns a full scenario."""
    mist = FakeMist(
        summaries={
            ORG_A["org_id"]: _ok(
                {
                    "licenses": [EXTRA_SUB],
                    "amendments": [],
                    "entitled": {"SUB-MAN": 10},
                    "summary": {"SUB-MAN": 6},
                    "usages": {"SUB-MAN": 6},
                    "fully_loaded": {"SUB-MAN": 8},
                    "root_future_key": "kept",
                }
            ),
            ORG_B["org_id"]: _ok({"licenses": [], "amendments": [], "entitled": {}, "summary": {}}),
            ORG_C["org_id"]: SimpleNamespace(status_code=500, data=None, next=None),
        },
        site_usage={
            ORG_A["org_id"]: _ok([{"site_id": "site-1", "usages": {"SUB-MAN": 6}}]),
            ORG_B["org_id"]: _ok([]),
            ORG_C["org_id"]: _ok([]),
        },
    )
    monkeypatch.setattr(licenses_sdk, "getOrgLicensesSummary", mist.summary)  # Record summary calls.
    monkeypatch.setattr(licenses_sdk, "getOrgLicensesBySite", mist.site)  # Record site calls.
    return mist


def _service() -> LicenseHistoryService:
    """Build the service around a synthetic session with no credentials."""
    return LicenseHistoryService(ServiceContext(object(), None, None, {}))


class TestSelection:
    """Cover the selection rules that protect excluded organizations."""

    def test_missing_selection_means_every_discovered_organization(self) -> None:
        """No selection keeps every organization in discovery order."""
        resolved = OrganizationSelector.resolve([ORG_A, ORG_B], None)
        assert resolved.mode == "all"  # Default mode.
        assert [choice["org_id"] for choice in resolved.organizations] == [ORG_A["org_id"], ORG_B["org_id"]]

    def test_explicit_empty_selection_is_refused_not_widened(self) -> None:
        """An empty list must raise an error and never select every organization."""
        with pytest.raises(LicenseHistoryError) as caught:
            OrganizationSelector.validate_request([])
        assert caught.value.status == 400

    def test_unknown_organization_is_refused_with_403(self) -> None:
        """An ID that discovery did not return must fail before any read."""
        with pytest.raises(LicenseHistoryError) as caught:
            OrganizationSelector.resolve([ORG_A], [ORG_B["org_id"]])
        assert caught.value.status == 403

    @pytest.mark.parametrize("bad", [[ORG_A["org_id"], ORG_A["org_id"]], "org", [""], [1]])
    def test_malformed_selection_is_refused(self, bad: Any) -> None:
        """Duplicates, a string, and non-string IDs must each be refused."""
        with pytest.raises(LicenseHistoryError):
            OrganizationSelector.validate_request(bad)

    def test_unknown_format_is_refused(self) -> None:
        """Only json, yaml, and csv are accepted, and the default is all three."""
        assert OrganizationSelector.resolve_formats(None) == ["json", "yaml", "csv"]
        with pytest.raises(LicenseHistoryError):
            OrganizationSelector.resolve_formats(["xml"])


class TestExclusionAndCollection:
    """Prove that excluded organizations receive no license request."""

    def test_discovery_error_excludes_response_data(
        self, fake_mist: FakeMist, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Keep private discovery data out of the operator report and the saved snapshot."""
        service = _service()
        error = ApiOutcome("listMspOrgs", 403, data={"private": "other-account"}, error="refused")
        monkeypatch.setattr(service.access, "discover", lambda: ([ORG_A], [error]))
        result = service.export([ORG_A["org_id"]], ["json"], tmp_path)
        snapshot = json.loads((tmp_path / result.files[0]["filename"]).read_text(encoding="utf-8"))
        expected = [{"operation": "listMspOrgs", "status_code": 403, "error": "refused"}]
        assert result.as_response()["discovery_errors"] == snapshot["discovery_errors"] == expected
        assert {org for _operation, org in fake_mist.calls} == {ORG_A["org_id"]}

    def test_deselected_organization_receives_zero_license_requests(self, fake_mist: FakeMist, tmp_path: Path) -> None:
        """Only the selected organization may reach the two license endpoints."""
        result = _service().export([ORG_A["org_id"]], ["json"], tmp_path)
        assert result.organization_count == 1  # One organization was exported.
        assert {org for _op, org in fake_mist.calls} == {ORG_A["org_id"]}  # No other organization was touched.
        assert {op for op, _org in fake_mist.calls} == {"getOrgLicensesSummary", "getOrgLicensesBySite"}

    def test_failed_and_empty_sources_stay_distinct(self, fake_mist: FakeMist) -> None:
        """A failed read reports failed, and an empty read reports ok with zero records."""
        empty, failed = _service().collector.collect([ORG_B, ORG_C])
        assert empty["manifest"]["complete"] is True  # Empty but whole.
        assert empty["manifest"]["summary"]["status"] == "ok"
        assert failed["manifest"]["summary"]["status"] == "failed"  # Failed, never shown as empty.
        assert failed["manifest"]["complete"] is False
        assert failed["manifest"]["summary"]["http_status"] == 500


class TestWritersAndLossless:
    """Check raw field preservation, UTC dates, and formula safety in every writer."""

    @pytest.fixture
    def written(self, fake_mist: FakeMist, tmp_path: Path) -> dict[str, Path]:
        """Run one export and return the file path for each format."""
        result = _service().export(None, None, tmp_path)
        return {entry["format"]: tmp_path / entry["filename"] for entry in result.files}

    @staticmethod
    def _csv_rows(path: Path) -> list[dict[str, str]]:
        """Read the CSV file as dictionaries for each row."""
        return list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8"))))

    def test_all_three_formats_come_from_one_run(self, written: dict[str, Path]) -> None:
        """One export writes exactly three files, one for each format."""
        assert set(written) == {"json", "yaml", "csv"}
        assert all(path.is_file() for path in written.values())

    def test_unknown_nested_fields_survive_json_and_yaml(self, written: dict[str, Path]) -> None:
        """A future nested field must appear unchanged in JSON and YAML."""
        json_org = json.loads(written["json"].read_text(encoding="utf-8"))["organizations"][0]
        yaml_org = yaml.safe_load(written["yaml"].read_text(encoding="utf-8"))["organizations"][0]
        assert json_org["licenses"][0]["vendor_future_field"] == {"nested": [1, "two"], "flag": True}
        assert yaml_org["licenses"][0]["vendor_future_field"] == {"nested": [1, "two"], "flag": True}
        assert json_org["raw_summary"]["root_future_key"] == "kept"  # Unknown root key stays in the raw summary.

    def test_csv_round_trip_restores_each_subscription(self, written: dict[str, Path]) -> None:
        """raw_json must restore the source record once the derived UTC fields are removed."""
        subscription = next(row for row in self._csv_rows(written["csv"]) if row["record_type"] == "subscription")
        restored = json.loads(subscription["raw_json"])
        for derived in ("start_time_utc", "end_time_utc", "created_time_utc", "modified_time_utc"):
            restored.pop(derived)  # The derived fields are additions, not source fields.
        assert restored == EXTRA_SUB
        assert subscription["mist_order_id"] == "ORD-9"  # Order identifier uses the labeled column.

    def test_csv_unknown_root_fields_survive_in_the_organization_row(self, written: dict[str, Path]) -> None:
        """An unknown root key must remain restorable from the organization row in CSV."""
        organization = next(
            row
            for row in self._csv_rows(written["csv"])
            if row["record_type"] == "organization" and row["org_id"] == ORG_A["org_id"]
        )
        assert (
            json.loads(organization["raw_json"])["raw_summary"]["root_future_key"] == "kept"
        )  # Unknown root key kept.

    def test_utc_text_is_added_and_raw_epoch_kept(self, written: dict[str, Path]) -> None:
        """Each start time has a UTC ISO 8601 text and the raw epoch in its own column."""
        subscription = next(row for row in self._csv_rows(written["csv"]) if row["record_type"] == "subscription")
        assert subscription["start_time_utc"] == "2026-01-01T00:00:00Z"
        assert subscription["start_time_epoch"] == "1767225600"

    def test_formula_leading_name_is_neutralized(self, written: dict[str, Path]) -> None:
        """An organization name that starts with an equals sign must start with an apostrophe in CSV."""
        organization = next(
            row
            for row in self._csv_rows(written["csv"])
            if row["record_type"] == "organization" and row["org_id"] == ORG_A["org_id"]
        )
        assert organization["org_name"] == "'=Alpha Corp"

    def test_empty_organization_keeps_its_row(self, written: dict[str, Path]) -> None:
        """An organization with no licenses still has one organization row with complete status."""
        organization = next(
            row
            for row in self._csv_rows(written["csv"])
            if row["record_type"] == "organization" and row["org_id"] == ORG_B["org_id"]
        )
        assert organization["status"] == "complete"

    def test_failed_organization_reports_status_and_error(self, written: dict[str, Path]) -> None:
        """A failed source appears in the organization row with a generic error."""
        organization = next(
            row
            for row in self._csv_rows(written["csv"])
            if row["record_type"] == "organization" and row["org_id"] == ORG_C["org_id"]
        )
        assert organization["status"] == "incomplete"
        assert "HTTP 500" in organization["error"]


class TestHelpers:
    """Cover the small pure helpers that the writers and the console depend on."""

    @pytest.mark.parametrize(("value", "expected"), [(1767225600, "2026-01-01T00:00:00Z"), ("bad", None), (True, None)])
    def test_epoch_to_utc_text(self, value: Any, expected: str | None) -> None:
        """An integer epoch becomes UTC text, and any other value becomes None."""
        assert epoch_to_utc_text(value) == expected

    def test_formula_guard_leaves_numbers_and_plain_text(self) -> None:
        """Only formula-leading text changes."""
        assert FormulaGuard.safe(-5) == -5
        assert FormulaGuard.safe("plain") == "plain"
        assert FormulaGuard.safe("+1") == "'+1"

    @pytest.mark.parametrize(
        ("answer", "expected"),
        [("", set()), ("2", {1}), ("1, 3", {0, 2}), ("9", None), ("1 1", None), ("x", None)],
    )
    def test_deselection_parser(self, answer: str, expected: set[int] | None) -> None:
        """Typed numbers map to zero-based indexes, and invalid answers return None."""
        assert DeselectionParser.parse(answer, 3) == expected

    def test_deselecting_every_organization_is_refused(self) -> None:
        """The preview refuses a result with no organization, so nothing is read."""
        assert LicenseHistoryConsole._preview([ORG_A, ORG_B], {0, 1}) is None

    def test_eof_at_confirmation_cancels_the_export(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A closed input stream returns the default, which is not YES, so nothing is read."""
        monkeypatch.setattr(InputUtils, "safe_input", lambda *_a, **_k: "")  # Simulates EOF or Ctrl+C.
        assert LicenseHistoryConsole._confirm(2) is False


class TestFileGuard:
    """Refuse download names and locations that the export did not create."""

    def test_generated_name_resolves_inside_the_data_directory(self, tmp_path: Path) -> None:
        """A generated name that exists resolves to its file."""
        name = "mist_org_license_history_20261216T000000Z_1a2b3c4d.json"
        (tmp_path / name).write_text("{}", encoding="utf-8")
        assert LicenseHistoryFiles(tmp_path).resolve_download(name) == (tmp_path / name).resolve()

    @pytest.mark.parametrize("name", ["../secret.json", "config.json", "mist_org_license_history_x.json"])
    def test_other_names_are_refused(self, tmp_path: Path, name: str) -> None:
        """A name outside the generated pattern never resolves."""
        assert LicenseHistoryFiles(tmp_path).resolve_download(name) is None


CHOICE = {"org_id": "org-z", "name": "Zeta", "source": "msp"}  # Organization used by the fidelity tests.


def _ok_outcome(data: Any) -> ApiOutcome:
    """Build a successful API outcome with the given payload."""
    return ApiOutcome("getOrgLicensesSummary", 200, data)


def _csv_organization_row(entry: dict[str, Any]) -> dict[str, str]:
    """Render one organization through the real CSV writer and return its organization row."""
    snapshot = {"schema_version": 1, "organizations": [entry]}  # Minimal snapshot around one organization.
    text = LicenseHistoryWriter.render(snapshot, "csv")  # Real writer, not a fixture.
    rows = list(csv.DictReader(io.StringIO(text)))  # Parse the text the operator receives.
    return next(row for row in rows if row["record_type"] == "organization")


class TestMalformedEntriesAndRawFidelity:
    """Malformed source data must fail the source, keep raw evidence, and survive the CSV round trip."""

    def test_non_object_record_marks_the_summary_failed_and_keeps_raw_values(self) -> None:
        """A non-object list item fails the source, counts as skipped, and stays in the raw root."""
        root = {"licenses": ["oops", {"id": "sub-1"}], "entitled": {}, "summary": {}}  # One item is malformed.
        entry = OrganizationEntryBuilder.build(CHOICE, _ok_outcome(root), ApiOutcome("getOrgLicensesBySite", 200, []))
        summary = entry["manifest"]["summary"]
        assert summary["status"] == "failed"  # Not reported as ok when an item was dropped.
        assert summary["complete"] is False  # The read is incomplete.
        assert summary["skipped_entries"] == {"licenses": 1, "amendments": 0}  # Explicit skipped count.
        assert summary["record_counts"]["licenses"] == 2  # Raw count agrees with the source array.
        assert [record["id"] for record in entry["licenses"]] == ["sub-1"]  # Valid records are still kept.
        assert entry["raw_summary"]["licenses"][0] == "oops"  # The malformed value is preserved raw.
        assert entry["manifest"]["complete"] is False  # The organization is incomplete as a whole.

    def test_csv_restores_the_complete_raw_summary_including_malformed_sections(self) -> None:
        """A malformed known section and an unknown root key both come back from the CSV text."""
        root = {
            "licenses": {"not": "a list"},  # Wrong shape for a record array.
            "usages": [1, 2],  # Wrong shape for a counter map.
            "summary": {"SUB-MAN": 3},  # A well-formed counter map.
            "entitled": {},
            "fully_loaded": {},
            "amendments": [],
            "root_future_key": {"nested": [True]},  # Unknown root key from a future Mist release.
        }
        entry = OrganizationEntryBuilder.build(CHOICE, _ok_outcome(root), ApiOutcome("getOrgLicensesBySite", 200, []))
        row = _csv_organization_row(entry)
        assert json.loads(row["raw_json"])["raw_summary"] == root  # Every raw value restores exactly.
        assert row["status"] == "incomplete"  # The malformed sections are still reported.

    def test_non_object_summary_payload_survives_the_csv_round_trip(self) -> None:
        """A summary that is a list instead of an object keeps its payload in the CSV raw column."""
        entry = OrganizationEntryBuilder.build(
            CHOICE, _ok_outcome([1, "two"]), ApiOutcome("getOrgLicensesBySite", 200, [])
        )
        row = _csv_organization_row(entry)
        assert json.loads(row["raw_json"])["raw_summary"] == {"non_object_payload": [1, "two"]}
        assert entry["manifest"]["summary"]["status"] == "failed"  # A malformed root is never complete.
