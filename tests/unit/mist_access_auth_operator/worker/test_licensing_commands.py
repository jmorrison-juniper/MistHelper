"""Tests that the worker's licensing export writes nothing when any organization read is incomplete.

Mocked collaborators only. Each test replaces the discovery and the Mist reads, so no request leaves the process.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
import requests

from src.interfaces.portals.licensing_comparison.api import ApiOutcome
from src.interfaces.portals.licensing_comparison.export.history.collection import (
    LicenseHistoryCollector,
    OrganizationEntryBuilder,
)
from src.interfaces.portals.licensing_comparison.export.history.service import (
    LicenseHistoryFiles,
    LicenseHistoryService,
)
from src.mist.access.auth.operator.worker import licensing as licensing_module
from src.mist.access.auth.operator.worker.licensing import (
    HANDOFF_MAX_BYTES,
    MAX_INLINE_REPLY_BYTES,
    HandoffWriter,
    LicensingCommands,
)
from src.mist.access.auth.operator.worker.worker import OperatorWorker
from src.mist.access.auth.operator.worker.worker_process import OperatorApiSession
from tests.unit.mist_access_auth_operator.worker.fake_mist_http import FakeHttpResponse, FakeHttpSession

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
    assert reply == {
        "ok": False,
        "reason": "export_incomplete",
        "organization_count": 1,
        "files": [],
        "discovery_errors": [],
    }  # Explicit refusal in the fixed history shape, with no file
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


# Real command path: the SDK runs against mocked HTTP, so no request reaches the network.

MSP_ID = "33333333-3333-3333-3333-333333333333"  # Synthetic MSP that the operator holds
MSP_TWO_ID = "44444444-4444-4444-4444-444444444444"  # Second synthetic MSP for the partial-grant case
ORG_OTHER = "55555555-5555-5555-5555-555555555555"  # Organization that the operator does not hold
PASSWORD = "synthetic-password-not-real"  # Synthetic secret, not a real credential
RAW_MIST_TEXT = "RAW-MIST-LICENSING-MARKER-7d3a"  # Planted Mist body text that must never reach a reply
MSP_ORGS_PATH = f"/api/v1/msps/{MSP_ID}/orgs"  # The grant list of the first MSP


def _self_body(msp_ids: list[str]) -> dict[str, Any]:
    """Return the synthetic self body with one MSP grant per ID."""
    return {
        "id": "aaaaaaaa-0000-0000-0000-00000000000a",
        "email": "operator@example.com",
        "two_factor_required": False,
        "privileges": [{"scope": "msp", "msp_id": msp_id, "role": "admin"} for msp_id in msp_ids],
    }


def _org(org_id: str, name: str = "synthetic-org") -> dict[str, Any]:
    """Return one synthetic Mist organization row as the grant list returns it."""
    return {"id": org_id, "name": name}


def _paging_headers(total: int) -> dict[str, str]:
    """Return the SDK paging headers for one complete page that holds every row."""
    limit = total or 1000  # One page must hold every row, so the limit matches the total.
    return {"X-Page-Limit": str(limit), "X-Page-Page": "1", "X-Page-Total": str(total)}  # Mist paging evidence.


def _routes(listing: list[dict[str, Any]] | None = None, msp_ids: list[str] | None = None) -> dict[str, list[Any]]:
    """Return canned replies for login, the self read, and one grant list per MSP."""
    grants = msp_ids or [MSP_ID]  # One MSP unless the test names more
    routes: dict[str, list[Any]] = {
        "/api/v1/login": [200, {}],  # Password accepted
        "/api/v1/self": [200, _self_body(grants)],  # Identity and grants
    }
    for msp_id in grants:  # Each grant has its own list route
        routes[f"/api/v1/msps/{msp_id}/orgs"] = [200, listing or []]  # Same list for each synthetic MSP
    return routes


def _worker(
    monkeypatch: pytest.MonkeyPatch, routes: dict[str, list[Any]], export_directory: Path
) -> tuple[OperatorWorker, FakeHttpSession]:
    """Log in one synthetic operator through the real worker, with the mocked HTTP session."""
    monkeypatch.delenv("MIST_APITOKEN", raising=False)  # No shared token in the environment
    monkeypatch.delenv("MIST_API_TOKEN", raising=False)  # Same for the alternate name
    replies = {path: FakeHttpResponse(status, body) for path, (status, body) in routes.items()}
    for path, reply in replies.items():  # Mist sends paging evidence with every complete organization list.
        if path.endswith("/orgs") and reply.status_code == 200 and isinstance(reply.json(), list):
            reply.headers = _paging_headers(len(reply.json()))  # One complete page for each synthetic grant.
    fake = FakeHttpSession(replies)
    api = OperatorApiSession(host="api.mist.com", show_cli_notif=False)  # Use the production operator session.
    monkeypatch.setattr(api, "_new_session", lambda: fake)  # Every SDK call goes to the fake
    worker = OperatorWorker(api, export_directory=export_directory)  # The worker under test
    login = worker.handle(
        {
            "op": "login",
            "credentials": {"email": "operator@example.com", "password": PASSWORD, "cloud_host": "api.mist.com"},
        }
    )
    assert login["ok"] is True, login  # The login must succeed before any licensing command runs
    return worker, fake


def _command(worker: OperatorWorker, command: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """Send one fixed licensing command through the worker and return its reply."""
    return worker.handle({"op": "licensing", "command": command, "payload": payload or {}})


def _uuid_for(index: int) -> str:
    """Return a synthetic organization ID for one index."""
    return f"{index:08x}-0000-0000-0000-000000000000"  # Unique, UUID-shaped, synthetic


def test_discovery_timeout_is_refused_without_the_raw_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A Mist request that times out during discovery returns a refusal and never echoes the raw error text."""
    worker, fake = _worker(monkeypatch, _routes([_org(ORG_OTHER)]), tmp_path)  # Login succeeds first

    def raise_timeout(url: str) -> FakeHttpResponse:
        """Simulate a Mist request that never answers before the deadline."""
        raise requests.exceptions.Timeout(RAW_MIST_TEXT)  # Planted text that must not reach the reply

    monkeypatch.setattr(fake, "get", raise_timeout)  # Every later read times out
    reply = _command(worker, "organizations")  # Discovery runs the timed-out read
    assert reply["ok"] is False  # The worker refuses the read
    assert RAW_MIST_TEXT not in json.dumps(reply)  # The raw Mist error never leaves the worker


