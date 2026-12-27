"""Exercise the campus preview through the real portal registration and CSRF checks."""

import json
import re
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import pytest
from flask import Flask
from flask.testing import FlaskClient
from playwright.sync_api import Page, expect
from werkzeug.serving import make_server

from src.interfaces.portals.licensing_comparison.export.operator_access.operator_routes import RUNTIME_KEY
from src.mist.access.auth.operator.sessions.browser_attempts.identity import cookie_name_for_port
from src.mist.access.auth.operator.sessions.session_store import SESSION_COOKIE_NAME as BASE_SESSION_COOKIE_NAME
from src.mist.access.auth.operator.worker.campus.composition import CampusReads
from src.mist.access.auth.operator.worker.campus.staging.commands import SwitchCommands
from tests.integration.campus_clone.resources import test_switch_staging as staging
from tests.integration.campus_clone.resources.test_dispatch import (
    build_client,
    dual_profile_client,
    linked_client,
    mapping_client,
    policy_client,
    private_client,
    router_client,
)
from tests.integration.web_portal.licensing_comparison.access.test_operator_routes import SyntheticLicensingWorker

SESSION_COOKIE_NAME = cookie_name_for_port(8055, BASE_SESSION_COOKIE_NAME)  # Port-scoped cookie name the portal reads
PAGE = "/operations/campus-clone"


@pytest.fixture
def private_storage(monkeypatch: pytest.MonkeyPatch) -> None:
    """Supply only the Windows ACL evidence. Keep the real owner and mode checks."""
    owner = "S-1-5-21-1"
    rules = [{"sid": owner, "allowed": True, "rights": 1}]
    document = {"current": owner, "owner": owner, "null_dacl": False, "rules": rules}
    monkeypatch.setattr(staging.BackupAccess, "windows_document", Mock(return_value=document))


@pytest.fixture
def switch_cloud(
    flask_app: Flask, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, private_storage: None
) -> staging.Cloud:
    """Run the actual selection and review contracts over serialized synthetic SDK replies."""
    cloud = staging.Cloud(tmp_path)
    reads = CampusReads(cloud.session, cloud.identity)
    switches = SwitchCommands(cloud.staging)
    service = flask_app.extensions[RUNTIME_KEY].bridge.service

    def dispatch(token: str, message: dict[str, object]) -> dict[str, object]:
        """Check the original operator before using the fixture's single command processor."""
        assert service.status(token)["signed_in"] is True
        commands = reads if message["op"] == "campus" else switches
        return json.loads(json.dumps(commands.run(message)))

    monkeypatch.setattr(service, "run_campus", dispatch, raising=False)
    return cloud


def switch_fields() -> dict[str, str]:
    """Use the same lab scope and allocation as the SDK contract."""
    return {
        "switch": "review",
        "msp": staging.MSP,
        "source_org": staging.PROD,
        "source_site": staging.WEST,
        "destination_org": staging.LAB,
        "destination_site": staging.EAST,
        "name": staging.REQUEST.name,
        "sources": staging.POOL.sources,
        "pool": staging.POOL.pool,
        "protected": staging.POOL.protected,
    }


def decision_fields(client: FlaskClient, operation: str = "review") -> dict[str, str]:
    """Only a rendered review can supply the two hidden decision fields."""
    proofs = form_proofs(client.get(PAGE).data)
    review = client.post(PAGE, data={**switch_fields(), **proofs, "switch": operation})
    assert review.status_code == 200 and review.cache_control.no_store is True
    assert b"Production" in review.data and b"172.20.1.0/24" in review.data
    if operation == "pair_review":
        assert b"172.20.1.2" in review.data and b"Create two unattached templates" in review.data
        assert b"One can succeed without the other" in review.data
    fields = {
        key: re.findall(rf'name="{key}" value="([^"]+)"'.encode(), review.data)[0].decode()
        for key in ("reference", "review_proof")
    }
    return {**proofs, **fields, "switch": "apply", "answer": "CONFIRM"}


@pytest.mark.parametrize("case", ["confirm", "cancel", "proof", "scope", "body"])
def test_site_confirmation_limits(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str
) -> None:
    """Do not accept another review type, user-selected associations, or an inexact confirmation."""
    client, _ = operator_client
    fields = decision_fields(client, "site_review")
    if case == "cancel":
        fields["switch"] = "cancel"
    elif case == "confirm":
        fields["answer"] = case
    elif case == "scope":
        fields["reference"] = fields["reference"].replace("site-", "pair-")
    elif case == "body":
        fields["gatewaytemplate_id"] = staging.OTHER
    else:
        fields["review_proof"] = "invalid"
    reply = client.post(PAGE, data=fields)
    if case in ("confirm", "cancel"):
        assert reply.status_code == 200 and b"Canceled" in reply.data
        replay = client.post(PAGE, data={**fields, "switch": "apply", "answer": "CONFIRM"})
        assert b"Created and verified" not in replay.data
    else:
        assert reply.status_code in (400, 403, 422)
    switch_cloud.session.mist_post.assert_not_called()


def test_source_template_usage(operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud) -> None:
    """Show both counts without naming other sites in the review."""
    client, _ = operator_client
    other = "53e47ff8-9941-4381-9edd-d9f6533b10cb"
    switch_cloud.source_sites.append(
        {"id": other, "org_id": staging.PROD, "name": "private-site", "networktemplate_id": staging.FLOOR}
    )
    fields = {**switch_fields(), **form_proofs(client.get(PAGE).data), "switch": "pair_review"}
    reply = client.post(PAGE, data=fields)
    assert reply.status_code == 200 and b"campus-switch-apply" in reply.data
    assert b"Direct source sites for the switch template: 2. Other sites without the field: 0." in reply.data
    assert b"Direct source sites for the gateway template: 1. Other sites without the field: 1." in reply.data
    assert b"The site list does not show inherited use at other sites." in reply.data
    assert b"The lab check covers reported direct assignments only." in reply.data
    assert other.encode() not in reply.data and b"private-site" not in reply.data
    switch_cloud.session.mist_post.assert_not_called()


def test_lab_site_assignment_change(operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud) -> None:
    """Block a stale paired approval without revealing the other lab site."""
    client, _ = operator_client
    site = {"id": "53e47ff8-9941-4381-9edd-d9f6533b10cb", "org_id": staging.LAB, "name": "private-lab"}
    switch_cloud.lab_sites.append(site)
    fields = decision_fields(client, "pair_review")
    site["gatewaytemplate_id"] = None
    reply = client.post(PAGE, data=fields)
    assert b"Gateway: Skipped" in reply.data
    assert site["id"].encode() not in reply.data and b"private-lab" not in reply.data
    switch_cloud.session.mist_post.assert_not_called()


def test_late_inheritance(operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud) -> None:
    """Do not offer another submission when the lab inherits the switch during verification."""
    client, _ = operator_client
    fields = decision_fields(client, "pair_review")

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Keep the direct assignment empty while the derived list changes."""
        reply = switch_cloud.read(uri, query)
        if uri == f"{staging.DESTINATION}/{staging.NEW}":
            switch_cloud.lab_derived.append({"id": staging.NEW, "org_id": staging.LAB})
        return reply

    switch_cloud.session.mist_get.side_effect = read
    reply = client.post(PAGE, data=fields)
    assert reply.status_code == 200 and b"Do not submit again" in reply.data
    assert b"Gateway: Skipped" in reply.data and b"Created and verified" not in reply.data
    assert client.post(PAGE, data=fields).status_code == 422
    assert switch_cloud.session.mist_post.call_count == 1


@pytest.mark.parametrize("case", ["profile", "matching", "conflict", "snooping"])
def test_refused_template_review(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str
) -> None:
    """Show the failed check without an approval form or private configuration."""
    client, _ = operator_client
    if case == "profile":
        switch_cloud.detail["port_usages"] = {"private-marker": {"mode": "dynamic"}}
        expected = b"source switch port_usages"
    elif case == "snooping":
        switch_cloud.detail["dhcp_snooping"] = {"enabled": True, "all_networks": False, "networks": ["private-marker"]}
        expected = b"dhcp_snooping"
    elif case == "matching":
        switch_cloud.detail["switch_matching"] = {"rules": ["private-marker"]}
        expected = b"source switch_matching"
    else:
        switch_cloud.target.append({"name": "LAB-Floor", "id": staging.OTHER, "org_id": staging.LAB})
        expected = b"destination switch template name"
    fields = {**switch_fields(), **form_proofs(client.get(PAGE).data)}
    reply = client.post(PAGE, data=fields)
    assert reply.status_code == 422 and expected in reply.data
    assert b"private-marker" not in reply.data and b"campus-switch-apply" not in reply.data
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("server", ["10.0.0.123", "10.1.0.123", "private-marker.invalid"])
def test_gateway_time_server_review(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, server: str
) -> None:
    """Show only a verified translation and never send a time server name to a resolver."""
    client, _ = operator_client
    switch_cloud.gateway.update(ntp_servers=[server], ntpOverride=True)
    fields = {**switch_fields(), **form_proofs(client.get(PAGE).data), "switch": "gateway_review", "sources": "auto"}
    reply = client.post(PAGE, data=fields)
    assert server.encode() not in reply.data
    if server == "10.0.0.123":
        assert reply.status_code == 200 and b"172.20.1.123" in reply.data
        assert b"ntpOverride" in reply.data and b"campus-switch-apply" in reply.data
    else:
        assert reply.status_code == 422 and b"campus-switch-apply" not in reply.data
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("drift", [False, True])
def test_gateway_tenant_review(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, drift: bool
) -> None:
    """Display the translated tenant and require an unchanged source before confirmation."""
    client, _ = operator_client
    addresses = ["10.0.0.12", "10.0.0.64/26"]
    switch_cloud.gateway["networks"][0]["tenants"] = {"printers": {"addresses": addresses}}
    proofs = form_proofs(client.get(PAGE).data)
    review = client.post(PAGE, data={**switch_fields(), **proofs, "switch": "gateway_review", "sources": "auto"})
    assert review.status_code == 200 and b"printers" in review.data
    assert b"172.20.1.12" in review.data and b"172.20.1.64/26" in review.data
    assert b"10.0.0.12" not in review.data and b"10.0.0.64/26" not in review.data
    fields = {
        key: re.findall(rf'name="{key}" value="([^"]+)"'.encode(), review.data)[0].decode()
        for key in ("reference", "review_proof")
    }
    if drift:
        addresses.reverse()
    reply = client.post(PAGE, data={**proofs, **fields, "switch": "apply", "answer": "CONFIRM"})
    assert reply.status_code == 200 and (b"Created and verified" in reply.data) == (not drift)
    assert switch_cloud.session.mist_post.call_count == int(not drift)
    if not drift:
        matches = switch_cloud.gateways[-1]["networks"][0]["tenants"]
        assert matches == {"printers": {"addresses": ["172.20.1.12", "172.20.1.64/26"]}}


@pytest.mark.parametrize("server", ["10.0.0.67", "192.0.2.67", "private.invalid"])
def test_gateway_relay_review(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, server: str
) -> None:
    """Do not offer confirmation for a relay without an exact reviewed host translation."""
    client, _ = operator_client
    relay = {"type": "relay", "type6": "none", "servers": [server], "server_id_override": True}
    switch_cloud.gateway["dhcpd_config"] = {"enabled": True, "users": relay}
    fields = {**switch_fields(), **form_proofs(client.get(PAGE).data), "switch": "gateway_review", "sources": "auto"}
    reply = client.post(PAGE, data=fields)
    assert server.encode() not in reply.data
    if server == "10.0.0.67":
        assert reply.status_code == 200 and b"172.20.1.67" in reply.data
        assert b"server_id_override" in reply.data and b"campus-switch-apply" in reply.data
    else:
        assert reply.status_code == 422 and b"campus-switch-apply" not in reply.data
        if server == "private.invalid":
            assert b"Check dhcpd_config" in reply.data
    switch_cloud.session.mist_post.assert_not_called()


def test_aggregate_route_review(operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud) -> None:
    """Use the device exclusion for both the network and the dependent switch aggregate."""
    client, _ = operator_client
    switch_cloud.devices[staging.EAST][0]["aggregate_routes"] = {"172.20.1.128/25": {"discard": True}}
    instance = {"networks": ["users"], "aggregate_routes": {"10.0.0.128/25": {"metric": 4294967295}}}
    switch_cloud.detail["vrf_instances"] = {"users": instance}
    review = client.post(PAGE, data={**switch_fields(), **form_proofs(client.get(PAGE).data)})
    assert review.status_code == 200 and b"campus-switch-apply" in review.data
    assert b"172.20.2.128/25" in review.data and b"4294967295" in review.data
    assert b"10.0.0.128/25" not in review.data
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("drift", [False, True])
def test_gateway_routing_instance(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, drift: bool
) -> None:
    """Show the instance before confirmation and reject a changed enablement flag."""
    client, _ = operator_client
    switch_cloud.gateway["vrf_config"] = {"enabled": True}
    switch_cloud.gateway["vrf_instances"] = {"blue-lan": {"networks": ["users"]}}
    proofs = form_proofs(client.get(PAGE).data)
    review = client.post(PAGE, data={**switch_fields(), **proofs, "switch": "gateway_review"})
    assert review.status_code == 200 and b"blue-lan" in review.data and b"vrf_config" in review.data
    fields = {
        key: re.findall(rf'name="{key}" value="([^"]+)"'.encode(), review.data)[0].decode()
        for key in ("reference", "review_proof")
    }
    if drift:
        switch_cloud.gateway["vrf_config"]["enabled"] = False
    reply = client.post(PAGE, data={**proofs, **fields, "switch": "apply", "answer": "CONFIRM"})
    assert reply.status_code == 200 and (b"Created and verified" in reply.data) == (not drift)
    assert switch_cloud.session.mist_post.call_count == int(not drift)
    if not drift:
        assert switch_cloud.gateways[-1]["vrf_instances"] == {"blue-lan": {"networks": ["users"]}}
        assert switch_cloud.gateways[-1]["vrf_config"]["enabled"] is True


@pytest.mark.parametrize("case", ["success", "cancel", "drift", "unknown", "incomplete"])
def test_pair_decision(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Never present a single result as evidence for both actions."""
    client, _ = operator_client
    fields = decision_fields(client, "pair_review")
    if case == "cancel":
        fields["answer"] = "CONFIRM "
    if case == "drift":
        switch_cloud.gateways.append({"name": "LAB-floor", "id": staging.OTHER, "org_id": staging.LAB})
    if case == "unknown":
        switch_cloud.session.mist_post.side_effect = TimeoutError("private")
    if case == "incomplete":
        service = client.application.extensions[RUNTIME_KEY].bridge.service
        monkeypatch.setattr(service, "run_campus", Mock(return_value={"ok": True, "status": "created"}))
    response = client.post(PAGE, data=fields)
    assert response.status_code == 200
    assert switch_cloud.session.mist_post.call_count == {"success": 2, "unknown": 1}.get(case, 0)
    assert response.data.count(b"Created and verified") == (2 if case == "success" else 0)
    assert (b"Do not submit again" in response.data) == (case in ("unknown", "incomplete"))
    assert (b"Gateway: Skipped" in response.data) == (case in ("unknown", "drift"))
    if case in ("unknown", "drift"):
        scope = {**switch_fields(), **form_proofs(response.data), "switch": "gateway_result"}
        saved = client.post(PAGE, data={**scope, "sources": "", "pool": "", "protected": ""})
        assert saved.status_code == 200 and b"Skipped. Check the switch result first." in saved.data
        if case == "unknown":
            lookup = {**scope, "switch": "result", "sources": "", "pool": "", "protected": ""}
            result = client.post(PAGE, data=lookup)
            assert b"No matching name" in result.data and b"Do not submit again" in result.data
        assert switch_cloud.session.mist_post.call_count == int(case == "unknown")
    if case != "incomplete":
        assert client.post(PAGE, data=fields).status_code == 422


