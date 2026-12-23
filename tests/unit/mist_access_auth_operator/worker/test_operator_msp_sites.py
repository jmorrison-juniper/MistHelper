"""Verify the worker's MSP organization boundary with synthetic Mist responses."""

from __future__ import annotations

import logging
from typing import Any

import mistapi.__logger as sdk_logging
import pytest
import requests

from src.interfaces.portals.licensing_comparison.api import ApiOutcome, MistApiRequester
from src.interfaces.portals.licensing_comparison.service import LicensingComparisonService
from src.mist.access.auth.operator.worker.worker import MSP_SITE_READ_TIMEOUT_SECONDS
from src.mist.access.auth.operator.worker.worker_process import PrivateReadSession
from tests.unit.mist_access_auth_operator.worker.fake_mist_http import FakeHttpResponse, FakeHttpSession, block_network
from tests.unit.mist_access_auth_operator.worker.test_operator_worker import (
    OPERATOR_A_USER,
    ORG_A,
    ORG_B,
    _in_process_worker,
    _login,
    _operator_routes,
    _sites,
)

MSP_ID = "dddddddd-0000-0000-0000-00000000000d"


def test_private_reads_restore_output_policy(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    """Neither a rejected request nor a successful error body may expose a URL or configuration."""
    block_network(monkeypatch)
    monkeypatch.delenv("MIST_APITOKEN", raising=False)
    monkeypatch.delenv("MIST_API_TOKEN", raising=False)
    monkeypatch.setattr(sdk_logging.console, "level", 0)
    logger = logging.getLogger("mistapi")
    monkeypatch.setattr(logger, "disabled", True)
    caplog.set_level(logging.DEBUG)
    api = PrivateReadSession(host="api.mist.com", show_cli_notif=False)
    path = "/api/v1/private-path"
    fake = FakeHttpSession({})
    monkeypatch.setattr(api, "_session", fake)
    for status in (403, 200):
        fake.routes[path] = FakeHttpResponse(status, {"error": "private-body"})
        logger.disabled, sdk_logging.console.level = False, 50  # Model a later SDK configuration change.
        response = api.mist_get(path)
        assert response.status_code == status
        assert logger.disabled and sdk_logging.console.level == 0
    assert fake.calls == [("GET", path), ("GET", path)]
    streams = capsys.readouterr()
    assert "private-" not in streams.out + streams.err + caplog.text


def _msp_worker(monkeypatch: pytest.MonkeyPatch) -> tuple[Any, Any]:
    """Create an authenticated worker with an MSP grant and no direct organization grant."""
    routes = _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1))  # Keep the requested site's synthetic response.
    routes["/api/v1/self"][1]["privileges"] = [
        {"scope": "msp", "msp_id": MSP_ID, "role": "read"}
    ]  # Remove the direct grant so only MSP discovery can permit the read.
    worker, fake = _in_process_worker(monkeypatch, routes)  # Keep the SDK and network isolated from Mist.
    assert _login(worker)["ok"] is True  # Establish the identity before testing the authorization boundary.
    return worker, fake  # Return the request recorder for negative checks.