def test_discovery_connection_error_is_refused_without_the_raw_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dropped Mist connection during discovery returns a refusal and never echoes the raw error text."""
    worker, fake = _worker(monkeypatch, _routes([_org(ORG_OTHER)]), tmp_path)  # Login succeeds first

    def raise_connection_error(url: str) -> FakeHttpResponse:
        """Simulate a Mist connection that drops before any reply."""
        raise requests.exceptions.ConnectionError(RAW_MIST_TEXT)  # Planted text that must not reach the reply

    monkeypatch.setattr(fake, "get", raise_connection_error)  # Every later read loses its connection
    reply = _command(worker, "organizations")  # Discovery runs the dropped read
    assert reply["ok"] is False  # The worker refuses the read
    assert RAW_MIST_TEXT not in json.dumps(reply)  # The raw Mist error never leaves the worker


def test_discovery_above_the_inline_bound_is_handed_off_whole(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A grant list larger than 64 KiB is written in full to one handoff file, and the reply names only that file."""
    listing = [_org(_uuid_for(index), "n" * 150) for index in range(600)]  # About 110 KiB of grants
    assert len(json.dumps(listing)) > MAX_INLINE_REPLY_BYTES  # The precondition that makes this case real
    worker, _ = _worker(monkeypatch, _routes(listing), tmp_path)
    reply = _command(worker, "organizations")
    assert reply == {"ok": True, "reason": "handoff", "kind": "discovery", "handoff": reply["handoff"]}  # Metadata only
    assert str(tmp_path) not in json.dumps(reply)  # No absolute path leaves the worker
    handoff_files = list(tmp_path.iterdir())  # Everything in the private directory
    assert [path.name for path in handoff_files] == [reply["handoff"]]  # Exactly the named file
    body = json.loads(handoff_files[0].read_text(encoding="utf-8"))  # The complete snapshot
    assert len(body["organizations"]) == 600  # Not one organization was cut
    assert body["organizations"][-1]["org_id"] == _uuid_for(599)  # The last row survives