def test_switch_requires_authenticated_dispatch(
    operator_client: tuple[FlaskClient, Mock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The manual directory cannot authorize the separate switch workflow."""
    client, _ = operator_client
    service = client.application.extensions[RUNTIME_KEY].bridge.service
    monkeypatch.setattr(service, "run_campus", None)
    page = client.get(PAGE)
    assert b"campus-switch-start" not in page.data
    refused = client.post(PAGE, data={**form_proofs(page.data), **switch_fields()})
    assert refused.status_code == 503 and b"campus-switch-apply" not in refused.data


@pytest.mark.parametrize("answer", ["", " CONFIRM", "CONFIRM ", "Confirm", "CONFIRM\n", "CONFIRM\u00a0"])
def test_switch_wrong_answer_consumes_review(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, answer: str
) -> None:
    """Every wrong answer discards the proposal, even if the operator resubmits the original page."""
    client, _ = operator_client
    fields = decision_fields(client)
    canceled = client.post(PAGE, data={**fields, "answer": answer})
    assert canceled.status_code == 200 and b"Canceled" in canceled.data
    assert client.post(PAGE, data=fields).status_code == 422
    switch_cloud.session.mist_post.assert_not_called()


def test_switch_decision_rejects_other_logins_and_fields(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud
) -> None:
    """Reject duplicate answers, other references, missing CSRF, and replacement bodies before dispatch."""
    client, _ = operator_client
    fields = decision_fields(client)
    for change in ({"answer": ["CONFIRM", "CONFIRM"]}, {"body": "private"}, {"csrf_token": ""}):
        assert client.post(PAGE, data={**fields, **change}).status_code == 400
    assert client.post(PAGE, data={**fields, "reference": "a" * 64}).status_code == 403
    client.set_cookie(SESSION_COOKIE_NAME, "other-login")
    fresh = form_proofs(client.get(PAGE).data)
    assert client.post(PAGE, data={**fields, **fresh}).status_code == 403
    switch_cloud.session.mist_post.assert_not_called()


def test_switch_result_and_replay(operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud) -> None:
    """The same scope can read a result, but no duplicate decision can submit again."""
    client, _ = operator_client
    fields = decision_fields(client)
    created = client.post(PAGE, data=fields)
    assert created.status_code == 200 and b"Created" in created.data
    assert fields["reference"].encode() not in created.data
    assert client.post(PAGE, data=fields).status_code == 422
    scope = {key: value for key, value in switch_fields().items() if key not in ("sources", "protected", "pool")}
    result = client.post(PAGE, data={**scope, **form_proofs(created.data), "switch": "result"})
    assert result.status_code == 200 and b"Created" in result.data and b"172.20.1.0" not in result.data
    switch_cloud.session.mist_post.assert_called_once_with(uri=staging.DESTINATION, body=staging.TRANSLATED)
    reserved = client.post(PAGE, data={**switch_fields(), **form_proofs(created.data)})
    assert reserved.status_code == 422 and b"previous submission" in reserved.data


def test_switch_expiry_hides_review(operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud) -> None:
    """Do not release an approval proof or translated settings after a login ends."""
    client, status = operator_client
    fields = {**switch_fields(), **form_proofs(client.get(PAGE).data)}
    status.side_effect = [status.return_value] * 3 + [{"signed_in": False}] * 2
    expired = client.post(PAGE, data=fields)
    assert expired.status_code == 401 and expired.cache_control.no_store is True
    assert b"review_proof" not in expired.data and b"172.20.1." not in expired.data
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("failure", [TimeoutError("private"), {"ok": 1, "status": "created"}, {"ok": True}])
def test_switch_uncertain_reply(
    operator_client: tuple[FlaskClient, Mock],
    switch_cloud: staging.Cloud,
    monkeypatch: pytest.MonkeyPatch,
    failure: object,
) -> None:
    """Never infer success from an incomplete response or resubmit after a lost reply."""
    client, _ = operator_client
    fields = decision_fields(client)
    command = Mock(side_effect=failure) if isinstance(failure, Exception) else Mock(return_value=failure)
    service = client.application.extensions[RUNTIME_KEY].bridge.service
    monkeypatch.setattr(service, "run_campus", command)
    response = client.post(PAGE, data=fields)
    assert b"Do not submit again" in response.data and b"Created and verified" not in response.data
    assert b"review_proof" not in response.data
    command.assert_called_once_with(
        "synthetic-session",
        {"op": "campus_switch", "name": "apply", "args": {"reference": fields["reference"], "answer": "CONFIRM"}},
    )
    switch_cloud.session.mist_post.assert_not_called()


def test_lost_login_after_submission(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A lost reply must preserve the recovery instruction, but no private result or approval."""
    client, status = operator_client
    fields = decision_fields(client)
    service = client.application.extensions[RUNTIME_KEY].bridge.service
    dispatch = service.run_campus

    def interrupt(token: str, message: dict[str, object]) -> dict[str, object]:
        """End the login between the single POST and the parent response."""
        reply = dispatch(token, message)
        status.return_value = {"signed_in": False}
        return reply

    monkeypatch.setattr(service, "run_campus", interrupt)
    response = client.post(PAGE, data=fields)
    assert response.status_code == 401 and response.cache_control.no_store is True
    assert b"Do not submit again" in response.data and b"Created and verified" not in response.data
    assert b"lab-floor" not in response.data and fields["reference"].encode() not in response.data
    switch_cloud.session.mist_post.assert_called_once_with(uri=staging.DESTINATION, body=staging.TRANSLATED)


def test_switch_scope_and_empty_result(operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud) -> None:
    """Reject a foreign organization and show an empty result without requiring an allocation."""
    client, _ = operator_client
    proofs = form_proofs(client.get(PAGE).data)
    sites = {"switch": "sites", "msp": staging.MSP, "source_org": staging.PROD, "destination_org": staging.OTHER}
    assert client.post(PAGE, data={**proofs, **sites}).status_code == 422
    fields = {**switch_fields(), **proofs, "switch": "result", "pool": "", "sources": "", "protected": ""}
    result = client.post(PAGE, data=fields)
    assert result.status_code == 200 and b"No result exists" in result.data
    assert client.post(PAGE, data={**fields, "pool": "172.20.0.0/22"}).status_code == 400
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize(
    "change", ["source", "lab", "source_model", "lab_model", "scope", "duplicate", "unknown", "mixed"]
)
def test_refuse_changed_device_request(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, change: str
) -> None:
    """Do not disclose a stale report or turn a device request into a submission."""
    client, _ = operator_client
    fields = {key: value for key, value in switch_fields().items() if key.endswith(("_org", "_site")) or key == "msp"}
    fields.update(form_proofs(client.get(PAGE).data))
    page = client.post(PAGE, data={**fields, "switch": "devices"})
    assert page.status_code == 200 and page.cache_control.no_store is True
    proof = re.findall(rb'name="inventory_proof" value="([^"]+)"', page.data)[0].decode()
    request_fields = dict(fields, inventory_proof=proof, switch="compare", device=staging.FLOOR, component="networks")
    if change in ("source", "lab"):
        switch_cloud.devices[staging.WEST if change == "source" else staging.EAST][0]["type"] = "ap"
    elif change in ("source_model", "lab_model"):
        switch_cloud.devices[staging.WEST if change == "source_model" else staging.EAST][0]["model"] = "EX4300"
    elif change == "scope":
        request_fields["destination_site"] = staging.WEST
    elif change == "duplicate":
        request_fields["component"] = ["routing", "routing"]
    elif change == "unknown":
        request_fields["device"] = staging.NEW
    else:
        request_fields["answer"] = "CONFIRM"
    refused = client.post(PAGE, data=request_fields)
    assert refused.status_code in (400, 403, 422) and b"campus-device-report" not in refused.data
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("component", ["networks", "switch_templates", "gateway_templates", "fabric_topology"])
def test_template_scope_failure_withholds_report(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, component: str
) -> None:
    """A foreign lab template must block both template reports but not an independent count."""
    client, _ = operator_client
    fields = {key: value for key, value in switch_fields().items() if key.endswith(("_org", "_site")) or key == "msp"}
    fields.update(form_proofs(client.get(PAGE).data))
    page = client.post(PAGE, data={**fields, "switch": "devices"})
    proof = re.findall(rb'name="inventory_proof" value="([^"]+)"', page.data)[0].decode()
    switch_cloud.lab_derived.append({"id": staging.FLOOR, "org_id": staging.PROD})
    switch_cloud.networks.append(
        {"id": staging.NEW, "org_id": staging.LAB, "name": "USERS", "vlan_id": 40, "subnet": "10.0.0.128/25"}
    )
    fields.update(inventory_proof=proof, switch="compare", device=staging.FLOOR, component=component)
    response = client.post(PAGE, data=fields)
    if component in {"networks", "fabric_topology"}:
        assert response.status_code == 200 and b"campus-device-report" in response.data
        assert not any(path.endswith("/derived") for path in switch_cloud.paths)
        assert (b"EVPN role border: requested 1, lab 0" in response.data) == (component == "fabric_topology")
    else:
        assert response.status_code == 422 and b"campus-device-report" not in response.data
        assert staging.LAB_DERIVED in switch_cloud.paths and b"Lab template" in response.data
        assert b"Source switch template:" not in response.data
    assert any("/evpn_topologies" in path for path in switch_cloud.paths) == (component == "fabric_topology")
    assert (staging.LAB_NETWORKS in switch_cloud.paths) == (component == "networks")
    assert (b"Source network users conflicts with the lab: name, VLAN, IPv4." in response.data) == (
        component == "networks"
    )
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize(
    "case",
    [
        "valid",
        "model",
        "occupied",
        "stale",
        "partial",
        "unmatched",
        "mixed",
        "duplicate",
        "missing",
        "outside",
        "unknown_lab",
        "organization",
        "other_site",
        "unresolved",
        "none",
        "no_role",
        "stale_source",
    ],
)
def test_device_map(operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str) -> None:
    """A changed, incomplete, or occupied lab selection must never produce a partial map."""
    client, _ = operator_client
    switch_cloud.mapped_switches()
    fields = mapping_fields(client, switch_cloud, case)
    response = client.post(PAGE, data=fields)
    if case in ("valid", "other_site"):
        assert response.status_code == 200
        assert f"{staging.FLOOR} -> {staging.USER}".encode() in response.data.replace(b"&gt;", b">")
        assert f"downlinks {staging.NEW}, ESI-LAG none".encode() in response.data
        assert b"campus-selected-" not in response.data
    else:
        assert response.status_code in (400, 422) and b"campus-device-report" not in response.data
    assert b"0200000000" not in response.data and b"campus-switch-apply" not in response.data
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["valid", "stale", "occupied", "mixed", "organization", "model", "partial"])
def test_device_build(operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str) -> None:
    """An inventory proof permits a separate review only for a complete, free lab map."""
    client, _ = operator_client
    switch_cloud.build_switches()
    fields = mapping_fields(client, switch_cloud, case)
    fields.update(
        switch="build_review",
        build_name="lab-floor",
        fabric_pool=staging.POOL.pool,
        fabric_protected=staging.POOL.protected,
    )
    response = client.post(PAGE, data=fields)
    if case == "valid":
        assert response.status_code == 200 and b"campus-switch-apply" in response.data
        assert b"overwrite=false" in response.data and b"172.20.2.0/24" in response.data
    else:
        assert response.status_code in (400, 422) and b"campus-switch-apply" not in response.data
    assert b"02000000" not in response.data
    switch_cloud.session.mist_post.assert_not_called()


def test_evpn_build_replay_and_lookup(operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud) -> None:
    """Only an original signed decision permits one build. A lookup must use reads only."""
    client, _ = operator_client
    switch_cloud.build_switches()
    fields = mapping_fields(client, switch_cloud, "valid")
    fields.update(
        switch="build_review",
        build_name="lab-floor",
        fabric_pool=staging.POOL.pool,
        fabric_protected=staging.POOL.protected,
    )
    for change in ({"body": "{}"}, {"overwrite": "true"}, {"component": "routing"}, {"inventory_proof": "bad"}):
        assert client.post(PAGE, data=fields | change).status_code in (400, 403, 422)
    review = client.post(PAGE, data=fields)
    assert review.status_code == 200 and b"Generate without storage" in review.data
    decision = form_proofs(review.data)
    for key in ("reference", "review_proof"):
        decision[key] = re.findall(rf'name="{key}" value="([^"]+)"'.encode(), review.data)[0].decode()
    decision.update(switch="apply", answer="CONFIRM")
    switch_cloud.session.mist_post.assert_not_called()
    generated = client.post(PAGE, data=decision)
    assert generated.status_code == 200 and b"Mist generated matching EVPN infrastructure" in generated.data
    assert client.post(PAGE, data=decision).status_code == 422
    scope = {key: value for key, value in switch_fields().items() if key not in ("sources", "protected", "pool")}
    saved = client.post(PAGE, data={**scope, **form_proofs(generated.data), "switch": "build_result"})
    assert saved.status_code == 200 and b"Mist generated matching EVPN infrastructure" in saved.data
    assert b"172.20.1.0" not in saved.data and switch_cloud.session.mist_post.call_count == 1


def mapping_members(cloud: staging.Cloud, case: str) -> None:
    """Distinguish site conflicts from unrelated switches in the same organization."""
    if case == "unknown_lab":
        cloud.devices[staging.EAST][0].pop("mac")
    if case == "none":
        cloud.members[0]["role"] = "none"
    if case == "no_role":
        cloud.members.clear()
    mac = "020000000099" if case in ("unresolved", "other_site") else "020000000011"
    row = {"id": staging.NEW, "org_id": staging.LAB, "switches": [{"mac": mac, "role": "access"}]}
    if case in ("occupied", "unresolved"):
        cloud.lab_fabric.append({**row, "site_id": staging.EAST, "for_site": True})
    if case in ("organization", "other_site"):
        cloud.organization_fabric.append({**row, "for_site": False, "name": "private-core"})


def mapping_fields(client: FlaskClient, cloud: staging.Cloud, case: str) -> dict[str, object]:
    """Change the inventory before or after the signed device list as the case requires."""
    mapping_members(cloud, case)
    if case == "model":
        cloud.devices[staging.EAST][0]["model"] = "EX4100"
    if case == "unmatched":
        cloud.devices[staging.WEST][1]["mac"] = "0200000000bb"
    fields = selected_fields(client)
    for key in ("device", "device_type", "component"):
        fields.pop(key)
    pairs = {"partial": "1:2", "duplicate": "1:1,2:1", "missing": "", "outside": "1:1,2:3"}
    fields.update(switch="map", pairs=pairs.get(case, "1:2,2:1"), fabric_pool="", fabric_protected="")
    if case == "stale":
        cloud.devices[staging.EAST].reverse()
    if case == "stale_source":
        cloud.devices[staging.WEST].reverse()
    if case == "mixed":
        fields["answer"] = "CONFIRM"
    return fields


@pytest.mark.parametrize(
    "extra",
    [{"pairs": ["1:2", "2:1"]}, {"fabric_pool": "10.0.0.0/8"}, {"component": "networks"}, {"inventory_proof": "bad"}],
)
def test_device_map_fields(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, extra: dict[str, object]
) -> None:
    """Reject a mixed or unsigned request before it can release the report."""
    client, _ = operator_client
    switch_cloud.mapped_switches()
    response = client.post(PAGE, data={**mapping_fields(client, switch_cloud, "valid"), **extra})
    assert response.status_code in (400, 403, 422)
    assert b"campus-device-report" not in response.data
    switch_cloud.session.mist_post.assert_not_called()


def selected_fields(client: FlaskClient) -> dict[str, object]:
    """Select both templates and source device types with the same protected pool."""
    fields = {key: value for key, value in switch_fields().items() if key.endswith(("_org", "_site")) or key == "msp"}
    fields.update(form_proofs(client.get(PAGE).data))
    page = client.post(PAGE, data={**fields, "switch": "devices"})
    proof = re.findall(rb'name="inventory_proof" value="([^"]+)"', page.data)[0].decode()
    return {
        **fields,
        "inventory_proof": proof,
        "switch": "compare",
        "device": staging.FLOOR,
        "device_type": "gateway",
        "component": ["fabric_topology", "networks", "switch_templates", "gateway_templates"],
        "fabric_pool": staging.POOL.pool,
        "fabric_protected": staging.POOL.protected,
    }


def test_lab_tenant_privacy(operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud) -> None:
    """Reserve the entire lab parent without rendering its private matches."""
    client, _ = operator_client
    tenant = {"private-staff": {"addresses": ["172.20.1.94"]}}
    switch_cloud.networks.append(
        {"id": staging.NEW, "org_id": staging.LAB, "name": "guest", "subnet": "172.20.1.0/24", "tenants": tenant}
    )
    page = client.post(PAGE, data=selected_fields(client))
    assert page.status_code == 200 and b"172.20.2.9" in page.data
    assert b"172.20.1.94" not in page.data and b"private-staff" not in page.data
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["complete", "partial", "changed", "unreported"])
def test_selected_derived_only(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str
) -> None:
    """Keep the source origin in the signed selection even when every setting remains the same."""
    client, _ = operator_client
    field = "networktemplate_id"
    switch_cloud.source_site[field] = switch_cloud.source_sites[0][field] = None
    switch_cloud.derived = [switch_cloud.detail.copy()]
    if case == "partial":
        del switch_cloud.derived[0]["networks"]
    if case == "unreported":
        del switch_cloud.source_sites[0][field]
    fields = selected_fields(client)
    page = client.post(PAGE, data=fields)
    if case in ("partial", "unreported"):
        assert page.status_code == 422 and b"campus-selected-review" not in page.data
    else:
        assert page.status_code == 200 and b"campus-selected-review" in page.data
        proof = re.findall(rb'name="selection_proof" value="([^"]+)"', page.data)[0].decode()
        if case == "changed":
            switch_cloud.source_site[field] = switch_cloud.source_sites[0][field] = staging.FLOOR
        fields.update(switch="selected_review", name="lab-floor", selection_proof=proof)
        review = client.post(PAGE, data=fields)
        assert review.status_code == (422 if case == "changed" else 200)
        assert (b"Source switch assignment: derived only." in review.data) == (case == "complete")
        assert (b"campus-switch-apply" in review.data) == (case == "complete")
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("protected", ["172.20.0.0/24", "172.20.0.0/24,fd00::/64"])
def test_dual_stack_selected_review(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, protected: str
) -> None:
    """An observed IPv6 host cannot replace the operator's own IPv6 protection."""
    client, _ = operator_client
    switch_cloud.detail["networks"]["users"]["subnet6"] = "2001:db8:1::/64"
    switch_cloud.lab_settings["ntp_servers"] = ["fd00:0:0:1::123"]
    fields = selected_fields(client)
    fields.update(fabric_pool="172.20.0.0/22,fd00::/62", fabric_protected=protected)
    page = client.post(PAGE, data=fields)
    if "," not in protected:
        assert page.status_code == 422 and b"campus-selected-review" not in page.data
    else:
        assert page.status_code == 200 and b"campus-selected-review" in page.data
        proof = re.findall(rb'name="selection_proof" value="([^"]+)"', page.data)[0].decode()
        fields.update(switch="selected_review", name="lab-floor", selection_proof=proof)
        review = client.post(PAGE, data=fields)
        assert review.status_code == 200 and b"campus-switch-apply" in review.data
        assert b"172.20.1.0/24" in review.data and b"fd00:0:0:2::/64" in review.data
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("pool", ["10.2.0.0/26", "10.1.0.0/24", "10.0.0.128/25"])
def test_selected_vrf_loopback(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, pool: str
) -> None:
    """Prevent infrastructure reuse before a selected template can enter approval."""
    client, _ = operator_client
    switch_cloud.detail["vrf_instances"] = {"users": {"networks": ["users"], "evpn_auto_loopback_subnet": pool}}
    fields = selected_fields(client)
    response = client.post(PAGE, data=fields)
    if pool == "10.2.0.0/26":
        assert response.status_code == 200 and b"172.20.3.0/26" in response.data
        proof = re.findall(rb'name="selection_proof" value="([^"]+)"', response.data)[0].decode()
        fields.update(switch="selected_review", name="lab-floor", selection_proof=proof)
        review = client.post(PAGE, data=fields)
        assert review.status_code == 200 and b"172.20.3.0/26" in review.data
        assert b"evpn_auto_loopback_subnet" in review.data and b"campus-switch-apply" in review.data
    else:
        assert response.status_code == 422 and b"source overlaps" in response.data
        if pool == "10.0.0.128/25":
            assert b"VRF loopback pools" in response.data and pool.encode() not in response.data
        assert b"campus-selected-review" not in response.data and b"campus-switch-apply" not in response.data
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("scope", ["underlay", "organization", "site"])
def test_organization_fabric_moves_selected_map(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, scope: str
) -> None:
    """Use the same pool or member exclusion for a comparison and its paired review."""
    client, _ = operator_client
    topology = {"id": staging.OTHER, "org_id": staging.LAB, "for_site": False, "switches": [], "name": "private-core"}
    topology["evpn_options"] = {"underlay": {"subnet": "172.20.1.0/24"}} if scope == "underlay" else {}
    if scope != "underlay":
        topology["switches"] = [{"mac": "0200000000ab", "role": "core", "router_id": "172.20.1.9"}]
    if scope == "site":
        switch_cloud.lab_fabric.append(dict(topology, for_site=True, site_id=staging.EAST))
    else:
        switch_cloud.organization_fabric.append(topology)
    fields = selected_fields(client)
    response = client.post(PAGE, data=fields)
    assert response.status_code == 200 and b"private-core" not in response.data
    assert b"Lab site and organization EVPN prefixes checked:" in response.data and b"0200000000ab" not in response.data
    assert b"172.20.2.9" in response.data and b"172.20.3.0/24" in response.data
    proof = re.findall(rb'name="selection_proof" value="([^"]+)"', response.data)[0].decode()
    fields.update(switch="selected_review", name="lab-floor", selection_proof=proof)
    review = client.post(PAGE, data=fields)
    assert review.status_code == 200 and b"172.20.2.2" in review.data and b"private-core" not in review.data
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("server", ["172.20.1.53", "private-site.invalid"])
def test_selected_site_servers(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, server: str
) -> None:
    """Use the site exclusion in the comparison or explain why no review is available."""
    client, _ = operator_client
    switch_cloud.lab_settings.update(dns_servers=[server], notes="PRIVATE-SITE")
    response = client.post(PAGE, data=selected_fields(client))
    assert b"PRIVATE-SITE" not in response.data and server.encode() not in response.data
    if server == "172.20.1.53":
        assert response.status_code == 200 and b"172.20.2.9" in response.data
        assert b"Lab interface, route, VRF, DNS, NTP, and DHCP relay prefixes checked: 1." in response.data
    else:
        assert response.status_code == 422 and b"DNS and NTP" in response.data
        assert b"campus-selected-review" not in response.data
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("interface", ["oob_ip_config", "other_ip_configs", "ip_configs"])
def test_lab_management_moves_fabric_map(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, interface: str
) -> None:
    """Reserve the entire configured interface range without displaying the private host."""
    client, _ = operator_client
    device = switch_cloud.devices[staging.EAST][0]
    settings = {"type": "static", "ip": "172.20.1.77", "netmask": "255.255.255.0"}
    if interface == "ip_configs":
        device.update(type="gateway", ip_configs={"private-transit": {"secondary_ips": ["172.20.1.77/24"]}})
    else:
        device[interface] = settings if interface == "oob_ip_config" else {"private-transit": settings}
    fields = selected_fields(client)
    response = client.post(PAGE, data=fields)
    assert response.status_code == 200 and b"172.20.1.77" not in response.data
    assert b"Lab interface, route, VRF, DNS, NTP, and DHCP relay prefixes checked: 1." in response.data
    assert b"private-transit" not in response.data
    assert b"172.20.2.9" in response.data and b"172.20.3.0/24" in response.data
    proof = re.findall(rb'name="selection_proof" value="([^"]+)"', response.data)[0].decode()
    fields.update(switch="selected_review", name="lab-floor", selection_proof=proof)
    review = client.post(PAGE, data=fields)
    assert review.status_code == 200 and b"campus-switch-apply" in review.data
    assert b"172.20.2.2" in review.data and b"172.20.1.77" not in review.data
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["matching", "different", "ambiguous", "missing", "ports", "order"])
def test_lab_service_comparison(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str
) -> None:
    """Check a shifted custom match and never expose the actual lab configuration."""
    client, _ = operator_client
    switch_cloud.application_policy()
    rules = [{"protocol": "tcp", "port_range": "8080,8443"}, {"protocol": "udp", "port_range": "5000-5010"}]
    switch_cloud.services[2]["specs"] = rules
    switch_cloud.devices[staging.EAST][0]["ip_config"] = {"ip": "172.20.1.77", "netmask": "24"}
    lab = {**switch_cloud.services[2], "org_id": staging.LAB, "addresses": ["172.20.2.64/26"], "modified_time": 12}
    if case == "ports":
        lab["specs"] = [rules[0], {"protocol": "udp", "port_range": "5000-5050"}]
    if case == "order":
        lab["specs"] = rules[::-1]
    if case == "different":
        lab["description"] = "PRIVATE-LAB-MARKER"
    if case != "missing":
        switch_cloud.lab_services.append(lab)
    if case == "ambiguous":
        switch_cloud.lab_services.append({**lab, "name": "TOOLS", "id": staging.FLOOR})
    fields = selected_fields(client)
    response = client.post(PAGE, data=fields)
    assert response.status_code == 200 and b"172.20.2.64/26" in response.data
    expected = "different" if case in ("ports", "order") else case
    assert f"Lab service tools: {expected}.".encode() in response.data
    assert response.data.index(b"8080,8443") < response.data.index(b"5000-5010") and b"5000-5050" not in response.data
    assert b"Lab service office: missing." in response.data and b"Lab service voice: missing." in response.data
    assert b"PRIVATE-LAB-MARKER" not in response.data and b"campus-selected-review" not in response.data
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize(
    "case",
    ["confirm", "cancel", "policy", "service", "origin", "lab", "proof", "device", "spoke", "missing", "routing"],
)
def test_independent_switch_review(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str
) -> None:
    """Never convert a blocked gateway into a paired approval or ignore changed policy evidence."""
    client, _ = operator_client
    switch_cloud.application_policy()
    fields = selected_fields(client)
    components = ["fabric_topology", "networks", "switch_templates", "gateway_templates", "application_policies"]
    fields["component"] = [*components, "routing"] if case == "routing" else components
    if case == "device":
        del fields["device_type"]
    if case == "spoke":
        switch_cloud.gateway["type"] = "spoke"
    if case == "missing":
        switch_cloud.services.clear()
    page = client.post(PAGE, data=fields)
    switch_cloud.session.mist_post.assert_not_called()
    if case in ("device", "spoke", "missing", "routing"):
        assert page.status_code == (422 if case == "missing" else 200)
        assert b"selection_proof" not in page.data and b"campus-selected-review" not in page.data
        return
    assert page.status_code == 200 and b"Review selected switch template" in page.data
    assert b"campus-selected-site" not in page.data
    assert b"Gateway template blocked" in page.data and b"No service or template will change." not in page.data
    assert b"172.20.1.64/26" in page.data and page.data.index(b"deny") < page.data.index(b"allow")
    fields.update(switch="selected_review", name="lab-floor")
    fields["selection_proof"] = re.findall(rb'name="selection_proof" value="([^"]+)"', page.data)[0].decode()
    check_independent_decision(client, switch_cloud, fields, case)