def test_complete_msp_discovery_permits_only_a_granted_site_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """Allow a site read when complete MSP discovery contains the requested organization."""
    worker, fake = _msp_worker(monkeypatch)  # The worker has no direct organization grant.
    choices = [{"org_id": ORG_A, "name": "Lab", "source": "msp"}]  # One verified synthetic MSP organization.
    monkeypatch.setattr(
        LicensingComparisonService, "discover_organizations", lambda _self: (choices, [])
    )  # Simulate the complete discovery contract.
    before = len(fake.calls)  # Exclude the synthetic login from read-only assertions.
    reply = worker.handle({"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}})
    assert reply["ok"] is True  # The worker permits the organization that discovery returned.
    assert reply["data"] == [{"id": _sites(1)[0]["id"], "name": _sites(1)[0]["name"]}]
    assert fake.calls[before:] == [("GET", f"/api/v1/orgs/{ORG_A}/sites")]  # No write is sent.


@pytest.mark.parametrize(
    ("choices", "errors"),
    [
        ([], []),
        ([{"org_id": ORG_B, "name": "Other", "source": "msp"}], []),
        (
            [{"org_id": ORG_A, "name": "Lab", "source": "msp"}],
            [ApiOutcome("listMspOrgs", 500, error="Discovery failed.")],
        ),
    ],
)
def test_incomplete_or_foreign_msp_discovery_never_reads_sites(
    monkeypatch: pytest.MonkeyPatch, choices: list[dict[str, str]], errors: list[ApiOutcome]
) -> None:
    """A missing grant or any discovery failure prevents the organization site read."""
    worker, fake = _msp_worker(monkeypatch)  # The worker depends on MSP discovery for this organization.
    monkeypatch.setattr(
        LicensingComparisonService, "discover_organizations", lambda _self: (choices, errors)
    )  # Return the selected incomplete or foreign snapshot.
    before = len(fake.calls)  # Record the point after the synthetic login.
    reply = worker.handle({"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}})
    assert reply["ok"] is False  # A partial or foreign snapshot cannot grant access.
    assert fake.calls[before:] == []  # No site read or write occurs after the refusal.


@pytest.mark.parametrize("complete", [True, False])
def test_real_sdk_msp_snapshot_controls_the_site_read(monkeypatch: pytest.MonkeyPatch, complete: bool) -> None:
    """Require actual SDK discovery and complete page evidence before the site read."""
    monkeypatch.setattr(MistApiRequester, "_pace", lambda _self: None)  # Keep rate-limit state outside this test.
    worker, fake = _msp_worker(monkeypatch)  # Keep the verified session and the transport synthetic.
    path = f"/api/v1/msps/{MSP_ID}/orgs"  # The exact documented MSP organization endpoint.
    response = FakeHttpResponse(200, [{"id": ORG_A, "name": "Lab"}])  # One synthetic MSP organization.
    if complete:  # Missing pagination evidence must never authorize the destination.
        response.headers = {"X-Page-Total": "1", "X-Page-Limit": "1", "X-Page-Page": "1"}
    fake.routes[path] = response  # The real SDK receives this response without network access.
    before = len(fake.calls)  # Exclude the earlier login from request assertions.
    reply = worker.handle({"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}})
    calls = fake.calls[before:]  # Retain the exact read sequence.
    assert calls[:2] == [("GET", "/api/v1/self"), ("GET", path)]  # Discovery uses the authenticated session.
    if complete:  # Complete evidence authorizes only the selected organization.
        assert reply["ok"] is True
        assert calls[2:] == [("GET", f"/api/v1/orgs/{ORG_A}/sites")]
    else:  # Incomplete evidence must stop before any site request.
        assert reply == {"ok": False, "reason": "msp_discovery_incomplete"}
        assert calls[2:] == []


@pytest.mark.parametrize("profile_id", [None, 42, "cccccccc-0000-0000-0000-00000000000c"])
def test_changed_or_invalid_profile_never_reads_msp_organizations(
    monkeypatch: pytest.MonkeyPatch, profile_id: Any
) -> None:
    """Reject missing, malformed, or foreign identities before any MSP organization request."""
    monkeypatch.setattr(MistApiRequester, "_pace", lambda _self: None)  # Keep the test free of pacing side effects.
    worker, fake = _msp_worker(monkeypatch)  # Authenticate the original synthetic identity.
    profile = fake.routes["/api/v1/self"].json()  # Change the later profile read only.
    if profile_id is None:  # Model a missing identity separately from an invalid value.
        del profile["id"]
    else:
        profile["id"] = profile_id
    before = len(fake.calls)  # Exclude login requests from the scope check.
    reply = worker.handle({"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}})
    assert reply == {"ok": False, "reason": "msp_discovery_incomplete"}  # No identity mismatch grants access.
    assert fake.calls[before:] == [("GET", "/api/v1/self")]  # No MSP or site read follows the refusal.


def test_msp_site_read_uses_the_bounded_discovery_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the worker time for discovery and the site read without changing other deadlines."""
    worker, _fake = _msp_worker(monkeypatch)  # This operator has MSP access and no direct organization grant.
    site_read = {"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}}  # A discovery-dependent read.
    assert worker._deadline_for(site_read) == MSP_SITE_READ_TIMEOUT_SECONDS  # Permit discovery plus the site read.
    assert worker._deadline_for({"op": "read", "name": "self"}) == 20.0  # Other reads retain their deadline.


@pytest.mark.parametrize("status", [403, 500])
def test_msp_http_failure_never_reads_sites(monkeypatch: pytest.MonkeyPatch, status: int) -> None:
    """HTTP 4xx and 5xx discovery failures cannot authorize an organization."""
    monkeypatch.setattr(MistApiRequester, "_pace", lambda _self: None)  # Keep the test transport synthetic.
    worker, fake = _msp_worker(monkeypatch)  # The worker needs MSP discovery for this organization.
    path = f"/api/v1/msps/{MSP_ID}/orgs"  # Fail only the organization list.
    fake.routes[path] = FakeHttpResponse(status, {})  # Simulate the selected upstream HTTP failure.
    before = len(fake.calls)  # Exclude authentication from the request check.
    reply = worker.handle({"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}})
    assert reply == {"ok": False, "reason": "msp_discovery_incomplete"}  # No error body reaches the caller.
    assert fake.calls[before:] == [("GET", "/api/v1/self"), ("GET", path)]  # No organization site read occurs.


@pytest.mark.parametrize("failure", [requests.ConnectionError, requests.Timeout])
def test_msp_connection_failure_never_reads_sites(monkeypatch: pytest.MonkeyPatch, failure: type[Exception]) -> None:
    """Connection errors and timeouts cannot authorize an organization."""
    monkeypatch.setattr(MistApiRequester, "_pace", lambda _self: None)  # Keep the test transport synthetic.
    worker, fake = _msp_worker(monkeypatch)  # The worker needs MSP discovery for this organization.
    path = f"/api/v1/msps/{MSP_ID}/orgs"  # Fail only the organization list.
    original_get = fake.get  # Preserve the successful synthetic self request.
    failed_paths: list[str] = []  # Record the failed transport target without sending a request.

    def fail_msp_get(url: str) -> FakeHttpResponse:
        """Fail the MSP request and preserve every other synthetic response."""
        if url.endswith(path):  # The selected MSP endpoint is the only failed operation.
            failed_paths.append(path)  # Record the attempted organization discovery.
            raise failure("Synthetic transport failure")  # Model a connection error or timeout.
        return original_get(url)  # All other paths retain their synthetic response.

    monkeypatch.setattr(fake, "get", fail_msp_get)  # Route SDK GET requests through the selected failure.
    before = len(fake.calls)  # Exclude authentication from the request check.
    reply = worker.handle({"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}})
    assert reply == {"ok": False, "reason": "msp_discovery_incomplete"}  # No exception text reaches the caller.
    assert failed_paths == [path]  # The real SDK attempted the selected MSP read once.
    assert fake.calls[before:] == [("GET", "/api/v1/self")]  # No organization site read occurs.