@pytest.mark.parametrize(
    ("failing_path", "status", "expected_reason"),
    [
        ("/api/v1/self", 403, "profile_refused"),  # The profile read was refused
        (MSP_ORGS_PATH, 403, "grant_list_refused"),  # The grant list was refused
        (MSP_ORGS_PATH, 500, "grant_list_refused"),  # The grant list failed on the Mist side
        (MSP_ORGS_PATH, 429, "grant_list_refused"),  # The grant list stayed rate limited after one retry
    ],
)
def test_any_discovery_error_refuses_the_organization_list(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failing_path: str,
    status: int,
    expected_reason: str,
) -> None:
    """A failed discovery read refuses the whole list, so a partial grant list is never reported as complete."""
    monkeypatch.setattr(time, "sleep", lambda seconds: None)  # The 429 retry wait is not needed in a test
    worker, fake = _worker(monkeypatch, _routes([_org(_uuid_for(1))]), tmp_path)
    fake.routes[failing_path] = FakeHttpResponse(status, {"detail": RAW_MIST_TEXT})  # Fails after login
    reply = _command(worker, "organizations")
    assert reply["ok"] is False and reply["reason"] == expected_reason  # Refused with a fixed reason
    assert reply["organizations"] == []  # No partial list is returned
    assert [error["status_code"] for error in reply["discovery_errors"]] == [status]  # Evidence only
    assert RAW_MIST_TEXT not in json.dumps(reply)  # No raw Mist body leaves the worker
    assert list(tmp_path.iterdir()) == []  # Nothing is written


def test_one_failed_msp_grant_refuses_the_list_even_when_another_grant_succeeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first MSP lists its organizations, but the second MSP is refused, so no partial list is returned."""
    monkeypatch.setattr(time, "sleep", lambda seconds: None)  # No retry wait in a test
    worker, fake = _worker(monkeypatch, _routes([_org(_uuid_for(1))], [MSP_ID, MSP_TWO_ID]), tmp_path)
    fake.routes[f"/api/v1/msps/{MSP_TWO_ID}/orgs"] = FakeHttpResponse(403, {})  # The second grant is refused
    reply = _command(worker, "organizations")
    assert reply["reason"] == "grant_list_refused" and reply["organizations"] == []  # Not a partial list


def test_more_than_2000_organizations_survive_a_complete_handoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every granted organization above 2000 is kept in one complete handoff file, with no count cap."""
    count = 2001  # One above the former limit, which no longer applies
    listing = [_org(_uuid_for(index), f"org-{index}") for index in range(count)]  # Synthetic grants
    worker, _ = _worker(monkeypatch, _routes(listing), tmp_path)
    reply = _command(worker, "organizations")
    assert reply["ok"] is True and reply["reason"] == "handoff"  # Handed off, never refused for count
    handoff_files = list(tmp_path.iterdir())  # The private directory holds only the handoff
    assert [path.name for path in handoff_files] == [reply["handoff"]]  # Exactly the named file
    body = json.loads(handoff_files[0].read_text(encoding="utf-8"))  # The complete snapshot
    assert len(body["organizations"]) == count  # No organization was trimmed
    assert body["organizations"][-1]["org_id"] == _uuid_for(count - 1)  # The last grant survived


def test_handoff_above_16_mib_is_refused_and_nothing_is_written(tmp_path: Path) -> None:
    """A reply larger than the handoff bound returns handoff_too_large and leaves no file behind."""
    oversized = {
        "ok": True,
        "reason": "organizations",
        "organizations": [{"org_id": _uuid_for(1), "name": "x" * (HANDOFF_MAX_BYTES + 1), "source": "msp"}],
        "discovery_errors": [],
    }  # One name just over the bound
    assert HandoffWriter(tmp_path).write("discovery", oversized) == {"ok": False, "reason": "handoff_too_large"}
    assert list(tmp_path.iterdir()) == []  # No oversized or partial file remains