def check_independent_decision(client: FlaskClient, cloud: staging.Cloud, fields: dict[str, object], case: str) -> None:
    """Confirm the exact single body and prove the signed comparison still includes the gateway."""
    if case == "policy":
        cloud.gateway["service_policies"][0]["action"] = "allow"
    if case == "service":
        cloud.services[0]["apps"] = ["skype"]
    if case == "origin":
        cloud.source_site["gatewaytemplate_id"] = cloud.source_sites[0]["gatewaytemplate_id"] = None
        cloud.source_gateways = [{**cloud.gateway, "site_id": staging.WEST}]
    if case == "lab":
        cloud.lab_services.append({**cloud.services[2], "org_id": staging.LAB, "addresses": ["172.20.1.64/26"]})
    if case == "proof":
        fields["selection_proof"] = "0" * 64
    review = client.post(PAGE, data=fields)
    cloud.session.mist_post.assert_not_called()
    if case in ("policy", "service", "origin", "lab", "proof"):
        assert review.status_code == 422 and b"campus-switch-apply" not in review.data
        return
    assert review.status_code == 200 and b"Gateway template blocked" in review.data
    assert b"Create one unattached switch template: lab-floor" in review.data
    assert b"service_policies" not in review.data and b"Create two unattached templates" not in review.data
    decision = form_proofs(client.get(PAGE).data)
    for key in ("reference", "review_proof"):
        decision[key] = re.findall(rf'name="{key}" value="([^"]+)"'.encode(), review.data)[0].decode()
    answer = "CONFIRM" if case == "confirm" else "confirm"
    response = client.post(PAGE, data={**decision, "switch": "apply", "answer": answer})
    assert response.status_code == 200 and cloud.gateways == []
    if case == "confirm":
        assert b"Created and verified one unattached template" in response.data
        cloud.session.mist_post.assert_called_once_with(uri=staging.DESTINATION, body=staging.TRANSLATED)
    else:
        assert b"Canceled" in response.data
        cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize(
    "case", ["created", "cancel", "omitted", "foreign", "alias", "missing", "source", "lab", "late"]
)
def test_inline_policy_review(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str
) -> None:
    """Never infer authority from a comparison or from a matching service name alone."""
    client, _ = operator_client
    switch_cloud.matched_services()
    fields = selected_fields(client)
    fields["component"] = ["fabric_topology", "networks", "gateway_templates"]
    if case != "omitted":
        fields["component"].append("application_policies")
    page = client.post(PAGE, data=fields)
    assert page.status_code == 200 and b"campus-selected-site" not in page.data
    if case == "omitted":
        assert b"campus-selected-review" not in page.data
        switch_cloud.session.mist_post.assert_not_called()
        return
    assert b"campus-selected-review" in page.data
    fields.update(switch="selected_review", name="lab-floor")
    fields["selection_proof"] = re.findall(rb'name="selection_proof" value="([^"]+)"', page.data)[0].decode()
    check_inline_review(client, switch_cloud, fields, case)


def check_inline_review(client: FlaskClient, cloud: staging.Cloud, fields: dict[str, object], case: str) -> None:
    """Require exact scope and unique matches even after the signed comparison."""
    lab = cloud.derived_services[staging.EAST]
    if case == "foreign":
        lab[0]["site_id"] = staging.WEST
    if case == "alias":
        lab.append({**lab[0], "name": "OFFICE", "id": staging.FLOOR})
    if case == "missing":
        cloud.derived_services[staging.WEST].pop()
    review = client.post(PAGE, data=fields)
    cloud.session.mist_post.assert_not_called()
    if case in ("foreign", "alias", "missing"):
        assert review.status_code == 422 and b"campus-switch-apply" not in review.data
        return
    assert review.status_code == 200 and b"Verified service references only" in review.data
    assert b"172.20.1.64/26" in review.data and b"8080,8443" in review.data
    assert b"10.0.0.64/26" not in review.data and lab[0]["id"].encode() not in review.data
    assert review.data.index(b"deny") < review.data.index(b"allow")
    check_inline_submission(client, cloud, review.data, case)


def check_inline_submission(client: FlaskClient, cloud: staging.Cloud, review: bytes, case: str) -> None:
    """Distinguish an identity change before confirmation from drift after the one submission."""
    fields = form_proofs(client.get(PAGE).data)
    for key in ("reference", "review_proof"):
        fields[key] = re.findall(rf'name="{key}" value="([^"]+)"'.encode(), review)[0].decode()
    if case == "source":
        cloud.services[0]["id"] = cloud.derived_services[staging.WEST][0]["id"] = staging.USER
    if case == "lab":
        cloud.lab_services[1]["id"] = cloud.derived_services[staging.EAST][1]["id"] = staging.USER
    if case == "late":
        cloud.session.mist_post.side_effect = lambda uri, body: change_service_after_create(cloud, uri, body)
    answer = "confirm" if case == "cancel" else "CONFIRM"
    result = client.post(PAGE, data={**fields, "switch": "apply", "answer": answer})
    assert result.status_code == 200
    assert (b"Created and verified one unattached template" in result.data) == (case == "created")
    if case in ("late", "created"):
        body = {**staging.EDGE_BODY, "service_policies": cloud.gateway["service_policies"]}
        cloud.session.mist_post.assert_called_once_with(uri=staging.GATEWAYS, body=body)
        assert cloud.staging.result(replace(staging.REQUEST, family="gateway")) == (
            "unknown" if case == "late" else "created"
        )
    else:
        cloud.session.mist_post.assert_not_called()


def change_service_after_create(cloud: staging.Cloud, uri: str, body: dict[str, object]) -> object:
    """Change only the derived service after the template exists."""
    result = cloud.create(uri, body)
    cloud.derived_services[staging.EAST][2]["addresses"] = ["172.20.1.128/26"]
    return result


@pytest.mark.parametrize(
    ("case", "text"),
    [
        ("group", b"cannot verify service groups"),
        ("tenant", b"cannot verify user tenants"),
        ("override", b"cannot verify override precedence"),
    ],
)
def test_unverified_policy_guidance(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str, text: bytes
) -> None:
    """Name a rule dependency that the Mist contract cannot define, and offer no review."""
    client, _ = operator_client
    switch_cloud.matched_services()
    rule = switch_cloud.gateway["service_policies"][1]
    if case == "group":
        rule["services"] = ["voice", "branch-apps"]
    elif case == "tenant":
        rule["tenants"] = ["users", "contractors"]
    else:
        switch_cloud.link_policy()
        switch_cloud.gateway["service_policies"][0]["action"] = "allow"
    fields = selected_fields(client)
    fields["component"] = ["fabric_topology", "networks", "gateway_templates", "application_policies"]
    page = client.post(PAGE, data=fields)
    assert text in page.data and b"campus-selected-review" not in page.data
    assert b"branch-apps" not in page.data and b"contractors" not in page.data
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["translated", "unmapped", "missing", "private", "tenant"])
def test_selected_gateway_services(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str
) -> None:
    """Show a complete ordered policy preview, never a partial approval."""
    client, _ = operator_client
    switch_cloud.application_policy()
    if case == "translated":
        switch_cloud.gateway["networks"][0]["tenants"] = {"printers": {"addresses": ["10.0.0.112"]}}
        switch_cloud.gateway["service_policies"][0]["tenants"] = ["printers"]
    if case == "unmapped":
        switch_cloud.services[2]["addresses"] = ["192.0.2.0/24"]
    if case == "missing":
        switch_cloud.services.pop(0)
    if case == "private":
        switch_cloud.services[2]["description"] = "PRIVATE-MARKER"
    if case == "tenant":
        switch_cloud.gateway["service_policies"][0]["tenants"] = ["unknown"]
    fields = selected_fields(client)
    fields["component"] = ["fabric_topology", "networks", "gateway_templates", "application_policies"]
    response = client.post(PAGE, data=fields)
    if case == "translated":
        assert response.status_code == 200 and b"172.20.1.64/26" in response.data
        assert b"printers" in response.data and b"172.20.1.112" in response.data and b"10.0.0.112" not in response.data
        assert b"office365" in response.data and b"Media" in response.data
        assert b"Application services: 3." in response.data and b"10.0.0.64/26" not in response.data
    else:
        assert response.status_code == 422 and b"campus-device-report" not in response.data
    assert b"PRIVATE-MARKER" not in response.data and b"campus-selected-review" not in response.data
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("peer", ["0200000000cc", "0200000000ab", "0200000000dd"])
def test_fabric_dependencies(operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, peer: str) -> None:
    """Show a reported dependency without disclosing addresses or accepting an invalid peer."""
    client, _ = operator_client
    switch_cloud.members[0].update(pod=2, evpn_id=7, downlinks=[peer], esilaglinks=[])
    switch_cloud.members[0].update(pods=[3, 1], router_id="10.2.0.9", downlink_ips=["10.1.0.5/31", "10.1.0.2"])
    switch_cloud.options["auto_router_id_subnet"] = "10.2.0.0/24"
    switch_cloud.members[1].update(uplinks=["0200000000ab"])
    response = client.post(PAGE, data=selected_fields(client))
    if peer == "0200000000cc":
        assert response.status_code == 200
        assert b"Member 1: selected" in response.data and b"pod 2, EVPN ID 7" in response.data
        assert b"uplinks unavailable, downlinks 2, ESI-LAG none" in response.data
        assert b"pods 3, 1" in response.data and b"10.2.0.9" not in response.data
        assert b"Member 1 lab router ID: 172.20.3.9. Downlink addresses: 172.20.2.5/31, 172.20.2.2." in response.data
        assert b"Member 2: unmatched" in response.data and b"uplinks 1" in response.data
    else:
        assert response.status_code == 422 and b"campus-selected-review" not in response.data
    assert b"0200000000" not in response.data and b"02:00:00:00" not in response.data
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["valid", "unmapped", "duplicate", "missing", "private", "network", "wrong-subnet"])
def test_discovered_gateway_pair(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str
) -> None:
    """Project both selected devices with separate policies and the actual lab exclusions."""
    client, _ = operator_client
    switch_cloud.dual_routers()
    switch_cloud.devices[staging.EAST][0]["ip_config"] = {"ip": "172.20.1.77", "netmask": "24"}
    fields = selected_fields(client)
    fields["component"] = ["fabric_topology", "networks", "routing", "routing_policies"]
    second = switch_cloud.devices[staging.WEST][2]
    second["extra_routes"] = {"10.0.0.64/26": {"via": "10.0.0.17"}}
    prefix = "25" if case == "wrong-subnet" else "24"
    second["networks"] = [{"name": "users", "subnet": f"10.0.0.0/{prefix}"}]
    second["ip_configs"] = {"users": {"ip": "10.0.0.61", "type": "static", "netmask": prefix}}
    if case in ("unmapped", "duplicate"):
        second["router_id"] = "10.0.0.2" if case == "duplicate" else "192.0.2.3"
    if case == "missing":
        second.pop("routing_policies")
    if case == "private":
        second["bgp_config"]["inside"]["password"] = "PRIVATE-DEVICE"
    if case == "network":
        second["bgp_config"]["inside"]["networks"] = ["unlisted"]
    response = client.post(PAGE, data=fields)
    if case == "valid":
        assert response.status_code == 200 and b"Device routing" in response.data
        assert b"172.20.2.64/26" in response.data and b"172.20.2.17" in response.data
        assert b"172.20.2.61" in response.data and b"10.0.0.61" not in response.data
        for expected in (b"172.20.2.2", b"172.20.2.3", b"172.20.2.12", b"172.20.2.13", b"172.20.2.128/25"):
            assert expected in response.data
    else:
        assert response.status_code == 422 and b"campus-device-report" not in response.data
    assert b"PRIVATE-DEVICE" not in response.data and b"campus-selected-review" not in response.data
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize(
    "case", ["create", "collision", "drift", "cancel", "rejected", "unknown", "late", "proof", "site", "template"]
)
def test_gateway_profiles(operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str) -> None:
    """Keep local policies separate and bind the decision to both refreshed devices."""
    client, _ = operator_client
    cloud = switch_cloud
    cloud.dual_routers()
    fields = selected_fields(client)
    fields["component"] = ["fabric_topology", "networks", "routing", "routing_policies"]
    page = client.post(PAGE, data=fields)
    assert b"campus-selected-profiles" in page.data and b"campus-selected-review" not in page.data
    proof = re.findall(rb'name="selection_proof" value="([^"]+)"', page.data)[0].decode()
    fields.update(switch="profile_review", name="lab-edge", selection_proof=proof)
    if case == "collision":
        cloud.profiles.append({"id": staging.NEW, "org_id": staging.LAB, "type": "ap", "name": "LAB-EDGE-2"})
    if case == "proof":
        fields["fabric_pool"] = "172.20.0.0/21"
    if case in ("site", "template"):
        fields["switch"] = "selected_site_review" if case == "site" else "selected_review"
    review = client.post(PAGE, data=fields)
    cloud.session.mist_post.assert_not_called()
    if case in ("collision", "proof", "site", "template"):
        assert review.status_code == 422 and b"campus-switch-apply" not in review.data
        return
    assert b"lab-edge-1" in review.data and b"lab-edge-2" in review.data and b"PRIVATE-DEVICE" not in review.data
    submit_gateway_profiles(client, cloud, review.data, case)


@pytest.mark.parametrize("case", ["narrow", "changed", "cancel", "templates", "site"])
def test_site_profiles_scope(operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str) -> None:
    """Keep the signed comparison distinct from the final approval and both narrower choices."""
    client, _ = operator_client
    switch_cloud.router_interfaces(ipv6=True)
    switch_cloud.shared_switch()
    fields = selected_fields(client)
    fields.update(fabric_pool="172.20.0.0/21,fd00::/62", fabric_protected=staging.POOL.protected + ",fd00::/64")
    if case != "narrow":
        fields["component"] = [*fields["component"], "device_configuration", "routing", "routing_policies"]
    page = client.post(PAGE, data=fields)
    assert (b"campus-selected-site-profiles" in page.data) == (case != "narrow")
    proof = re.findall(rb'name="selection_proof" value="([^"]+)"', page.data)[0].decode()
    steps = {"templates": "selected_review", "site": "selected_site_review"}
    fields.update(switch=steps.get(case, "site_profiles_review"), selection_proof=proof, name="lab-floor")
    if case == "changed":
        fields["fabric_pool"] = "172.20.0.0/22,fd00::/62"
    review = client.post(PAGE, data=fields)
    if case in ("narrow", "changed"):
        assert review.status_code == 422 and b"campus-switch-apply" not in review.data
    else:
        cancel_site_choice(client, review.data, case)
    switch_cloud.session.mist_post.assert_not_called()


def cancel_site_choice(client: FlaskClient, review: bytes, case: str) -> None:
    """Prove the reviewed scope and cancel with a nonexact confirmation."""
    decision = form_proofs(review)
    for key in ("reference", "review_proof"):
        decision[key] = re.findall(rf'name="{key}" value="([^"]+)"'.encode(), review)[0].decode()
    assert decision["reference"].startswith({"templates": "pair-", "site": "site-", "cancel": "campus-3-"}[case])
    assert (b"lab-floor-3" in review) == (case == "cancel")
    result = client.post(PAGE, data={**decision, "switch": "apply", "answer": "CONFIRM "})
    assert result.status_code == 200 and b"Canceled" in result.data


@pytest.mark.parametrize("case", ["one", "three", "ap", "empty", "proof", "cancel"])
def test_combined_profile_refusal(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str
) -> None:
    """A mixed selection cannot silently become a smaller profile review."""
    client, _ = operator_client
    cloud = switch_cloud
    cloud.router_interfaces(ipv6=True)
    cloud.shared_switch()
    devices = cloud.devices[staging.WEST]
    if case == "one":
        devices.pop()
    if case in ("three", "ap"):
        devices.append(
            {"site_id": staging.WEST, "id": str(UUID(int=9001)), "type": "ap" if case == "ap" else "gateway"}
        )
    if case == "empty":
        devices[0]["other_ip_configs"] = {}
    fields = selected_fields(client)
    fields.update(fabric_pool="172.20.0.0/21,fd00::/62", fabric_protected=staging.POOL.protected + ",fd00::/64")
    fields["component"] = ["fabric_topology", "device_configuration", "networks", "routing", "routing_policies"]
    if case == "ap":
        fields["device_type"] = ["gateway", "ap"]
    page = client.post(PAGE, data=fields)
    if case in ("proof", "cancel"):
        check_combined_refusal(client, fields, page.data, case)
    else:
        assert b"campus-selected-profiles" not in page.data and b"campus-switch-apply" not in page.data
        reason = b"additional static interface" if case == "empty" else b"For combined profiles"
        assert reason in page.data
    cloud.session.mist_post.assert_not_called()


def check_combined_refusal(client: FlaskClient, fields: dict[str, object], report: bytes, case: str) -> None:
    """Refuse a changed selection or an answer that does not match the confirmation word."""
    proof = re.findall(rb'name="selection_proof" value="([^"]+)"', report)[0].decode()
    fields.update(switch="profile_review", name="lab-edge", selection_proof=proof)
    if case == "proof":
        fields["component"] = ["fabric_topology", "networks", "routing", "routing_policies"]
    review = client.post(PAGE, data=fields)
    if case == "proof":
        assert review.status_code == 422 and b"campus-switch-apply" not in review.data
        return
    decision = form_proofs(review.data)
    for key in ("reference", "review_proof"):
        decision[key] = re.findall(rf'name="{key}" value="([^"]+)"'.encode(), review.data)[0].decode()
    assert decision["reference"].startswith("combined-3-")
    result = client.post(PAGE, data={**decision, "switch": "apply", "answer": "confirm"})
    assert result.status_code == 200 and b"Canceled" in result.data


def submit_gateway_profiles(client: FlaskClient, cloud: staging.Cloud, review: bytes, case: str) -> None:
    """Simulate a stopped pair, an independent rejection, and a change between submissions."""
    decision = form_proofs(review)
    for key in ("reference", "review_proof"):
        decision[key] = re.findall(rf'name="{key}" value="([^"]+)"'.encode(), review)[0].decode()
    assert decision["reference"].startswith("profiles-")

    def submit(uri: str, body: dict[str, object]) -> object:
        """An ambiguous response cannot authorize a second creation."""
        if case == "rejected" and body["name"] == "lab-edge-1":
            return SimpleNamespace(proxy_error=False, status_code=400)
        reply = cloud.create(uri, body)
        if case == "unknown":
            reply.data["org_id"] = staging.PROD
        if case == "late":
            cloud.devices[staging.WEST][1]["router_id"] = "10.0.0.4"
        return reply

    cloud.session.mist_post.side_effect = submit
    if case == "drift":
        cloud.devices[staging.WEST][2]["bgp_config"]["inside"]["bfd_multiplier"] = 9
    decision.update(switch="apply", answer="confirm" if case == "cancel" else "CONFIRM")
    result = client.post(PAGE, data=decision)
    assert result.status_code == 200 and b"PRIVATE-DEVICE" not in result.data
    check_profile_results(cloud, case, result.data)


def check_profile_results(cloud: staging.Cloud, case: str, result: bytes) -> None:
    """Check actual destination bodies instead of relying on the operator status alone."""
    calls = {"drift": 0, "cancel": 0, "unknown": 1, "late": 1}.get(case, 2)
    assert cloud.session.mist_post.call_count == calls
    if case == "cancel":
        assert b"Canceled" in result
        return
    if case in ("unknown", "drift", "late"):
        assert (b"check failed" if case == "drift" else b"Unknown") in result
        assert b"Profile 2: Skipped" in result
        return
    assert len(cloud.profiles) == (1 if case == "rejected" else 2)
    assert b"Created and verified" in result
    for profile in cloud.profiles:
        check_profile_body(profile)


def check_profile_body(profile: dict) -> None:
    """Check that each name retains its own router, peer, and policy action."""
    offset = int(profile["name"][-1]) + 1
    assert profile["router_id"] == f"172.20.1.{offset}"
    assert profile["networks"] == [{"name": "users", "vlan_id": 40, "subnet": "172.20.1.0/24", "gateway": "172.20.1.9"}]
    group = profile["bgp_config"]["inside"]
    assert group["local_as"] == 64510 + offset and group["bfd_multiplier"] == offset + 1
    assert list(group["neighbors"]) == [f"172.20.1.{offset + 10}"]
    term = profile["routing_policies"]["edge"]["terms"][0]
    assert term["actions"]["accept"] is (offset == 2) and term["matching"]["prefix"] == ["172.20.1.128/25"]
    assert "PRIVATE-DEVICE" not in json.dumps(profile) and "10.0.0." not in json.dumps(profile)


def test_changed_device_policy_stops_template_review(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud
) -> None:
    """Bind the policy on the second router to the original comparison proof."""
    client, _ = operator_client
    switch_cloud.dual_routers()
    fields = selected_fields(client)
    fields["component"] = ["fabric_topology", "networks", "switch_templates", "routing"]
    page = client.post(PAGE, data=fields)
    assert page.status_code == 200 and b"Device routing: two source gateways." in page.data
    proof = re.findall(rb'name="selection_proof" value="([^"]+)"', page.data)[0].decode()
    fields.update(switch="selected_review", name="lab-floor", selection_proof=proof)
    policy = switch_cloud.devices[staging.WEST][2]["routing_policies"]["edge"]
    policy["terms"][0]["actions"]["accept"] = True
    rejected = client.post(PAGE, data=fields)
    assert rejected.status_code == 422 and b"The selection or comparison changed." in rejected.data
    assert b"campus-switch-apply" not in rejected.data
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["routing", "infrastructure", "overlap", "private", "missing"])
def test_selected_routing_preview(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str
) -> None:
    """Translate embedded policies and peers only after the entire address plan passes."""
    client, _ = operator_client
    fields = selected_fields(client)
    peer = {"neighbor_as": 64513, "import_policy": "edge"}
    group = {"via": "lan", "type": "external", "local_as": 64512, "bfd_multiplier": 4, "networks": ["users"]}
    switch_cloud.gateway["bgp_config"] = {"transit": {**group, "neighbors": {"10.0.0.3": peer}}}
    match = {"protocol": ["evpn"], "prefix": ["10.0.0.64/26"], "as_path": [64513, 64513]}
    edge = {"name": "fabric-in", "matching": match, "actions": {"accept": False}}
    switch_cloud.detail["routing_policies"] = {"edge": {"terms": [edge]}}
    term = {"matching": {"prefix": ["10.0.0.128/25"]}, "actions": {"accept": True}}
    if case != "missing":
        switch_cloud.gateway["routing_policies"] = {"edge": {"terms": [term]}}
    if case == "private":
        peer["password"] = "PRIVATE-MARKER"
    if case in ("infrastructure", "overlap"):
        prefix = "10.1.0.0/24" if case == "infrastructure" else "10.0.0.0/25"
        switch_cloud.detail["networks"]["other"] = {"subnet": prefix, "vlan_id": 41}
    response = client.post(PAGE, data=fields)
    if case == "routing":
        assert response.status_code == 200 and response.data.count(b"Prefix: 10.0.0.0/24") == 1
        assert b"172.20.1.3" in response.data and b"172.20.1.128/25" in response.data
        assert b"bfd_multiplier" in response.data and b"64513" in response.data
        assert b"fabric-in" in response.data and b"172.20.1.64/26" in response.data
        assert b"10.0.0.64/26" not in response.data
    else:
        assert response.status_code == 422 and b"campus-device-report" not in response.data
    assert b"PRIVATE-MARKER" not in response.data and b"campus-switch-apply" not in response.data
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["no_gateway", "spoke", "ids_only"])
def test_comparison_without_review(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str
) -> None:
    """Never offer a partial pair or a review based only on identifiers."""
    client, _ = operator_client
    fields = selected_fields(client)
    if case == "no_gateway":
        del fields["device_type"]
    elif case == "spoke":
        switch_cloud.gateway["type"] = "spoke"
    else:
        fields.update(fabric_pool="", fabric_protected="")
    page = client.post(PAGE, data=fields)
    assert page.status_code == 200 and b"campus-device-report" in page.data
    assert b"campus-selected-review" not in page.data and b"selection_proof" not in page.data
    assert (f"/api/v1/orgs/{staging.PROD}/gatewaytemplates/{staging.OTHER}" in switch_cloud.paths) == (
        case != "ids_only"
    )
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["create", "rejected", "unknown", "changed", "empty", "collision", "mixed", "drift"])
def test_switch_profiles(operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str) -> None:
    """Verify independent names and interface maps with one common allocation."""
    client, _ = operator_client
    cloud = switch_cloud
    cloud.mapped_switches()
    for index, device in enumerate(cloud.devices[staging.WEST], 1):
        interface = {"ip": f"10.0.0.{index}", "type": "static", "evpn_anycast": False}
        device.update(org_id=staging.PROD, networks={"users": {"vlan_id": 40, "subnet": "10.0.0.0/24"}})
        device["other_ip_configs"] = {} if case == "empty" else {"users": interface}
    fields = selected_fields(client)
    del fields["device_type"]
    components = ["fabric_topology", "device_configuration", "networks"]
    fields.update(device=[staging.FLOOR, staging.OTHER], component=components)
    page = client.post(PAGE, data=fields)
    if case == "empty":
        assert page.status_code == 200 and b"campus-selected-profiles" not in page.data
        cloud.session.mist_post.assert_not_called()
        return
    assert b"Review 2 unattached switch profiles" in page.data
    proof = re.findall(rb'name="selection_proof" value="([^"]+)"', page.data)[0].decode()
    fields.update(switch="profile_review", name="lab-core", selection_proof=proof)
    check_switch_review(client, cloud, fields, case)