def test_large_refusal_stays_inline_and_writes_no_handoff(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A refusal above the inline bound keeps its reason and writes no handoff file."""
    monkeypatch.setattr(time, "sleep", lambda seconds: None)  # No retry wait in a test
    worker, fake = _worker(monkeypatch, _routes([_org(_uuid_for(1))]), tmp_path)
    fake.routes[MSP_ORGS_PATH] = FakeHttpResponse(500, {"detail": RAW_MIST_TEXT})  # One failed grant
    monkeypatch.setattr(
        licensing_module,
        "discovery_refusal_reason",
        lambda errors: "grant_list_refused" + "x" * MAX_INLINE_REPLY_BYTES,  # Forces a huge refusal reason
    )  # Only the refusal text is made large, so the test stays small
    reply = _command(worker, "organizations")
    assert reply == {"ok": False, "reason": "reply_too_large"}  # Refused inline by the worker bound, not handed off
    assert list(tmp_path.iterdir()) == []  # No file was written for a refusal


def test_history_refusal_path_is_unchanged_by_the_handoff_rule(tmp_path: Path) -> None:
    """A history reply is never handed off, so its fixed shape is returned as it is."""
    reply = LicensingCommands(object(), tmp_path).run("history_export", {"selected_ids": [], "formats": ["csv"]})
    assert reply["ok"] is False and reply["reason"] == "export_refused"  # Selection refused before any read
    assert list(tmp_path.iterdir()) == []  # No handoff or export file


def test_failed_handoff_rename_leaves_no_partial_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A rename that fails removes the temporary file, and the reply is an explicit refusal."""

    def failing_replace(source: Any, target: Any) -> None:
        """Simulate a rename failure after the temporary file is written."""
        raise OSError("synthetic rename failure")  # The write is interrupted here

    monkeypatch.setattr(licensing_module.os, "replace", failing_replace)  # Only this test sees the failure
    small = {"ok": True, "reason": "organizations", "organizations": [], "discovery_errors": []}
    assert HandoffWriter(tmp_path).write("discovery", small) == {"ok": False, "reason": "export_incomplete"}
    assert list(tmp_path.iterdir()) == []  # The temporary file is removed too


def test_comparison_refuses_an_ungranted_organization_without_reading_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A selected organization outside the complete grant list is refused before any read of that organization."""
    worker, fake = _worker(monkeypatch, _routes([_org(_uuid_for(1))]), tmp_path)
    reply = _command(
        worker, "comparison", {"organization_ids": [ORG_OTHER], "manual_rows": [], "purchased_amounts": {}}
    )
    assert reply == {"ok": False, "reason": "comparison_refused", "status": 403, "error": "Organization not granted."}
    assert not any(ORG_OTHER in path for _, path in fake.calls)  # The excluded organization was never read


def test_comparison_refuses_when_discovery_failed_and_reads_no_organization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed grant list refuses the comparison, so the selected organization is never read."""
    monkeypatch.setattr(time, "sleep", lambda seconds: None)  # No retry wait in a test
    worker, fake = _worker(monkeypatch, _routes([_org(_uuid_for(1))]), tmp_path)
    fake.routes[MSP_ORGS_PATH] = FakeHttpResponse(500, {})  # Discovery fails after login
    reply = _command(worker, "comparison", {"organization_ids": [_uuid_for(1)], "manual_rows": []})
    assert reply == {"ok": False, "reason": "grant_list_refused", "status": 502, "result": None}
    assert not any(_uuid_for(1) in path for _, path in fake.calls)  # The organization was never read


def _history_routes(summary_status: int = 200, usage_status: int = 200) -> dict[str, list[Any]]:
    """Return canned replies for one granted organization with the two license reads."""
    routes = _routes([_org(ORG_ID)])  # The operator holds ORG_ID through the MSP
    routes[f"/api/v1/orgs/{ORG_ID}/licenses"] = [summary_status, {"licenses": [], "amendments": []}]  # Summary read
    routes[f"/api/v1/orgs/{ORG_ID}/licenses/usages"] = [usage_status, []]  # Site usage read
    return routes


def test_complete_history_export_writes_one_file_and_returns_metadata_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every read is whole, so one CSV is written and the reply names its size but not its path."""
    worker, _ = _worker(monkeypatch, _history_routes(), tmp_path)
    reply = _command(worker, "history_export", {"selected_ids": [ORG_ID], "formats": ["csv"]})
    assert reply["ok"] is True and reply["reason"] == "history_exported"  # Success marker
    assert [entry["format"] for entry in reply["files"]] == ["csv"]  # One requested format
    written = tmp_path / reply["files"][0]["filename"]  # The file the worker wrote
    assert reply["files"][0]["bytes"] == written.stat().st_size  # The size matches the file
    assert str(tmp_path) not in json.dumps(reply)  # No path in the reply


@pytest.mark.parametrize(("summary_status", "usage_status"), [(403, 200), (429, 200), (500, 200), (200, 403)])
def test_incomplete_license_read_writes_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, summary_status: int, usage_status: int
) -> None:
    """A refused, rate-limited, or failed summary or site read makes the export incomplete, with zero files."""
    monkeypatch.setattr(time, "sleep", lambda seconds: None)  # The 429 retry wait is not needed in a test
    worker, _ = _worker(monkeypatch, _history_routes(summary_status, usage_status), tmp_path)
    reply = _command(worker, "history_export", {"selected_ids": [ORG_ID], "formats": ["json", "csv"]})
    assert reply == {
        "ok": False,
        "reason": "export_incomplete",
        "organization_count": 1,
        "files": [],
        "discovery_errors": [],
    }  # Explicit refusal in the fixed shape
    assert list(tmp_path.iterdir()) == []  # No partial file exists


def test_history_export_refuses_a_failed_discovery_before_any_organization_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A discovery error stops the export before any license read and before any file is written."""
    monkeypatch.setattr(time, "sleep", lambda seconds: None)  # No retry wait in a test
    worker, fake = _worker(monkeypatch, _history_routes(), tmp_path)
    fake.routes[MSP_ORGS_PATH] = FakeHttpResponse(500, {})  # Discovery fails after login
    reply = _command(worker, "history_export", {"selected_ids": [ORG_ID], "formats": ["csv"]})
    assert reply["ok"] is False and reply["reason"] == "grant_list_refused"  # Refused, not partial
    assert reply["files"] == [] and reply["discovery_errors"]  # The evidence stays visible, no file
    assert not any(f"/orgs/{ORG_ID}/licenses" in path for _, path in fake.calls)  # No license read happened
    assert list(tmp_path.iterdir()) == []  # Nothing is written


def test_failed_second_format_removes_the_first_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_mist_reads: None
) -> None:
    """A write that fails after the first format removes that first file, so no partial export remains."""
    entries = _entries_with(_good_outcome("summary"), _good_outcome("site_usage"))  # Both reads whole
    monkeypatch.setattr(LicenseHistoryCollector, "collect", lambda self, organizations: entries)  # Synthetic reads
    original_write_one = LicenseHistoryFiles._write_one  # The real single-format writer
    attempts: list[str] = []  # Formats in the order they were attempted

    def flaky_write_one(self: LicenseHistoryFiles, snapshot: dict[str, Any], file_format: str, base_name: str) -> Any:
        """Write the first format, then fail on the second."""
        attempts.append(file_format)  # Record the attempt
        if len(attempts) == 2:  # The second write fails
            raise OSError("synthetic disk failure")  # Simulated failure
        return original_write_one(self, snapshot, file_format, base_name)  # The first format is real

    monkeypatch.setattr(LicenseHistoryFiles, "_write_one", flaky_write_one)
    reply = LicensingCommands(object(), tmp_path).run(
        "history_export", {"selected_ids": [ORG_ID], "formats": ["json", "csv"]}
    )
    assert reply == {
        "ok": False,
        "reason": "export_incomplete",
        "organization_count": 1,
        "files": [],
        "discovery_errors": [],
    }  # Explicit refusal in the fixed shape
    assert attempts == ["json", "csv"]  # Both formats were attempted
    assert list(tmp_path.iterdir()) == []  # The first file was removed with the failed attempt