def check_switch_review(client: FlaskClient, cloud: staging.Cloud, fields: dict[str, object], case: str) -> None:
    """Refuse a different decision, a cross-type collision, or changed source evidence."""
    if case == "collision":
        cloud.profiles.append({"id": staging.NEW, "org_id": staging.LAB, "type": "gateway", "name": "LAB-CORE-2"})
    if case == "mixed":
        fields["switch"] = "selected_review"
    review = client.post(PAGE, data=fields)
    cloud.session.mist_post.assert_not_called()
    if case in ("collision", "mixed"):
        assert review.status_code == 422 and b"campus-switch-apply" not in review.data
        return
    assert b"lab-core-2" in review.data and b"10.0.0.2" not in review.data
    decision = form_proofs(review.data)
    for key in ("reference", "review_proof"):
        decision[key] = re.findall(rf'name="{key}" value="([^"]+)"'.encode(), review.data)[0].decode()
    assert decision["reference"].startswith("switches-2-")
    if case == "changed":
        cloud.devices[staging.WEST][1]["other_ip_configs"]["users"]["ip"] = "10.0.0.20"
    if case == "drift":
        cloud.session.mist_get.side_effect = staging.profile_read(cloud, "changed")
    submit_switch_profiles(client, cloud, decision, case)


def submit_switch_profiles(client: FlaskClient, cloud: staging.Cloud, decision: dict[str, str], case: str) -> None:
    """Check actual POST bodies and distinguish a rejection from an uncertain result."""

    def submit(uri: str, body: dict[str, object]) -> object:
        """Keep both VLAN maps independent, even when the first submission fails."""
        offset = int(str(body["name"])[-1])
        assert body["type"] == "switch" and body["networks"] == {"users": {"vlan_id": 40, "subnet": "172.20.1.0/24"}}
        settings = {"type": "static", "ip": f"172.20.1.{offset}", "evpn_anycast": False}
        assert body["other_ip_configs"] == {"users": settings}
        if case in ("unknown", "rejected") and offset == 1:
            return SimpleNamespace(proxy_error=False, status_code=500 if case == "unknown" else 400)
        return cloud.create(uri, body)

    cloud.session.mist_post.side_effect = submit
    result = client.post(PAGE, data={**decision, "switch": "apply", "answer": "CONFIRM"})
    assert cloud.session.mist_post.call_count == {"changed": 0, "unknown": 1, "drift": 1}.get(case, 2)
    first = {"changed": b"The review", "unknown": b"Unknown", "rejected": b"Mist rejected"}.get(case, b"Created")
    assert b"Profile 1: " + first in result.data
    second = b"Skipped" if case in ("changed", "unknown") else b"Created and verified"
    if case == "drift":
        second = b"The review expired or a check failed"
    assert b"Profile 2: " + second in result.data


@pytest.mark.parametrize("case", ["changed", "vlan", "subnet", "absent", "empty"])
def test_switch_interface_comparison(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str
) -> None:
    """Compare only explicit addresses on the same network and check drift at confirmation."""
    client, _ = operator_client
    switch = switch_cloud.devices[staging.WEST][0]
    network = {"vlan_id": 50 if case == "vlan" else 40, "subnet": "10.0.0.0/25" if case == "subnet" else "10.0.0.0/24"}
    switch.update(org_id=staging.PROD, networks={"users": network})
    interface = {"type": "static", "ip": "10.0.0.17", "evpn_anycast": False}
    if case != "absent":
        switch["other_ip_configs"] = {} if case == "empty" else {"users": interface}
    fields = selected_fields(client)
    fields["component"] = ["fabric_topology", "device_configuration", "networks", "switch_templates"]
    page = client.post(PAGE, data=fields)
    if case in ("vlan", "subnet"):
        assert page.status_code == 422 and b"campus-selected-review" not in page.data
    elif case in ("absent", "empty"):
        expected = b"no interface map" if case == "absent" else b"empty interface map"
        assert page.status_code == 200 and expected in page.data
    else:
        assert page.status_code == 200 and b"172.20.1.17" in page.data and b"10.0.0.17" not in page.data
        assert b"evpn_anycast" in page.data and b"false" in page.data
        confirm_interface_change(client, fields, page.data, interface)
    switch_cloud.session.mist_post.assert_not_called()


def confirm_interface_change(
    client: FlaskClient, fields: dict[str, object], comparison: bytes, interface: dict[str, object]
) -> None:
    """Change only the source anycast flag after review and require a blocked action."""
    proof = re.findall(rb'name="selection_proof" value="([^"]+)"', comparison)[0].decode()
    fields.update(switch="selected_review", name="lab-floor", selection_proof=proof)
    review = client.post(PAGE, data=fields)
    assert review.status_code == 200 and b"172.20.1.17" not in review.data
    decision = form_proofs(client.get(PAGE).data)
    for key in ("reference", "review_proof"):
        decision[key] = re.findall(rf'name="{key}" value="([^"]+)"'.encode(), review.data)[0].decode()
    interface["evpn_anycast"] = True
    response = client.post(PAGE, data={**decision, "switch": "apply", "answer": "CONFIRM"})
    assert response.status_code == 200 and b"The review expired or a check failed." in response.data
    assert b"Created and verified" not in response.data


@pytest.mark.parametrize("case", ["unsupported", "foreign", "contradiction"])
def test_selected_template_refusal(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str
) -> None:
    """A source diagnostic requires the correct owner and matching derived evidence."""
    client, _ = operator_client
    switch_cloud.detail["switch_matching"] = {"rules": ["private-marker"]}
    if case == "foreign":
        switch_cloud.detail["org_id"] = staging.LAB
    if case == "contradiction":
        switch_cloud.derived[0]["networks"] = {}
    reply = client.post(PAGE, data=selected_fields(client))
    assert reply.status_code == 422 and b"private-marker" not in reply.data
    assert (b"source switch_matching" in reply.data) == (case == "unsupported")
    assert b"campus-selected-review" not in reply.data and b"campus-switch-apply" not in reply.data
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize(
    "case", ["pair", "choices", "devices", "pool", "settings", "proof", "mixed", "drift", "interface", "profile"]
)
def test_review_selected_templates(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str
) -> None:
    """Bind the report to the exact choice and reject drift even during the new worker review."""
    client, _ = operator_client
    interface = {"type": "static", "ip": "10.0.0.7", "netmask": "/24", "secondary_ips": ["10.2.0.17/26"]}
    if case in ("pair", "interface"):
        switch_cloud.gateway["ip_configs"] = {"users": interface}
    if case in ("pair", "profile"):
        switch_cloud.detail["port_usages"] = {"desk": {"mode": "access", "port_network": "users"}}
        switch_cloud.detail["dhcp_snooping"] = {"enabled": True, "all_networks": False, "networks": ["users"]}
    fields = selected_fields(client)
    page = client.post(PAGE, data=fields)
    assert page.status_code == 200 and b"campus-selected-review" in page.data
    proof = re.findall(rb'name="selection_proof" value="([^"]+)"', page.data)[0].decode()
    fields.update(switch="selected_review", name="lab-floor", selection_proof=proof)
    if case == "choices":
        fields["component"] = ["fabric_topology", "networks", "switch_templates"]
    if case == "devices":
        fields["device_type"] = ["switch", "gateway"]
    if case == "pool":
        fields["fabric_pool"] = "172.20.0.0/21"
    if case == "settings":
        switch_cloud.gateway["router_id"] = "10.0.0.4"
    if case == "interface":
        interface["ip"] = "10.0.0.8"
    if case == "profile":
        switch_cloud.detail["port_usages"]["desk"]["disabled"] = True
    if case == "proof":
        fields["selection_proof"] = fields["inventory_proof"]
    if case == "mixed":
        fields["answer"] = "CONFIRM"
    if case == "drift":
        change_during_review(switch_cloud)
    response = client.post(PAGE, data=fields)
    if case == "pair":
        assert response.status_code == 200 and b"Create two unattached templates" in response.data
        assert b"Prefix: 10.1.0.0/24 -&gt; 172.20.2.0/24" in response.data
        assert b"172.20.1.7" in response.data and b"10.0.0.7" not in response.data
        assert b"172.20.3.17/26" in response.data and b"10.2.0.17/26" not in response.data
        assert b"port_usages" in response.data and b"desk" in response.data
        assert b"dhcp_snooping" in response.data and b"all_networks" in response.data
    else:
        assert response.status_code == (400 if case == "mixed" else 422)
        assert b"campus-switch-apply" not in response.data
        if case == "drift":
            assert b"The template or address map changed" in response.data
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize(
    "case",
    [
        "unchanged",
        "device",
        "network",
        "role",
        "underlay",
        "policy",
        "between",
        "device-proxy",
        "fabric-next",
        "device-owner",
        "router-owner",
        "router-bfd",
        "router-route",
        "router-interface",
        "switch-between",
        "link",
        "pod",
        "removed",
        "revoked",
        "expired",
    ],
)
def test_source_after_review(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Change the source only after the browser receives its single-use approval form."""
    client, _ = operator_client
    switch_cloud.dual_routers()
    fields = selected_fields(client)
    fields["component"].append("routing")
    if case == "switch-between":
        fields["component"].append("device_configuration")
        switch_cloud.devices[staging.WEST][0].update(org_id=staging.PROD, other_ip_configs={})
    page = client.post(PAGE, data=fields)
    proof = re.findall(rb'name="selection_proof" value="([^"]+)"', page.data)[0].decode()
    fields.update(switch="selected_review", name="lab-floor", selection_proof=proof)
    review = client.post(PAGE, data=fields)
    assert review.status_code == 200 and b"Create two unattached templates" in review.data
    assert b"EVPN, and both gateway routing reports again." in review.data
    decision = form_proofs(review.data)
    for key in ("reference", "review_proof"):
        decision[key] = re.findall(rf'name="{key}" value="([^"]+)"'.encode(), review.data)[0].decode()
    change_source(switch_cloud, case)
    if case == "expired":
        expire_during_source_read(switch_cloud, monkeypatch)
    response = client.post(PAGE, data={**decision, "switch": "apply", "answer": "CONFIRM"})
    expected = {"unchanged": 2, "between": 1, "switch-between": 1}.get(case, 0)
    assert response.status_code == 200 and switch_cloud.session.mist_post.call_count == expected
    assert response.data.count(b"Created and verified") == expected
    assert (b"Gateway: Skipped" in response.data) == (expected == 0)
    assert client.post(PAGE, data={**decision, "switch": "apply", "answer": "CONFIRM"}).status_code == 422
    assert switch_cloud.session.mist_post.call_count == expected


@pytest.mark.parametrize("case", ["create", "changed", "single", "proof", "blocked", "pool"])
def test_site_from_comparison(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str
) -> None:
    """The third action needs both templates and fresh selected device evidence."""
    client, _ = operator_client
    fields = selected_fields(client)
    if case == "single":
        fields["component"] = ["fabric_topology", "networks", "switch_templates"]
    if case == "blocked":
        switch_cloud.application_policy()
        fields["component"] = [
            "fabric_topology",
            "networks",
            "switch_templates",
            "gateway_templates",
            "application_policies",
        ]
    page = client.post(PAGE, data=fields)
    assert (b"campus-selected-site" in page.data) == (case not in ("single", "blocked"))
    proof = re.findall(rb'name="selection_proof" value="([^"]+)"', page.data)[0].decode()
    if case == "pool":
        fields["fabric_pool"] = "172.20.0.0/21"
    fields.update(switch="selected_site_review", name="lab-floor", selection_proof="bad" if case == "proof" else proof)
    review = client.post(PAGE, data=fields)
    if case in ("single", "proof", "blocked", "pool"):
        assert review.status_code == 422 and b"campus-switch-apply" not in review.data
        switch_cloud.session.mist_post.assert_not_called()
        return
    assert b"Create both templates and the new site" in review.data and b"selected fabric comparison" in review.data
    confirm_selected_site(client, switch_cloud, review.data, case == "changed")


def confirm_selected_site(client: FlaskClient, cloud: staging.Cloud, review: bytes, changed: bool) -> None:
    """Change only source topology evidence after the two independent template submissions."""
    decision = form_proofs(review)
    for key in ("reference", "review_proof"):
        decision[key] = re.findall(rf'name="{key}" value="([^"]+)"'.encode(), review)[0].decode()

    def submit(uri: str, body: dict[str, object]) -> object:
        """A late topology change must prevent the site without deleting the templates."""
        reply = cloud.create(uri, body)
        if changed and uri == staging.GATEWAYS:
            cloud.options["underlay"]["as_base"] = 64513
        return reply

    cloud.session.mist_post.side_effect = submit
    response = client.post(PAGE, data={**decision, "switch": "apply", "answer": "CONFIRM"})
    assert response.status_code == 200 and cloud.session.mist_post.call_count == (2 if changed else 3)
    assert (b"Created and verified the new site" in response.data) == (not changed)
    assert len(cloud.target) == len(cloud.gateways) == 1


def expire_during_source_read(cloud: staging.Cloud, monkeypatch: pytest.MonkeyPatch) -> None:
    """Cross the review deadline during the new source preflight, not during the lab read."""
    clock = Mock(return_value=0.0)
    monkeypatch.setattr("src.mist.access.auth.operator.worker.campus.staging.monotonic", clock)

    def read(uri: str, query: dict[str, str] | None = None) -> object:
        """Expire the review when the source network list returns."""
        if uri == f"/api/v1/orgs/{staging.PROD}/networks":
            clock.return_value = float("inf")
        return cloud.read(uri, query)

    cloud.session.mist_get.side_effect = read


def change_device_read(cloud: staging.Cloud, case: str) -> None:
    """Keep the returned device values identical while invalidating one source page."""
    path = f"/api/v1/sites/{staging.WEST}/devices"
    start = cloud.paths.count(path)

    def read(uri: str, query: dict[str, str] | None = None) -> object:
        """Fail only the first inventory or the subsequent switch role lookup."""
        response = cloud.read(uri, query)
        if uri == path:
            number = cloud.paths.count(path) - start
            if case == "device-proxy" and number == 1:
                response.proxy_error = True
            if case == "fabric-next" and number == 2:
                response.next = "unexpected"
        return response

    cloud.session.mist_get.side_effect = read


def change_devices(cloud: staging.Cloud, case: str) -> None:
    """Check owner, authorization, routing, and membership changes separately."""
    devices = cloud.devices[staging.WEST]
    if case in ("device-proxy", "fabric-next"):
        change_device_read(cloud, case)
    elif case in ("device-owner", "router-owner"):
        devices[0 if case == "device-owner" else 1]["org_id"] = staging.LAB
    elif case == "router-bfd":
        devices[1]["bgp_config"]["inside"]["bfd_multiplier"] = 5
    elif case == "router-route":
        devices[2]["extra_routes"] = {"0.0.0.0/0": {"via": "10.0.0.17"}}
    elif case == "router-interface":
        devices[2]["networks"] = [{"name": "users", "subnet": "10.0.0.0/24"}]
        devices[2]["ip_configs"] = {"users": {"ip": "10.0.0.61", "type": "static", "netmask": "24"}}
    elif case == "removed":
        devices.pop()
    elif case == "revoked":
        cloud.grant["role"] = "read"


def change_source(cloud: staging.Cloud, case: str) -> None:
    """Keep template bodies and destination inventories unchanged during source drift."""
    change_devices(cloud, case)
    if case == "device":
        cloud.devices[staging.WEST][1]["model"] = "SSR130"
    if case == "network":
        cloud.source_networks[0]["gateway"] = "10.0.0.23"
    if case == "role":
        cloud.members[0]["role"] = "access"
    if case == "link":
        cloud.members[0]["downlinks"] = ["0200000000cc"]
    if case == "pod":
        cloud.members[1]["pod"] = 2
    if case == "underlay":
        cloud.options["underlay"]["as_base"] = 64514
    if case == "policy":
        cloud.devices[staging.WEST][2]["routing_policies"]["edge"]["terms"][0]["actions"]["accept"] = True
    if case in ("between", "switch-between"):

        def create(uri: str, body: dict[str, object]) -> object:
            """Keep the first successful submission but change source evidence before the second."""
            result = cloud.create(uri, body)
            if case == "switch-between":
                cloud.devices[staging.WEST][0].pop("other_ip_configs")
            else:
                cloud.members[0]["role"] = "access"
            return result

        cloud.session.mist_post.side_effect = create


def change_during_review(cloud: staging.Cloud) -> None:
    """Change the gateway after the fresh comparison, before the administrator review."""
    path = f"/api/v1/orgs/{staging.PROD}/gatewaytemplates/{staging.OTHER}"

    def read(uri: str, query: dict[str, str] | None = None) -> object:
        """The third detail GET occurs inside the review."""
        if uri == path and cloud.paths.count(path) == 2:
            cloud.gateway["router_id"] = "10.0.0.5"
        return cloud.read(uri, query)

    cloud.session.mist_get.side_effect = read


def test_lab_fabric_failure_hides_both_reports(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud
) -> None:
    """Withhold the source roles if the lab response names another site."""
    client, _ = operator_client
    fields = {key: value for key, value in switch_fields().items() if key.endswith(("_org", "_site")) or key == "msp"}
    fields.update(form_proofs(client.get(PAGE).data))
    page = client.post(PAGE, data={**fields, "switch": "devices"})
    proof = re.findall(rb'name="inventory_proof" value="([^"]+)"', page.data)[0].decode()
    switch_cloud.lab_fabric.append({**switch_cloud.fabric, "org_id": staging.LAB})
    fields.update(inventory_proof=proof, switch="compare", device=staging.FLOOR, component="fabric_topology")
    response = client.post(PAGE, data=fields)
    assert response.status_code == 422 and b"Lab EVPN roles are unavailable" in response.data
    assert b"campus-device-report" not in response.data and b"role border" not in response.data
    assert b"campus-switch-apply" not in response.data
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["inherited", "direct", "missing", "exhausted", "comparison", "gateway", "router"])
def test_preview_protects_lab_switch_networks(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str
) -> None:
    """An unselected template can still contain the lab management network."""
    client, _ = operator_client
    fields = {key: value for key, value in switch_fields().items() if key.endswith(("_org", "_site")) or key == "msp"}
    fields.update(form_proofs(client.get(PAGE).data))
    page = client.post(PAGE, data={**fields, "switch": "devices"})
    proof = re.findall(rb'name="inventory_proof" value="([^"]+)"', page.data)[0].decode()
    fields.update(inventory_proof=proof, switch="compare", device=staging.FLOOR)
    fields["component"] = ["fabric_topology", "networks"]
    if case != "comparison":
        fields.update(fabric_pool="172.20.0.0/22", fabric_protected="172.20.0.0/24")
    if case in {"direct", "missing", "comparison"}:
        switch_cloud.lab_site["networktemplate_id"] = staging.OTHER
    if case in {"gateway", "router"}:
        switch_cloud.lab_gateways.append({"id": staging.FLOOR, "org_id": staging.LAB})
        subnet = "172.20.1.128/25" if case == "gateway" else "192.0.2.0/24"
        router = "172.20.1.9" if case == "router" else "192.0.2.1"
        switch_cloud.gateways.append(
            {
                "id": staging.FLOOR,
                "org_id": staging.LAB,
                "name": "hidden-lab",
                "router_id": router,
                "networks": [{"name": "private", "subnet": subnet}],
            }
        )
    elif case not in {"missing", "comparison"}:
        switch_cloud.lab_derived.append({"id": staging.OTHER, "org_id": staging.LAB})
    prefix = "172.20.0.0/22" if case == "exhausted" else "172.20.1.128/25"
    networks = {"management": {"vlan_id": 20, "subnet": prefix}}
    switch_cloud.target.append({"id": staging.OTHER, "org_id": staging.LAB, "name": "hidden-lab", "networks": networks})
    response = client.post(PAGE, data=fields)
    if case == "comparison":
        assert response.status_code == 200 and b"campus-device-report" in response.data
        assert staging.LAB_DERIVED not in switch_cloud.paths
    elif case in {"missing", "exhausted"}:
        assert response.status_code == 422 and b"campus-device-report" not in response.data
    else:
        assert response.status_code == 200 and b"172.20.2.9" in response.data and b"172.20.3.0/24" in response.data
    assert b"hidden-lab" not in response.data and b"172.20.1.9" not in response.data
    switch_cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("foreign", b"Network comparison unavailable"),
        ("partial", b"Enter both a lab pool"),
        ("blocked", b"Unsupported network records"),
        ("missing", b"references a missing network"),
        ("overlap", b"source overlaps"),
        ("exhausted", b"no free block"),
        ("invalid", b"Check the lab pool"),
    ],
)
def test_fabric_preview_refuses_partial_evidence(
    operator_client: tuple[FlaskClient, Mock], switch_cloud: staging.Cloud, case: str, message: bytes
) -> None:
    """Failed second reads and allocation errors must not expose a partial report or an approval."""
    client, _ = operator_client
    fields = {key: value for key, value in switch_fields().items() if key.endswith(("_org", "_site")) or key == "msp"}
    fields.update(form_proofs(client.get(PAGE).data))
    page = client.post(PAGE, data={**fields, "switch": "devices"})
    proof = re.findall(rb'name="inventory_proof" value="([^"]+)"', page.data)[0].decode()
    fields.update(inventory_proof=proof, switch="compare", device=staging.FLOOR)
    fields.update(fabric_pool="invalid" if case == "invalid" else "172.20.0.0/22")
    fields.update(fabric_protected="" if case == "partial" else "172.20.0.0/24")
    fields["component"] = ["fabric_topology", "networks"]
    if case in {"foreign", "exhausted"}:
        owner = staging.PROD if case == "foreign" else staging.LAB
        switch_cloud.networks.append({"id": staging.NEW, "org_id": owner, "name": "lab", "subnet": "172.20.0.0/22"})
    if case == "blocked":
        switch_cloud.source_networks[1]["unsupported"] = "private"
    if case == "missing":
        switch_cloud.source_networks[0]["routed_for_networks"] = ["voice"]
    if case == "overlap":
        switch_cloud.options["auto_loopback_subnet"] = "10.0.0.0/24"
    response = client.post(PAGE, data=fields)
    assert response.status_code == 422 and message in response.data
    assert b"campus-device-report" not in response.data and b"Source network users" not in response.data
    assert b"campus-switch-apply" not in response.data and b"172.20.1.9" not in response.data
    switch_cloud.session.mist_post.assert_not_called()


def test_device_browser_selection(
    page: Page, campus_server: str, flask_app: Flask, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Use both selection modes in Chromium and check the live worker report without a write."""
    service = flask_app.extensions[RUNTIME_KEY].bridge.service
    monkeypatch.setattr(service, "_worker_factory", private_client)
    monkeypatch.setattr(service, "_export_root", tmp_path / "operator_exports")
    opened = service.open("operator@example.invalid", "synthetic-password", cloud_host="api.mist.com")
    assert opened.ok is True
    try:
        page.context.add_cookies([{"name": SESSION_COOKIE_NAME, "value": opened.token, "url": campus_server}])
        page.goto(campus_server + PAGE)
        page.get_by_test_id("campus-switch-start").click()
        select_sites(page)
        page.get_by_test_id("campus-devices").click()
        for key in ("device-" + staging.FLOOR, "type-gateway", "component-routing", "component-networks"):
            page.get_by_test_id("campus-" + key).check()
        page.get_by_test_id("campus-component-gateway_templates").check()
        page.get_by_test_id("campus-component-fabric_topology").check()
        page.get_by_test_id("campus-fabric-pool").fill("172.20.0.0/22")
        page.get_by_test_id("campus-fabric-protected").fill("172.20.0.0/24")
        page.get_by_test_id("campus-compare").click()
        report = page.get_by_test_id("campus-device-report")
        for text in (staging.FLOOR, staging.OTHER, "gateway: requested 1, lab 0, shortage 1", "Routing, BGP, and BFD"):
            expect(report).to_contain_text(text)
        expect(report).to_contain_text(f"Source gateway template: direct {staging.OTHER}. Derived: {staging.OTHER}.")
        expect(report).to_contain_text("Lab gateway template: direct missing. Derived: none.")
        expect(report).to_contain_text("Source routing reference: voice -> users")
        expect(report).to_contain_text("10.1.0.0/24 -> 172.20.2.0/24")
        expect(report).to_contain_text("Distinct lab switch and gateway template prefixes checked: 0.")
        expect(report).to_contain_text('"gateway": "172.20.1.9"')
        expect(report).to_contain_text('"router_id": "172.20.1.2"')
        expect(report).to_contain_text('"gateway_templates"')
        expect(report).not_to_contain_text('"network_templates"')
        expect(report).to_contain_text("Source unresolved network: transit")
        expect(report).to_contain_text("Lab organization networks: 0 supported, 0 blocked.")
        expect(report).to_contain_text("Settings unavailable in this comparison: Routing, BGP, and BFD")
        expect(report).to_contain_text("switch model EX4400-48P: requested 1, lab 0")
        expect(report).to_contain_text("switch model EX4100-48P: requested 0, lab 1")
        expect(report).to_contain_text(f"Source switch {staging.FLOOR}: role border, topology {staging.OTHER}.")
        expect(report).to_contain_text(f"Lab switch {staging.NEW}: role unavailable.")
        expect(report).not_to_contain_text("0200000000ab")
        expect(report).to_contain_text("These IDs do not establish inheritance order")
        expect(page.get_by_test_id("campus-switch-apply")).to_have_count(0)
        page.get_by_test_id("campus-selected-name").fill("lab-edge")
        page.get_by_test_id("campus-selected-review").click()
        review = page.get_by_test_id("campus-switch-review")
        expect(review).to_contain_text("Create one unattached gateway template: lab-edge")
        expect(review).not_to_contain_text("Create one unattached switch template")
        page.get_by_test_id("campus-switch-cancel").click()
        expect(page.get_by_test_id("campus-switch-status")).to_contain_text("Canceled")
    finally:
        service.close(opened.token)


@pytest.fixture
def review_login(
    flask_app: Flask, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, request: pytest.FixtureRequest
) -> Iterator[str]:
    """Give each browser its own worker and result database, even for identical lab names."""
    service = flask_app.extensions[RUNTIME_KEY].bridge.service
    monkeypatch.setattr(service, "_worker_factory", getattr(request, "param", private_client))
    monkeypatch.setattr(service, "_export_root", tmp_path / "operator_exports")
    opened = service.open("operator@example.invalid", "synthetic-password", cloud_host="api.mist.com")
    assert opened.ok is True
    try:
        yield opened.token
    finally:
        service.close(opened.token)


@pytest.mark.parametrize("decision", [("apply", "CONFIRM"), ("apply", " CONFIRM"), ("cancel", "CONFIRM")])
def test_pending_decision(page: Page, campus_server: str, review_login: str, decision: tuple[str, str]) -> None:
    """Inspect the pending page before navigation without submitting a real decision."""
    action, answer = decision
    page.context.add_cookies([{"name": SESSION_COOKIE_NAME, "value": review_login, "url": campus_server}])
    page.goto(campus_server + PAGE)
    page.get_by_test_id("campus-switch-start").click()
    select_switch_scope(page, family="pair")
    page.get_by_test_id("campus-switch-answer").fill(answer)
    form = page.get_by_test_id("campus-switch-form")
    decisions = form.evaluate(
        """(form, action) => {
          const button = form.querySelector(`[value="${action}"]`);
          const submit = () => form.dispatchEvent(new SubmitEvent("submit", {
            submitter: button, bubbles: true, cancelable: true
          }));
          return [submit(), submit(), new FormData(form, button).get("switch")];
        }""",
        action,
    )
    assert decisions == [True, False, action]
    message = page.get_by_test_id("campus-progress")
    confirmed = decision == ("apply", "CONFIRM")
    expected = "The switch runs first." if confirmed else "Canceling the review without a creation request."
    expect(message).to_contain_text(expected)
    expect(message).not_to_contain_text("lab-floor")
    if confirmed:
        page.evaluate('window.dispatchEvent(new PageTransitionEvent("pageshow", {persisted: true}))')
    else:
        page.evaluate('document.dispatchEvent(new Event("misthelper:operator-session-ended"))')
    expect(message).to_have_count(0)
    expect(form).to_have_count(0)


def test_pending_read_restores_controls(page: Page, campus_server: str, review_login: str) -> None:
    """A restored read-only page needs a session check and usable controls."""
    page.context.add_cookies([{"name": SESSION_COOKIE_NAME, "value": review_login, "url": campus_server}])
    page.goto(campus_server + PAGE)
    start = page.get_by_test_id("campus-switch-start")
    expect(start).to_be_visible()
    start.evaluate("""button => button.form.dispatchEvent(new SubmitEvent("submit", {
          submitter: button, bubbles: true, cancelable: true
        }))""")
    message = page.get_by_test_id("campus-progress")
    expect(message).to_contain_text("Checking MSP access for this login.")
    expect(page.get_by_test_id("campus-form")).to_have_attribute("inert", "")
    page.evaluate('window.dispatchEvent(new PageTransitionEvent("pagehide", {persisted: true}))')
    expect(message).to_be_hidden()
    page.evaluate('window.dispatchEvent(new PageTransitionEvent("pageshow", {persisted: true}))')
    expect(start).to_be_visible()
    expect(message).to_be_hidden()
    with page.expect_request(lambda request: request.url == campus_server + PAGE and request.method == "POST") as sent:
        start.click()
    assert sent.value.post_data_json["switch"] == "msps"
    expect(page.get_by_test_id("campus-switch-msp")).to_be_visible()
    select_sites(page)
    lookup = page.get_by_test_id("campus-gateway-result")
    lookup.evaluate("""button => button.form.dispatchEvent(new SubmitEvent("submit", {
          submitter: button, bubbles: true, cancelable: true
        }))""")
    expect(message).to_contain_text("Reading the saved result.")
    expect(message).not_to_contain_text("submission")


@pytest.mark.parametrize("paired", [False, True])
def test_switch_browser_review(page: Page, campus_server: str, review_login: str, paired: bool) -> None:
    """Exercise the production portal and worker pipe with synthetic Mist responses in the child."""
    page.context.add_cookies([{"name": SESSION_COOKIE_NAME, "value": review_login, "url": campus_server}])
    page.goto(campus_server + PAGE)
    page.get_by_test_id("campus-switch-start").click()
    expect(page.get_by_test_id("campus-switch-msp")).to_contain_text(f"Name unavailable ({staging.MSP})")
    select_switch_scope(page, family="pair" if paired else "switch")
    review = page.get_by_test_id("campus-switch-review")
    for text in ("Production", "West", "Test", "East", "172.20.1.0/24", "Another client", "lab-floor"):
        expect(review).to_contain_text(text)
    page.get_by_test_id("campus-switch-answer").fill("CONFIRM")
    page.get_by_test_id("campus-switch-cancel").click()
    expect(page.get_by_test_id("campus-switch-status")).to_contain_text("Canceled")
    expect(review).to_have_count(0)
    assert page.url == campus_server + PAGE
    for family in ("pair",) if paired else ("switch", "gateway"):
        confirm_and_check_result(page, family)


@pytest.mark.parametrize("review_login", [build_client], indirect=True)
@pytest.mark.parametrize("answer", ["CONFIRM", "confirm"])
def test_evpn_build_browser(page: Page, campus_server: str, review_login: str, answer: str) -> None:
    """The reviewed generation action must not imply that a topology became active."""
    page.context.add_cookies([{"name": SESSION_COOKIE_NAME, "value": review_login, "url": campus_server}])
    page.goto(campus_server + PAGE)
    page.get_by_test_id("campus-switch-start").click()
    select_sites(page)
    page.get_by_test_id("campus-devices").click()
    page.get_by_test_id("campus-pairs").fill("2:1,1:2")
    page.get_by_test_id("campus-fabric-pool").fill(staging.POOL.pool)
    page.get_by_test_id("campus-fabric-protected").fill(staging.POOL.protected)
    page.get_by_test_id("campus-build-name").fill("lab-floor")
    page.get_by_test_id("campus-build-review").click()
    review = page.get_by_test_id("campus-switch-review")
    expect(review).to_contain_text(f"{staging.FLOOR} -> {staging.USER}")
    assert "overwrite=false" in review.inner_text() and "02000000" not in review.inner_text()
    assert f"{staging.USER}. Direct fabric port roles: different." in review.inner_text()
    assert f"{staging.NEW}. Direct fabric port roles: matching." in review.inner_text()
    assert "Source overrides against direct lab roles: member matching, topology different." in review.inner_text()
    assert (
        "member unavailable, topology unavailable." in review.inner_text()
        and "PRIVATE-OVERRIDE" not in review.inner_text()
    )
    assert "PRIVATE-PORT" not in review.inner_text() and "xe-0/0/41" not in review.inner_text()
    assert "172.20.1.0/24" in review.inner_text() and "downlinks" in review.inner_text()
    assert "Building A" in review.inner_text()
    page.get_by_test_id("campus-switch-answer").fill(answer)
    page.get_by_test_id("campus-switch-apply").click()
    expected = "Mist generated matching EVPN infrastructure" if answer == "CONFIRM" else "Canceled the EVPN build"
    expect(page.get_by_test_id("campus-switch-status")).to_contain_text(expected)


@pytest.mark.parametrize("review_login", [mapping_client], indirect=True)
def test_device_map_browser(page: Page, campus_server: str, review_login: str) -> None:
    """Use the displayed lab order, not a model-based guess, to map each source peer."""
    page.context.add_cookies([{"name": SESSION_COOKIE_NAME, "value": review_login, "url": campus_server}])
    page.goto(campus_server + PAGE)
    page.get_by_test_id("campus-switch-start").click()
    select_sites(page)
    page.get_by_test_id("campus-devices").click()
    expect(page.get_by_test_id("campus-lab-devices")).to_contain_text("2. " + staging.USER)
    page.get_by_test_id("campus-pairs").fill("1:2,2:1")
    page.get_by_test_id("campus-map").click()
    report = page.get_by_test_id("campus-device-report")
    expect(report).to_contain_text(f"Lab switch {staging.USER}: role border")
    assert f"downlinks {staging.NEW}, ESI-LAG none" in report.inner_text()
    assert page.get_by_test_id("campus-switch-apply").count() == 0


@pytest.mark.parametrize("review_login", [dual_profile_client], indirect=True)
def test_switch_profile_browser(page: Page, campus_server: str, review_login: str) -> None:
    """Use the signed switch-only selection and read the verified result by its full name."""
    page.context.add_cookies([{"name": SESSION_COOKIE_NAME, "value": review_login, "url": campus_server}])
    page.goto(campus_server + PAGE)
    page.get_by_test_id("campus-switch-start").click()
    select_sites(page)
    page.get_by_test_id("campus-devices").click()
    page.get_by_test_id("campus-device-" + staging.FLOOR).check()
    for component in ("fabric_topology", "networks", "device_configuration"):
        page.get_by_test_id("campus-component-" + component).check()
    page.get_by_test_id("campus-fabric-pool").fill("172.20.0.0/21,fd00::/62")
    page.get_by_test_id("campus-fabric-protected").fill(staging.POOL.protected + ",fd00::/64")
    page.get_by_test_id("campus-compare").click()
    expect(page.get_by_text(f"Interface sources for {staging.FLOOR}: member.", exact=False)).to_be_visible()
    page.get_by_test_id("campus-selected-name").fill("lab-core")
    page.get_by_test_id("campus-selected-profiles").click()
    review = page.get_by_test_id("campus-switch-review")
    expect(review).to_contain_text("172.20.2.17")
    expect(review).to_contain_text("fd00:0:0:1::42")
    assert "172.20.1.17" not in review.inner_text() and "0200000000ab" not in review.inner_text()
    assert "2001:db8:2::42" not in review.inner_text()
    assert f"Source switch {staging.FLOOR} -> new unattached switch profile lab-core-1" in review.inner_text()
    expect(page.get_by_test_id("campus-switch-apply")).to_have_text("Create 1 unattached switch profile")
    page.get_by_test_id("campus-switch-answer").fill("CONFIRM")
    page.get_by_test_id("campus-switch-apply").click()
    expect(page.get_by_test_id("campus-switch-status")).to_contain_text("Profile 1: Created and verified")
    check_browser_profile(page, "lab-core-1")


@pytest.mark.parametrize("review_login", [router_client], indirect=True)
@pytest.mark.parametrize("combined", [False, True])
def test_gateway_profile_browser(page: Page, campus_server: str, review_login: str, combined: bool) -> None:
    """Use the real login worker and recover the second profile by its exact name."""
    page.context.add_cookies([{"name": SESSION_COOKIE_NAME, "value": review_login, "url": campus_server}])
    page.goto(campus_server + PAGE)
    page.get_by_test_id("campus-switch-start").click()
    select_sites(page)
    page.get_by_test_id("campus-devices").click()
    page.get_by_test_id("campus-device-" + staging.FLOOR).check()
    page.get_by_test_id("campus-type-gateway").check()
    if combined:
        page.get_by_test_id("campus-component-device_configuration").check()
    for component in ("fabric_topology", "networks", "routing", "routing_policies"):
        page.get_by_test_id("campus-component-" + component).check()
    page.get_by_test_id("campus-fabric-pool").fill("172.20.0.0/21,fd00::/62")
    page.get_by_test_id("campus-fabric-protected").fill(staging.POOL.protected + ",fd00::/64")
    page.get_by_test_id("campus-compare").click()
    page.get_by_test_id("campus-selected-name").fill("lab-edge")
    page.get_by_test_id("campus-selected-profiles").click()
    review = page.get_by_test_id("campus-switch-review")
    expect(review).to_contain_text("172.20.4.12/26")
    expect(review).to_contain_text("local-tools")
    expect(review).to_contain_text("bgp-only-clients")
    expect(review).to_contain_text("172.20.4.73")
    expect(review).to_contain_text("172.20.4.89")
    expect(review).not_to_contain_text("10.3.0.9")
    expect(review).to_contain_text("172.20.2.101")
    expect(review).to_contain_text("172.20.2.102")
    expect(review).not_to_contain_text("10.0.0.101")
    expect(review).to_contain_text("fd00:0:0:1::61")
    expect(review).to_contain_text("fd00:0:0:1::62")
    assert "lab-edge-1" in review.inner_text() and "lab-edge-2" in review.inner_text()
    if combined:
        assert f"Source switch {staging.FLOOR} -> new unattached switch profile lab-edge-1" in review.inner_text()
        assert f"Source gateway {staging.USER} -> new unattached gateway profile lab-edge-3" in review.inner_text()
        expect(review).to_contain_text("fd00:0:0:1::17")
    page.get_by_test_id("campus-switch-answer").fill("CONFIRM")
    page.get_by_test_id("campus-switch-apply").click()
    last = 3 if combined else 2
    expect(page.get_by_test_id("campus-switch-status")).to_contain_text(f"Profile {last}: Created and verified")
    for suffix in (("1", "2", "3") if combined else ("1", "2")):
        check_browser_profile(page, "lab-edge-" + suffix)


@pytest.mark.parametrize(
    "review_login,linked", [(policy_client, False), (linked_client, True)], indirect=["review_login"]
)
@pytest.mark.parametrize("paired", [False, True])
def test_inline_policy_browser(page: Page, campus_server: str, review_login: str, paired: bool, linked: bool) -> None:
    """Exercise the separate application decision with a real worker login and Chromium."""
    page.context.add_cookies([{"name": SESSION_COOKIE_NAME, "value": review_login, "url": campus_server}])
    page.goto(campus_server + PAGE)
    page.get_by_test_id("campus-switch-start").click()
    select_sites(page)
    page.get_by_test_id("campus-devices").click()
    page.get_by_test_id("campus-device-" + staging.FLOOR).check()
    page.get_by_test_id("campus-type-gateway").check()
    for component in ("fabric_topology", "networks", "gateway_templates", "application_policies"):
        page.get_by_test_id("campus-component-" + component).check()
    if paired:
        page.get_by_test_id("campus-component-switch_templates").check()
    page.get_by_test_id("campus-fabric-pool").fill(staging.POOL.pool)
    page.get_by_test_id("campus-fabric-protected").fill(staging.POOL.protected)
    page.get_by_test_id("campus-compare").click()
    page.get_by_test_id("campus-selected-name").fill("lab-floor" if paired else "lab-edge")
    expect(page.get_by_test_id("campus-selected-site")).to_have_count(0)
    page.get_by_test_id("campus-selected-review").click()
    review = page.get_by_test_id("campus-switch-review")
    if linked:
        expect(review).to_contain_text('Verified lab policy links in rule order: ["first"]')
        assert "servicepolicy_id" not in review.inner_text()
    else:
        expect(review).to_contain_text("Verified service references only")
    expect(review).to_contain_text("172.20.1.64/26")
    expect(review).not_to_contain_text("10.0.0.64/26")
    assert re.findall(r'"action": "([^"]+)"', review.inner_text()) == ["deny", "allow"]
    assert re.findall(r'"local_routing": (true|false)', review.inner_text()) == ["false", "true"]
    assert re.findall(r'"appqoe": \{"enabled": (true|false)\}', review.inner_text()) == ["true", "false"]
    expect(review).to_contain_text('"app_subcategories": ["Video", "Audio"]')
    expect(review).to_contain_text('"failover_policy": "non_revertible"')
    expect(review).to_contain_text('"ssr_relaxed_tcp_state_enforcement": true')
    assert '"client_limit_down": 0' in review.inner_text() and '"sle_enabled": false' in review.inner_text()
    check_policy_creation(page, paired)


def check_policy_creation(page: Page, paired: bool) -> None:
    """Confirm the exact number of reviewed templates without a site action."""
    page.get_by_test_id("campus-switch-answer").fill("CONFIRM")
    page.get_by_test_id("campus-switch-apply").click()
    result = page.get_by_test_id("campus-switch-status")
    if paired:
        expect(result).to_contain_text("Switch: Created and verified")
        expect(result).to_contain_text("Gateway: Created and verified")
    else:
        expect(result).to_contain_text("Created and verified one unattached template")


@pytest.mark.parametrize("review_login", [router_client], indirect=True)
def test_site_profiles_browser(page: Page, campus_server: str, review_login: str) -> None:
    """Require a separate button and one final confirmation for the six new objects."""
    page.context.add_cookies([{"name": SESSION_COOKIE_NAME, "value": review_login, "url": campus_server}])
    page.goto(campus_server + PAGE)
    page.get_by_test_id("campus-switch-start").click()
    select_site_comparison(page, profiles=True)
    review = page.get_by_test_id("campus-switch-review").inner_text()
    assert "New site: lab-floor" in review and "lab-floor-3" in review and "172.20.4.12/26" in review
    assert "Protected site: Test" in review and "172.20.2.17" in review and "172.20.2.2" in review
    assert "bgp-only" in review and "policy-only" in review
    assert "172.20.4.64/28" in review and "172.20.4.80/28" in review
    page.get_by_test_id("campus-switch-answer").fill("CONFIRM")
    page.get_by_test_id("campus-switch-apply").click()
    status = page.get_by_test_id("campus-switch-status").inner_text()
    assert "Profile 3: Created and verified" in status and "Created and verified the new site" in status
    for suffix in ("1", "2", "3"):
        check_browser_profile(page, "lab-floor-" + suffix)
    check_browser_site(page)


def check_browser_profile(page: Page, name: str) -> None:
    """Return to the scope picker and read the saved outcome without address fields."""
    page.get_by_test_id("campus-switch-back").click()
    page.get_by_test_id("campus-switch-start").click()
    select_sites(page)
    page.get_by_test_id("campus-switch-name").fill(name)
    page.get_by_test_id("campus-profile-result").click()
    saved = page.get_by_test_id("campus-switch-status")
    expect(saved).to_contain_text(f"Saved profile result for {name}")
    assert saved.inner_text() == (
        f"Saved profile result for {name}: Created and verified the device profile. No device assignment occurred."
    )


def select_site_comparison(page: Page, *, profiles: bool = False) -> None:
    """Request a new site from both selected templates without supplying any template IDs."""
    select_sites(page)
    page.get_by_test_id("campus-devices").click()
    page.get_by_test_id("campus-device-" + staging.FLOOR).check()
    page.get_by_test_id("campus-type-gateway").check()
    for component in ("fabric_topology", "networks", "switch_templates", "gateway_templates"):
        page.get_by_test_id("campus-component-" + component).check()
    if profiles:
        for component in ("device_configuration", "routing", "routing_policies"):
            page.get_by_test_id("campus-component-" + component).check()
    page.get_by_test_id("campus-fabric-pool").fill("172.20.0.0/21,fd00::/62" if profiles else staging.POOL.pool)
    page.get_by_test_id("campus-fabric-protected").fill(staging.POOL.protected + (",fd00::/64" if profiles else ""))
    page.get_by_test_id("campus-compare").click()
    page.get_by_test_id("campus-selected-name").fill("lab-floor")
    if profiles:
        page.get_by_test_id("campus-selected-site-profiles").click()
        return
    page.get_by_test_id("campus-selected-site").click()
    expect(page.get_by_test_id("campus-switch-review")).to_contain_text("10.1.0.0/24 -> 172.20.2.0/24")


@pytest.mark.parametrize("selected", [False, True])
def test_new_site_browser(page: Page, campus_server: str, review_login: str, selected: bool) -> None:
    """A separate review names the protected site and the new site before the decision."""
    page.context.add_cookies([{"name": SESSION_COOKIE_NAME, "value": review_login, "url": campus_server}])
    page.goto(campus_server + PAGE)
    page.get_by_test_id("campus-switch-start").click()
    if selected:
        select_site_comparison(page)
    else:
        select_switch_scope(page, automatic=True, family="site")
    review = page.get_by_test_id("campus-switch-review")
    expect(review).to_contain_text("Protected site: Test")
    expect(review).to_contain_text("New site: lab-floor")
    expect(review).to_contain_text("172.20.1.2")
    page.get_by_test_id("campus-switch-answer").fill("CONFIRM")
    page.get_by_test_id("campus-switch-apply").click()
    result = page.get_by_test_id("campus-switch-status")
    expect(result).to_contain_text("Created and verified the new site")
    assert result.inner_text() == (
        "Switch and gateway templates: created and verified. "
        "Site: Created and verified the new site and both template assignments. No device moved."
    )
    check_browser_site(page)


def check_browser_site(page: Page) -> None:
    """Verify the saved site under the same original protection scope."""
    page.get_by_test_id("campus-switch-back").click()
    page.get_by_test_id("campus-switch-start").click()
    select_switch_scope(page, lookup=True, family="site")
    saved = page.get_by_test_id("campus-switch-status")  # Wait for the lookup, not the earlier creation response.
    expect(saved).to_contain_text("Saved site result for lab-floor")
    assert saved.inner_text() == (
        "Saved site result for lab-floor: Created and verified the new site and both template assignments. "
        "No device moved."
    )


def confirm_and_check_result(page: Page, family: str) -> None:
    """A fresh review can submit once after cancellation. The saved result needs no address inputs."""
    page.get_by_test_id("campus-switch-back").click()
    page.get_by_test_id("campus-switch-start").click()
    select_switch_scope(page, automatic=True, family=family)
    review = page.get_by_test_id("campus-switch-review")
    families = ("switch", "gateway") if family == "pair" else (family,)
    origin = "switch and gateway templates" if family == "pair" else f"{family} template"
    expect(review).to_contain_text(f"Source prefixes: assigned {origin}.")
    for kind in families:
        expect(review).to_contain_text(f"Direct source sites for the {kind} template: 1.")
    for kind in families:
        expect(review).to_contain_text(f"Create one unattached {kind} template: lab-floor")
    expect(review).to_contain_text("Prefix: 10.0.0.0/24 -> 172.20.1.0/24")
    page.get_by_test_id("campus-switch-answer").fill("CONFIRM")
    page.get_by_test_id("campus-switch-apply").click()
    expect(page.get_by_test_id("campus-switch-status")).to_contain_text("Created and verified")
    for kind in families:
        page.get_by_test_id("campus-switch-back").click()
        page.get_by_test_id("campus-switch-start").click()
        select_switch_scope(page, lookup=True, family=kind)
        status = page.get_by_test_id("campus-switch-status")
        expect(status).to_contain_text(f"Saved {kind} template result for lab-floor")
        expect(status).to_contain_text("Created and verified")


def select_sites(page: Page) -> None:
    """Choose both sites before the operator selects an operation."""
    fields = switch_fields()
    for step, keys in (("organizations", ["msp"]), ("sites", ["source_org", "destination_org"])):
        for key in keys:
            page.get_by_test_id("campus-switch-" + key).select_option(fields[key])
        page.get_by_test_id("campus-switch-" + step).click()
    for key in ("source_site", "destination_site"):
        page.get_by_test_id("campus-switch-" + key).select_option(fields[key])


def select_switch_scope(page: Page, *, lookup: bool = False, automatic: bool = False, family: str = "switch") -> None:
    """Exercise only named choices and never submit a write body."""
    select_sites(page)
    fields = switch_fields()
    page.get_by_test_id("campus-switch-name").fill(fields["name"])
    if lookup:
        page.get_by_test_id(f"campus-{family}-result").click()
        return
    if automatic:
        fields["sources"] = "auto"
    for key in ("sources", "pool", "protected"):
        page.get_by_test_id("campus-switch-" + key).fill(fields[key])
    page.get_by_test_id(f"campus-{family}-prepare").click()


def form_proofs(html: bytes) -> dict[str, str]:
    """Use the actual browser proofs so the test never constructs a valid session binding."""
    return {
        "csrf_token": re.findall(rb'name="csrf-token" content="([^"]+)"', html)[0].decode(),
        "campus_binding": re.findall(rb'name="campus_binding" value="([^"]+)"', html)[0].decode(),
    }


def test_operator_sign_in_is_required(flask_app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    """A shared portal account never permits a browser to open the address form."""
    client = flask_app.test_client()
    assert PAGE in client.get("/operations").get_data(as_text=True)
    response = client.get(PAGE)
    assert response.status_code == 401
    assert b"/operator/sign-in" in response.data
    assert b"campus-sources" not in response.data
    runtime = flask_app.extensions[RUNTIME_KEY]
    monkeypatch.setattr(runtime, "bridge", None)
    monkeypatch.setitem(flask_app.config, "APISESSION", object())
    assert client.get(PAGE).status_code == 503


@pytest.fixture
def operator_client(flask_app: Flask, monkeypatch: pytest.MonkeyPatch) -> tuple[FlaskClient, Mock]:
    """Use a synthetic operator lookup and an independent browser cookie jar."""
    client = flask_app.test_client()
    service = flask_app.extensions[RUNTIME_KEY].bridge.service
    status = Mock(return_value={"signed_in": True, "msp_operator": True})
    monkeypatch.setattr(service, "status", status)
    client.set_cookie(SESSION_COOKIE_NAME, "synthetic-session")
    return client, status


def test_protected_preview_and_expiry(operator_client: tuple[FlaskClient, Mock]) -> None:
    """Only the verified browser can submit prefixes. An expired session cannot reuse a form."""
    client, status = operator_client
    page = client.get(PAGE)
    assert page.status_code == 200
    status.assert_called_once_with("synthetic-session")
    proofs = form_proofs(page.data)
    fields = {"sources": "10.1.0.0/24", "pool": "192.0.2.0/23", "protected": "192.0.2.0/24", "hosts": "10.1.0.2"}
    assert client.post(PAGE, data={**fields, "campus_binding": proofs["campus_binding"]}).status_code == 400
    fields.update(proofs)
    response = client.post(PAGE, data=fields)
    assert response.status_code == 200
    assert b"192.0.3.2" in response.data and b"192.0.3.0/24" in response.data
    assert response.cache_control.no_store is True
    assert b"synthetic-session" not in response.data
    status.return_value = {"signed_in": False}
    expired = client.post(PAGE, data=fields)
    assert expired.status_code == 401
    assert b"192.0." not in expired.data and b"10.1." not in expired.data


def test_replacement_login_cannot_use_prior_form(operator_client: tuple[FlaskClient, Mock]) -> None:
    """A valid second MSP login in the same browser cannot submit the previous operator's data."""
    client, _ = operator_client
    proofs = form_proofs(client.get(PAGE).data)
    headers = {"X-Campus-Binding": proofs["campus_binding"]}
    check = client.get(PAGE + "/session", headers=headers)
    assert check.status_code == 204 and check.data == b""
    assert check.cache_control.no_store is True
    client.set_cookie(SESSION_COOKIE_NAME, "different-session")
    assert client.get(PAGE + "/session", headers=headers).status_code == 403
    fields = {"sources": "10.1.0.0/24", "pool": "192.0.2.0/23", "protected": "192.0.2.0/24", "hosts": ""}
    refused = client.post(PAGE, data={**fields, **proofs})
    assert refused.status_code == 403
    assert b"192.0.3.0" not in refused.data and b"10.1.0." not in refused.data
    assert b"campus-form" not in refused.data
    assert client.post(PAGE, data={**fields, "csrf_token": proofs["csrf_token"]}).status_code == 403
    fresh = form_proofs(client.get(PAGE).data)
    assert client.post(PAGE, data={**fields, **fresh}).status_code == 200


def test_deny_unverified_msp_and_remote_http(operator_client: tuple[FlaskClient, Mock]) -> None:
    """Reject a non-MSP account and do not resolve a cookie through remote HTTP."""
    client, status = operator_client
    status.return_value = {"signed_in": True, "msp_operator": 1}
    assert client.get(PAGE).status_code == 403
    status.reset_mock()
    # The portal accepts the local address. The operator policy must still check the original socket peer.
    remote = client.get(PAGE, environ_overrides={"werkzeug.proxy_fix.orig": {"REMOTE_ADDR": "192.0.2.10"}})
    assert remote.status_code == 403
    status.assert_not_called()
    assert remote.cache_control.no_store is True


def test_session_ends_during_calculation(operator_client: tuple[FlaskClient, Mock]) -> None:
    """Discard the result if the session expires after submission."""
    client, status = operator_client
    proofs = form_proofs(client.get(PAGE).data)
    fields = {"sources": "10.1.0.0/24", "pool": "192.0.2.0/23", "protected": "192.0.2.0/24", "hosts": ""}
    status.side_effect = [{"signed_in": True, "msp_operator": True}, {"signed_in": False}]
    response = client.post(PAGE, data={**fields, **proofs})
    assert response.status_code == 401
    assert b"192.0.3.0/24" not in response.data
    assert response.cache_control.no_store is True


def test_no_routing_input_disclosure(operator_client: tuple[FlaskClient, Mock]) -> None:
    """Reject duplicate fields and malformed routing input without returning even the prefix result."""
    client, _ = operator_client
    proofs = form_proofs(client.get(PAGE).data)
    fields = {"sources": "10.1.0.0/24", "pool": "192.0.2.0/23", "protected": "192.0.2.0/24", "hosts": ""}
    private = '{"private-value":1}'
    for routing, status in (([private, private], 400), (private, 422)):
        response = client.post(PAGE, data={**fields, **proofs, "routing": routing})
        assert response.status_code == status
        assert b"private-value" not in response.data
        assert b"192.0.3.0/24" not in response.data
        assert response.cache_control.no_store is True


@pytest.fixture
def campus_server(flask_app: Flask) -> Iterator[str]:
    """Serve the complete portal on loopback without a production socket or account."""
    with make_server("127.0.0.1", 0, flask_app, threaded=True) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join(timeout=5)


def test_browser_site_selection(
    page: Page, campus_server: str, flask_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Use live form posts, but keep all organization and site reads synthetic."""
    service = flask_app.extensions[RUNTIME_KEY].bridge.service
    monkeypatch.setattr(service, "_worker_factory", SyntheticLicensingWorker)
    source, target, first, second = (str(UUID(int=index)) for index in range(1, 5))
    choices = [{"org_id": source, "name": "North", "source": "msp"}, {"org_id": target, "name": "Lab", "source": "msp"}]
    directory = {"ok": True, "reason": "organizations", "organizations": choices, "discovery_errors": []}
    monkeypatch.setattr(service, "run_licensing", Mock(return_value=directory))
    sites = {source: {"id": first, "name": "East"}, target: {"id": second, "name": "West"}}
    reads = Mock(
        side_effect=lambda token, org: {"ok": True, "reason": "read", "truncated": False, "data": [sites[org]]}
    )
    monkeypatch.setattr(service, "read_org_sites", reads)
    opened = service.open("operator@example.invalid", "synthetic-password")
    assert opened.ok is True
    try:
        page.context.add_cookies([{"name": SESSION_COOKIE_NAME, "value": opened.token, "url": campus_server}])
        page.goto(campus_server + PAGE)
        page.get_by_test_id("campus-select-sites").click()
        check_site_choices(page, (source, target, first, second))
        assert page.url == campus_server + PAGE
        assert [item.args for item in reads.call_args_list] == [(opened.token, source), (opened.token, target)] * 2
    finally:
        service.close(opened.token)


def check_site_choices(page: Page, values: tuple[str, ...]) -> None:
    """Choose both organizations before their sites and show the pair with the address translation."""
    source, target, first, second = values
    page.get_by_test_id("campus-source-org").select_option(source)
    page.get_by_test_id("campus-destination-org").select_option(target)
    page.get_by_test_id("campus-list-sites").click()
    page.get_by_test_id("campus-source-site").select_option(first)
    page.get_by_test_id("campus-destination-site").select_option(second)
    page.get_by_test_id("campus-sources").fill("10.1.0.0/24")
    page.get_by_test_id("campus-pool").fill("192.0.2.0/23")
    page.get_by_test_id("campus-protected").fill("192.0.2.0/24")
    page.get_by_test_id("campus-preview").click()
    result = page.get_by_test_id("campus-result")
    for text in ("North", "East", "Lab", "West", source, target, first, second, "192.0.3.0/24"):
        expect(result).to_contain_text(text)


def test_site_directory_binding(operator_client: tuple[FlaskClient, Mock], monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject a duplicate field or a replaced login before the first worker read."""
    client, _ = operator_client
    service = client.application.extensions[RUNTIME_KEY].bridge.service
    reader = Mock()
    monkeypatch.setattr(service, "run_licensing", reader)
    data = {**form_proofs(client.get(PAGE).data), "scope": "organizations"}
    assert client.post(PAGE, data={**data, "scope": ["organizations", "sites"]}).status_code == 400
    client.set_cookie(SESSION_COOKIE_NAME, "replacement-session")
    assert client.post(PAGE, data=data).status_code == 403
    reader.assert_not_called()


def test_browser_preview(page: Page, campus_server: str, flask_app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    """Check the actual browser form, the operator session store, and revocation without a live login."""
    service = flask_app.extensions[RUNTIME_KEY].bridge.service
    monkeypatch.setattr(service, "_worker_factory", SyntheticLicensingWorker)
    page.goto(campus_server + "/operations")
    page.get_by_test_id("operations-campus-clone").click()
    expect(page.get_by_test_id("campus-sign-in")).to_be_visible()
    opened = service.open("operator@example.invalid", "synthetic-password")
    assert opened.ok is True
    try:
        page.context.add_cookies([{"name": SESSION_COOKIE_NAME, "value": opened.token, "url": campus_server}])
        page.get_by_test_id("campus-recheck").click()
        page.get_by_test_id("campus-sources").fill("10.1.0.0/24")
        page.get_by_test_id("campus-pool").fill("192.0.2.0/23")
        page.get_by_test_id("campus-protected").fill("192.0.2.0/24")
        page.get_by_test_id("campus-hosts").fill("10.1.0.9")
        settings = '{"via":"lan","type":"internal","local_as":65001,"neighbors":{"10.1.0.2":{"neighbor_as":65001}}}'
        other = settings.replace("10.1.0.2", "10.1.0.1")
        pair = f'{{"gateways":{{"10.1.0.1":{settings},"10.1.0.2":{other}}},"policies":{{}}}}'
        fabric = '"fabric":{"options":{"auto_loopback_subnet":"10.1.0.128/25"},"networks":[]}'
        page.get_by_test_id("campus-routing").fill(pair[:-1] + "," + fabric + "}")
        page.get_by_test_id("campus-preview").click()
        expect(page.get_by_test_id("campus-result")).to_contain_text("192.0.3.9")
        expect(page.get_by_test_id("campus-routing-result")).to_contain_text("192.0.3.1")
        expect(page.get_by_test_id("campus-routing-result")).to_contain_text("192.0.3.2")
        expect(page.get_by_test_id("campus-routing-result")).to_contain_text("192.0.3.128/25")
        expect(page.get_by_test_id("campus-routing-result")).not_to_contain_text("10.1.0.")
        expect(page.get_by_test_id("campus-design")).to_contain_text("Layer 3 eBGP comparison unavailable")
        assert page.url == campus_server + PAGE
        check_template_example(page)
    finally:
        service.close(opened.token)
    page.goto(campus_server + PAGE)
    expect(page.get_by_test_id("campus-form")).to_have_count(0)
    expect(page.get_by_test_id("campus-sign-in")).to_be_visible()


def check_template_example(page: Page) -> None:
    """Submit the visible help example so a stale template format fails in the browser."""
    page.get_by_test_id("campus-routing-summary").click()
    example = page.get_by_test_id("campus-routing-example").locator("pre").inner_text()
    page.get_by_test_id("campus-sources").fill("10.10.0.0/24,10.20.0.0/24")
    page.get_by_test_id("campus-pool").fill("192.0.0.0/16")
    page.get_by_test_id("campus-protected").fill("192.0.0.0/24")
    page.get_by_test_id("campus-routing").fill(example)
    page.get_by_test_id("campus-preview").click()
    result = page.get_by_test_id("campus-routing-result")
    expect(result).to_contain_text("192.0.2.64/26")
    expect(result).to_contain_text('"router_id": "192.0.2.2"')
    expect(result).to_contain_text('"action": "allow"')
    expect(result).to_contain_text('"name": "lab-access"')
    expect(result).to_contain_text('"template": "floor"')
    expect(result).not_to_contain_text("10.20.0.")
    expect(result).not_to_contain_text("destination_names")
    expect(result).not_to_contain_text("MX example")
    expect(page.get_by_test_id("campus-design")).to_contain_text("local AS 65001")
    expect(page.get_by_test_id("campus-design")).to_contain_text("BFD multiplier unavailable")
    check_name_conflict(page, example)
    page.get_by_test_id("campus-sources").fill("10.10.0.0/24,10.20.0.0/24")
    page.get_by_test_id("campus-pool").fill("192.0.0.0/16")
    page.get_by_test_id("campus-protected").fill("192.0.0.0/24")
    page.get_by_test_id("campus-routing").fill(example.replace('"services":["tools"]', '"services":["missing"]'))
    page.get_by_test_id("campus-preview").click()
    expect(page.get_by_test_id("campus-notice")).to_contain_text("Supply each service")
    expect(page.get_by_test_id("campus-result")).to_have_count(0)


def check_name_conflict(page: Page, example: str) -> None:
    """Use the visible example to verify that a destination conflict hides the entire result."""
    page.get_by_test_id("campus-sources").fill("10.10.0.0/24,10.20.0.0/24")
    page.get_by_test_id("campus-pool").fill("192.0.0.0/16")
    page.get_by_test_id("campus-protected").fill("192.0.0.0/24")
    page.get_by_test_id("campus-routing").fill(example.replace("existing-switch", "FLOOR"))
    page.get_by_test_id("campus-preview").click()
    expect(page.get_by_test_id("campus-notice")).to_contain_text("already has a switch template name")
    expect(page.get_by_test_id("campus-result")).to_have_count(0)


@pytest.mark.parametrize("trigger", ["focus", "timer", "replacement"])
def test_open_preview_expires(
    page: Page, campus_server: str, flask_app: Flask, monkeypatch: pytest.MonkeyPatch, trigger: str
) -> None:
    """Revocation clears a displayed result and unsent edits without a manual reload."""
    service = flask_app.extensions[RUNTIME_KEY].bridge.service
    monkeypatch.setattr(service, "_worker_factory", SyntheticLicensingWorker)
    opened = service.open("operator@example.invalid", "synthetic-password")
    assert opened.ok is True
    try:
        if trigger == "timer":
            page.clock.install()
        page.context.add_cookies([{"name": SESSION_COOKIE_NAME, "value": opened.token, "url": campus_server}])
        page.goto(campus_server + PAGE)
        page.get_by_test_id("campus-sources").fill("10.1.0.0/24")
        page.get_by_test_id("campus-pool").fill("192.0.2.0/23")
        page.get_by_test_id("campus-protected").fill("192.0.2.0/24")
        page.get_by_test_id("campus-preview").click()
        expect(page.get_by_test_id("campus-result")).to_contain_text("192.0.3.0/24")
        page.get_by_test_id("campus-hosts").fill("10.1.0.23")
    finally:
        service.close(opened.token)
    if trigger == "replacement":
        check_replacement_login(page, campus_server, flask_app)
    elif trigger == "timer":
        page.clock.fast_forward(16000)
    else:
        page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.get_by_test_id("campus-expired")).to_be_visible()
    expect(page.get_by_test_id("campus-form")).to_have_count(0)
    expect(page.get_by_test_id("campus-result")).to_have_count(0)
    assert "192.0.3.0/24" not in page.content()


def check_replacement_login(page: Page, campus_server: str, flask_app: Flask) -> None:
    """A new valid session must not reveal a previous tab after a page restore."""
    service = flask_app.extensions[RUNTIME_KEY].bridge.service
    page.evaluate("window.dispatchEvent(new Event('pagehide'))")
    expect(page.get_by_test_id("campus-result")).to_be_hidden()
    replacement = service.open("operator@example.invalid", "synthetic-password")
    assert replacement.ok is True
    try:
        page.context.add_cookies([{"name": SESSION_COOKIE_NAME, "value": replacement.token, "url": campus_server}])
        with page.expect_response(campus_server + PAGE + "/session") as check:
            page.evaluate("window.dispatchEvent(new Event('pageshow'))")
        assert check.value.status == 403
    finally:
        service.close(replacement.token)
