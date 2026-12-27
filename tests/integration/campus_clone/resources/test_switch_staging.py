"""Exercise the private switch template operation without contacting a Mist cloud."""

import json
import logging
import sqlite3
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import asdict, replace
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import pytest
import requests
from mistapi.__api_request import APIRequest

from src.interfaces.campus_clone.cli.requests.review import BuildDisplay, SwitchDisplay
from src.interfaces.campus_clone.cli.requests.switch import SavedTemplate, SwitchFlow, SwitchOutcome
from src.interfaces.campus_clone.domain.plan.source import RouterEvidence, SourceEvidence
from src.interfaces.campus_clone.domain.selection import SiteScope
from src.interfaces.campus_clone.planning.addressing.placement.preview import PreviewError
from src.interfaces.campus_clone.planning.composition.services import ServiceMatches
from src.mist.access.auth.operator.worker.campus.composition import CampusReads
from src.mist.access.auth.operator.worker.campus.staging import SwitchStaging
from src.mist.access.auth.operator.worker.campus.staging.commands import SwitchCommand, SwitchCommands
from src.mist.access.auth.operator.worker.campus.staging.history import SwitchHistory
from src.mist.access.auth.operator.worker.campus.staging.inventory.generation.report import BuildReport
from src.mist.access.auth.operator.worker.campus.staging.schema import (
    Allocation,
    BuildRequest,
    PolicyPairRequest,
    PolicyRequest,
    SiteReview,
    SwitchRequest,
    SwitchScope,
)
from src.operations.execution.firmware_policy.recovery.backup import BackupAccess
from tests.support.campus.cloud import (
    DESTINATION,
    EAST,
    FLOOR,
    GATEWAYS,
    LAB,
    LAB_DERIVED,
    LAB_NETWORKS,
    MSP,
    NEW,
    NEW_SITE,
    OTHER,
    PROD,
    PROFILES,
    SITES,
    TRANSLATED,
    USER,
    WEST,
    CampusTransport,
)

SOURCE = SiteScope(PROD, WEST)
TARGET = SiteScope(LAB, EAST)
POOL = Allocation("10.0.0.0/24", "172.20.0.0/22", "172.20.0.0/24")
REQUEST = SwitchRequest(MSP, SOURCE, TARGET, "lab-floor", POOL, family="switch")
EDGE_BODY = {
    "name": "lab-floor",
    "type": "standalone",
    "router_id": "172.20.1.2",
    "networks": [{"name": "users", "subnet": "172.20.1.0/24", "gateway": "172.20.1.1"}],
}
TEMPLATES = [("switch", DESTINATION, TRANSLATED), ("gateway", GATEWAYS, EDGE_BODY)]


@pytest.fixture(autouse=True)
def private_acl(monkeypatch: pytest.MonkeyPatch) -> None:
    """Supply a private test ACL without running a Windows process for each database access."""
    if sys.platform == "win32":
        owner = "S-1-5-21-1"
        rules = [{"sid": owner, "allowed": True, "rights": 1}]
        document = {"current": owner, "owner": owner, "null_dacl": False, "rules": rules}
        monkeypatch.setattr(BackupAccess, "windows_document", Mock(return_value=document))


class Cloud(CampusTransport):
    """Add a local planner for tests that do not start a worker."""

    def __init__(self, directory: Path) -> None:
        """Bind the fixture to the test directory and the synthetic operator."""
        super().__init__()
        self.staging = SwitchStaging(self.session, self.identity, directory)


@pytest.mark.parametrize("family", ["switch", "gateway"])
@pytest.mark.parametrize(
    "case", ["complete", "shared", "direct", "partial", "missing", "absent", "multiple", "foreign"]
)
def test_derived_only_source(tmp_path: Path, family: str, case: str) -> None:
    """A derived source needs two null fields and one complete record before each creation."""
    cloud = Cloud(tmp_path)
    switch = family == "switch"
    field = "networktemplate_id" if switch else "gatewaytemplate_id"
    detail = cloud.detail if switch else cloud.gateway
    records = cloud.derived if switch else cloud.source_gateways
    records[:] = [{**detail, "site_id": WEST}]
    cloud.source_sites[0][field] = cloud.source_site[field] = None
    if case == "shared":
        cloud.source_sites.append({"id": str(UUID(int=112)), "org_id": PROD, field: detail["id"]})
    if case == "missing":
        del cloud.source_sites[0][field]
    if case == "absent":
        del cloud.source_site[field]
    if case == "partial":
        del records[0]["networks"]
    if case == "multiple":
        records.append({"id": NEW, "org_id": PROD})
    if case == "foreign":
        records[0]["site_id"] = EAST
    check_derived_review(cloud, replace(REQUEST, family=family), case, field)


@pytest.mark.parametrize("value", [40.0, True, "40"])
def test_derived_only_setting_type(tmp_path: Path, value: object) -> None:
    """A numerically equal value with a different JSON type cannot prove complete settings."""
    cloud = Cloud(tmp_path)
    cloud.source_site["networktemplate_id"] = cloud.source_sites[0]["networktemplate_id"] = None
    network = {**cloud.detail["networks"]["users"], "vlan_id": value}
    cloud.derived = [{**cloud.detail, "networks": {"users": network}}]
    reply = exchange(SwitchCommands(cloud.staging), "review", **asdict(REQUEST))
    assert reply == {"ok": False, "reason": "switch_unavailable"}
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("change", ["removed", "replaced", "partial", "altered", "revoked"])
def test_derived_only_late_change(tmp_path: Path, change: str) -> None:
    """The selected site can lose its derived template while the organization detail remains unchanged."""
    cloud = Cloud(tmp_path)
    cloud.source_site["networktemplate_id"] = cloud.source_sites[0]["networktemplate_id"] = None
    cloud.derived = [cloud.detail.copy()]
    review = cloud.staging.prepare(REQUEST)

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Change the derived list only after the organization returns its original template."""
        response = cloud.read(uri, query)
        if uri == f"/api/v1/orgs/{PROD}/networktemplates/{FLOOR}":
            if change == "removed":
                cloud.derived = []
            elif change == "replaced":
                cloud.derived = [{**cloud.detail, "id": NEW}]
            elif change == "partial":
                cloud.derived = [{"id": FLOOR, "org_id": PROD}]
            elif change == "altered":
                cloud.derived = [{**cloud.detail, "networks": {}}]
            else:
                cloud.grant.clear()
        return response

    cloud.session.mist_get.side_effect = read
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    cloud.session.mist_post.assert_not_called()


def check_derived_review(cloud: Cloud, request: SwitchRequest, case: str, field: str) -> None:
    """A direct reassignment to the same identifier must invalidate a previously verified copy."""
    commands = SwitchCommands(cloud.staging)
    reply = exchange(commands, "review", **asdict(request))
    if case not in ("complete", "shared", "direct"):
        assert reply == {"ok": False, "reason": "switch_unavailable"}
        cloud.session.mist_post.assert_not_called()
        return
    review = SwitchDisplay.parse(request, reply)
    origin = review.review.source_template
    assert origin.derived_only is True and origin.usage == (int(case == "shared"), 0)
    assert f"Source {request.family} assignment: derived only." in review.lines()
    if case == "direct":
        cloud.source_sites[0][field] = cloud.source_site[field] = origin.identity[0]
    result = exchange(commands, "apply", reference=reply["reference"], answer="CONFIRM")
    assert result == {"ok": True, "status": "blocked" if case == "direct" else "created"}
    assert cloud.session.mist_post.call_count == int(case != "direct")


@pytest.mark.parametrize("change", ["order", "replace", "missing", "null", "new"])
def test_shared_template_sites(tmp_path: Path, change: str, caplog: pytest.LogCaptureFixture) -> None:
    """Compare identities, not counts, without releasing the other sites."""
    caplog.set_level(logging.DEBUG)
    cloud = Cloud(tmp_path)
    other = str(UUID(int=101))
    shared = {"id": other, "org_id": PROD, "name": "private-site", "networktemplate_id": FLOOR}
    omitted = {"id": str(UUID(int=102)), "org_id": PROD}
    cloud.source_sites.extend([shared, omitted, {"id": str(UUID(int=103)), "org_id": PROD, "networktemplate_id": None}])
    commands = SwitchCommands(cloud.staging)
    reply = exchange(commands, "review", **asdict(REQUEST))
    assert reply["review"]["source_template"]["usage"] == [2, 1]
    assert other not in json.dumps(reply) + caplog.text and "private-site" not in json.dumps(reply) + caplog.text
    if change == "replace":
        shared["id"] = str(UUID(int=104))
    elif change == "missing":
        del shared["networktemplate_id"]
    elif change == "null":
        omitted["networktemplate_id"] = None
    elif change == "new":
        omitted["networktemplate_id"] = FLOOR
    cloud.source_sites.reverse()
    result = exchange(commands, "apply", reference=reply["reference"], answer="CONFIRM")
    assert result == {"ok": True, "status": "created" if change == "order" else "blocked"}
    assert cloud.session.mist_post.call_count == int(change == "order")


@pytest.mark.parametrize("assignment", [None, NEW, "invalid", False])
def test_selected_site_disagreement(tmp_path: Path, assignment: object) -> None:
    """Do not replace an explicit list assignment with a different site detail."""
    cloud = Cloud(tmp_path)
    cloud.source_sites[0]["networktemplate_id"] = assignment
    reply = exchange(SwitchCommands(cloud.staging), "review", **asdict(REQUEST))
    assert reply == {"ok": False, "reason": "switch_unavailable"}
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["complete", "short", "proxy", "extra", "foreign", "duplicate", "revoked", "drift"])
def test_source_usage_second_page(tmp_path: Path, case: str) -> None:
    """Require the last site and its permission on both sides of the source read."""
    cloud = Cloud(tmp_path)
    cloud.source_sites.extend({"id": str(UUID(int=index)), "org_id": PROD} for index in range(100, 199))
    last = {"id": str(UUID(int=200)), "org_id": PROD, "networktemplate_id": FLOOR}
    if case == "foreign":
        last["org_id"] = LAB
    if case == "duplicate":
        last["id"] = WEST
    cloud.session.mist_get.side_effect = source_pages(cloud, last, case)
    reply = exchange(SwitchCommands(cloud.staging), "review", **asdict(REQUEST))
    if case == "complete":
        assert reply["review"]["source_template"]["usage"] == [2, 99]
    else:
        assert reply == {"ok": False, "reason": "switch_unavailable"}
    cloud.session.mist_post.assert_not_called()


def source_pages(cloud: Cloud, last: dict[str, str], case: str) -> Callable[..., SimpleNamespace]:
    """Change only the source site paging evidence in the synthetic SDK."""

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """The SDK must request the next page by number, not use the continuation as a path."""
        response = cloud.read(uri, query)
        if uri != f"/api/v1/orgs/{PROD}/sites":
            return response
        page = (query or {})["page"]
        response.headers.update({"X-Page-Total": "101", "X-Page-Page": page})
        if page == "1":
            response.next = "page-two"
            if case == "revoked":
                cloud.grant.clear()
        else:
            response.data = [] if case == "short" else [last.copy()]
            response.proxy_error = case == "proxy"
            response.next = "unexpected" if case == "extra" else None
            if case == "drift":
                last["networktemplate_id"] = NEW
        return response

    return read


def test_paired_consumer_change_between_creations(tmp_path: Path) -> None:
    """A late change to gateway usage must not remove the verified switch."""
    cloud = Cloud(tmp_path)
    site = {"id": str(UUID(int=109)), "org_id": PROD, "gatewaytemplate_id": OTHER}
    cloud.source_sites.append(site)
    pair = cloud.staging.prepare_pair(REQUEST)
    assert pair.switch.source_template.usage == (1, 1) and pair.gateway.source_template.usage == (2, 0)

    def submit(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Keep the count fixed while another site replaces the gateway consumer."""
        site["id"] = str(UUID(int=110))
        return cloud.create(uri, body)

    cloud.session.mist_post.side_effect = submit
    assert cloud.staging.apply_pair(pair, "CONFIRM") == {"switch": "created", "gateway": "blocked"}
    cloud.session.mist_post.assert_called_once_with(uri=DESTINATION, body=TRANSLATED)


@pytest.mark.parametrize("family,field", [("switch", "networktemplate_id"), ("gateway", "gatewaytemplate_id")])
@pytest.mark.parametrize("change", ["order", "replace", "reassign", "null", "omit", "other_family"])
def test_lab_site_assignments(tmp_path: Path, family: str, field: str, change: str) -> None:
    """Check the actual consumer set, not just the count or the selected site."""
    cloud = Cloud(tmp_path)
    collection = cloud.target if family == "switch" else cloud.gateways
    collection.extend({"id": key, "org_id": LAB, "name": name} for key, name in [(OTHER, "a"), (FLOOR, "b")])
    site: dict[str, object] = {"id": str(UUID(int=111)), "org_id": LAB, field: OTHER}
    cloud.lab_sites.append(site)
    request = replace(REQUEST, family=family)
    review = cloud.staging.prepare(request)
    cloud.lab_sites.reverse()
    if change == "replace":
        site["id"] = str(UUID(int=112))
    elif change == "reassign":
        site[field] = FLOOR
    elif change == "null":
        site[field] = None
    elif change == "omit":
        del site[field]
    elif change == "other_family":
        site["gatewaytemplate_id" if family == "switch" else "networktemplate_id"] = None
    assert cloud.staging.apply(review, "CONFIRM") == ("created" if change == "order" else "blocked")
    assert cloud.session.mist_post.call_count == int(change == "order")


@pytest.mark.parametrize("value", [NEW, False, "invalid"])
def test_lab_site_unknown_reference(tmp_path: Path, value: object) -> None:
    """An unverified direct assignment must not point to a future template."""
    cloud = Cloud(tmp_path)
    cloud.lab_sites.append({"id": str(UUID(int=114)), "org_id": LAB, "networktemplate_id": value})
    reply = exchange(SwitchCommands(cloud.staging), "review", **asdict(REQUEST))
    assert reply == {"ok": False, "reason": "switch_unavailable"}
    cloud.session.mist_post.assert_not_called()


def test_lab_site_contradiction(tmp_path: Path) -> None:
    """The selected site detail cannot silently override a conflicting list value."""
    cloud = Cloud(tmp_path)
    cloud.target.append({"id": OTHER, "org_id": LAB, "name": "old"})
    cloud.lab_sites[0]["networktemplate_id"] = OTHER
    cloud.lab_site["networktemplate_id"] = None
    with pytest.raises(ValueError, match="site assignments"):
        cloud.staging.prepare(REQUEST)
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("stage", ["submit", "detail"])
def test_lab_site_external_attachment(tmp_path: Path, caplog: pytest.LogCaptureFixture, stage: str) -> None:
    """Keep the reservation when another site attaches the switch before verification."""
    caplog.set_level(logging.DEBUG)
    cloud = Cloud(tmp_path)
    other = str(UUID(int=113))
    site = {"id": other, "org_id": LAB, "name": "private-lab"}
    cloud.lab_sites.append(site)
    pair = cloud.staging.prepare_pair(REQUEST)

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Change the assignment after submission or during the last detail read."""
        reply = cloud.read(uri, query)
        if cloud.target and (stage == "submit" or uri == f"{DESTINATION}/{NEW}"):
            site["networktemplate_id"] = NEW
        return reply

    cloud.session.mist_get.side_effect = read
    assert cloud.staging.apply_pair(pair, "CONFIRM") == {"switch": "unknown", "gateway": "skipped"}
    cloud.session.mist_post.assert_called_once_with(uri=DESTINATION, body=TRANSLATED)
    restarted = Cloud(tmp_path)
    assert restarted.staging.result(REQUEST) == "unknown"
    with pytest.raises(ValueError, match="uncertain"):
        restarted.staging.prepare(REQUEST)
    database = (tmp_path / "operator_exports" / ".campus" / "results.sqlite3").read_bytes()
    assert other.encode() not in database and b"private-lab" not in database
    assert other not in caplog.text and "private-lab" not in caplog.text
    assert other not in json.dumps(asdict(pair))


@pytest.mark.parametrize("template", TEMPLATES)
@pytest.mark.parametrize("change", ["inherit", "server"])
def test_late_lab_change(tmp_path: Path, template: tuple[str, str, dict], change: str) -> None:
    """A new derived assignment or protected address invalidates an apparent success."""
    cloud = Cloud(tmp_path)
    family, endpoint, body = template
    request = replace(REQUEST, family=family)
    review = cloud.staging.prepare(request)

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Change only evidence that the direct site fields cannot establish."""
        reply = cloud.read(uri, query)
        if uri == f"{endpoint}/{NEW}":
            if change == "inherit":
                records = cloud.lab_derived if family == "switch" else cloud.lab_gateways
                records.append({"id": NEW, "org_id": LAB, "site_id": EAST})
            else:
                cloud.lab_settings["ntp_servers"] = ["172.20.1.123"]
        return reply

    cloud.session.mist_get.side_effect = read
    assert cloud.staging.apply(review, "CONFIRM") == "unknown"
    cloud.session.mist_post.assert_called_once_with(uri=endpoint, body=body)
    assert Cloud(tmp_path).staging.result(request) == "unknown"


@pytest.mark.parametrize("change", ["none", "source", "destination"])
def test_snooping_verification(tmp_path: Path, change: str) -> None:
    """A changed switch control blocks submission or prevents verified success after submission."""
    cloud = Cloud(tmp_path)
    controls = {"enabled": True, "all_networks": False, "networks": ["voice", "users"], "enable_arp_spoof_check": True}
    cloud.detail["networks"]["voice"] = {"vlan_id": 60}
    cloud.detail["dhcp_snooping"] = controls
    networks = {**TRANSLATED["networks"], "voice": {"vlan_id": 60}}
    cloud.expected_switch = {**TRANSLATED, "networks": networks, "dhcp_snooping": controls}
    review = cloud.staging.prepare(REQUEST)
    assert json.loads(review.body) == cloud.expected_switch

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Return different network order only for the independent read."""
        reply = cloud.read(uri, query)
        if change == "destination" and uri == f"{DESTINATION}/{NEW}":
            reply.data = json.loads(json.dumps(reply.data))
            reply.data["dhcp_snooping"]["networks"].reverse()
        return reply

    cloud.session.mist_get.side_effect = read
    if change == "source":
        controls["enable_arp_spoof_check"] = False
    expected = {"none": "created", "source": "blocked", "destination": "unknown"}[change]
    assert cloud.staging.apply(review, "CONFIRM") == Cloud(tmp_path).staging.result(REQUEST) == expected
    assert cloud.session.mist_post.call_count == (0 if change == "source" else 1)


@pytest.mark.parametrize("change", ["none", "source", "destination"])
def test_switch_port_profiles(tmp_path: Path, change: str) -> None:
    """Verify ordered VLAN references through the independent destination read."""
    cloud = Cloud(tmp_path)
    trunk = {"mode": "trunk", "networks": ["voice", "users"], "all_networks": False}
    desk = {"mode": "access", "port_network": "users", "voip_network": "voice", "stp_edge": True}
    profiles = {"desk": desk, "floor-link": trunk}
    cloud.detail["networks"]["voice"] = {"vlan_id": 60}
    cloud.detail["port_usages"] = profiles
    networks = {**TRANSLATED["networks"], "voice": {"vlan_id": 60}}
    cloud.expected_switch = {**TRANSLATED, "networks": networks, "port_usages": profiles}
    commands = SwitchCommands(cloud.staging)
    display = SwitchDisplay.parse(REQUEST, exchange(commands, "review", **asdict(REQUEST)))
    body = json.loads(display.review.body)
    assert body == cloud.expected_switch
    if change == "source":
        desk["stp_edge"] = False
    if change == "destination":
        cloud.session.mist_get.side_effect = changed_profile(cloud)
    result = commands.run(display.decision(display.reference, "CONFIRM"))
    expected = {"none": "created", "source": "blocked", "destination": "unknown"}[change]
    assert result == {"ok": True, "status": expected}
    assert Cloud(tmp_path).staging.result(REQUEST) == expected
    assert cloud.session.mist_post.call_count == (0 if change == "source" else 1)


def changed_profile(cloud: Cloud) -> Callable[..., SimpleNamespace]:
    """Simulate a different profile only on the final organization detail GET."""

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Keep the submitted body and the collection response unchanged."""
        reply = cloud.read(uri, query)
        if uri == f"{DESTINATION}/{NEW}":
            reply.data = json.loads(json.dumps(reply.data))
            reply.data["port_usages"]["floor-link"]["networks"].reverse()
        return reply

    return read


@pytest.mark.parametrize("change", ["none", "source", "destination"])
def test_template_routing_instance(tmp_path: Path, change: str) -> None:
    """Keep the source, reviewed body, and independent detail response separate."""
    cloud = Cloud(tmp_path)
    routes = {"0.0.0.0/0": {"via": "10.0.0.9"}, "10.0.0.128/25": {"via": "10.0.0.7"}}
    mapped = {"0.0.0.0/0": {"via": "172.20.1.9"}, "172.20.1.128/25": {"via": "172.20.1.7"}}
    cloud.detail["vrf_instances"] = {"users": {"networks": ["users"], "extra_routes": routes}}
    expected = {"users": {"networks": ["users"], "extra_routes": mapped}}
    cloud.expected_switch = {**TRANSLATED, "vrf_instances": expected}
    commands = SwitchCommands(cloud.staging)
    display = SwitchDisplay.parse(REQUEST, exchange(commands, "review", **asdict(REQUEST)))
    assert json.loads(display.review.body) == cloud.expected_switch
    if change == "source":
        routes["0.0.0.0/0"]["via"] = "10.0.0.8"
    if change == "destination":
        cloud.session.mist_get.side_effect = changed_instance(cloud)
    result = commands.run(display.decision(display.reference, "CONFIRM"))
    expected_status = {"none": "created", "source": "blocked", "destination": "unknown"}[change]
    assert result == {"ok": True, "status": expected_status}
    assert Cloud(tmp_path).staging.result(REQUEST) == expected_status
    assert cloud.session.mist_post.call_count == int(change != "source")


def changed_instance(cloud: Cloud) -> Callable[..., SimpleNamespace]:
    """Simulate a missing routing instance only on the independent read."""

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Do not modify the submitted body or the stored collection."""
        reply = cloud.read(uri, query)
        if uri == f"{DESTINATION}/{NEW}":
            reply.data = {**reply.data, "vrf_instances": {}}
        return reply

    return read


@pytest.mark.parametrize("ipv6", [False, True])
@pytest.mark.parametrize("change", ["none", "source", "destination"])
def test_switch_aggregate_routes(tmp_path: Path, ipv6: bool, change: str) -> None:
    """Retain nulls, explicit zero, and false through review, submission, and detail verification."""
    cloud = Cloud(tmp_path)
    field, source, target = "aggregate_routes", "10.0.0.128/25", "172.20.1.128/25"
    users = {"vlan_id": 40, "subnet": "172.20.1.0/24"}
    request = replace(REQUEST, allocation=replace(POOL, sources="auto"))
    if ipv6:
        field, source, target = "aggregate_routes6", "2001:db8:1::80/121", "fd00:0:0:1::80/121"
        cloud.detail["networks"] = {"users": {"vlan_id": 40, "subnet6": "2001:db8:1::/64"}}
        users = {"vlan_id": 40, "subnet6": "fd00:0:0:1::/64"}
        request = replace(REQUEST, allocation=Allocation("auto", "fd00::/62", "fd00::/64"))
    settings = {"discard": False, "metric": None, "preference": 0}
    cloud.detail["vrf_instances"] = {"users": {"networks": ["users"], field: {source: settings}}}
    expected = {"users": {"networks": ["users"], field: {target: dict(settings)}}}
    cloud.expected_switch = {"name": "lab-floor", "networks": {"users": users}, "vrf_instances": expected}
    review = cloud.staging.prepare(request)
    assert json.loads(review.body) == cloud.expected_switch
    if change == "source":
        settings["preference"] = 1
    if change == "destination":
        cloud.session.mist_get.side_effect = changed_instance(cloud)
    expected_status = {"none": "created", "source": "blocked", "destination": "unknown"}[change]
    assert cloud.staging.apply(review, "CONFIRM") == expected_status
    assert cloud.session.mist_post.call_count == int(change != "source")


@pytest.mark.parametrize("change", ["none", "source", "destination"])
def test_vrf_loopback_ipv6(tmp_path: Path, change: str) -> None:
    """Keep IPv6 loopback infrastructure separate and detect a change on either side of submission."""
    cloud = Cloud(tmp_path)
    field = "evpn_auto_loopback_subnet6"
    instance = {"networks": ["users"], field: "2001:db8:2::/64"}
    cloud.detail["networks"] = {"users": {"vlan_id": 40, "subnet6": "2001:db8:1::/64"}}
    cloud.detail["vrf_instances"] = {"users": instance}
    cloud.expected_switch = {
        "name": "lab-floor",
        "networks": {"users": {"vlan_id": 40, "subnet6": "fd00:0:0:1::/64"}},
        "vrf_instances": {"users": {"networks": ["users"], field: "fd00:0:0:2::/64"}},
    }
    request = replace(REQUEST, allocation=Allocation("auto", "fd00::/62", "fd00::/64"))
    review = cloud.staging.prepare(request)
    assert json.loads(review.body) == cloud.expected_switch
    if change == "source":
        instance[field] = "2001:db8:3::/64"
    if change == "destination":
        cloud.session.mist_get.side_effect = changed_instance(cloud)
    status = {"none": "created", "source": "blocked", "destination": "unknown"}[change]
    assert cloud.staging.apply(review, "CONFIRM") == status
    assert cloud.session.mist_post.call_count == int(change != "source")


@pytest.mark.parametrize("sources", ["auto", "10.0.0.0/24,10.2.0.0/24"])
@pytest.mark.parametrize("other", [None, "10.2.0.0/24", "10.2.0.128/25"])
def test_pair_loopback_isolation(tmp_path: Path, sources: str, other: str | None) -> None:
    """A peer may share the users network but cannot claim any part of its VRF pool."""
    cloud = Cloud(tmp_path)
    field = "evpn_auto_loopback_subnet"
    cloud.detail["vrf_instances"] = {"users": {"networks": ["users"], field: "10.2.0.0/24"}}
    if other:
        cloud.gateway["networks"].append({"name": "transit", "subnet": other})
    request = replace(REQUEST, allocation=replace(POOL, sources=sources))
    commands = SwitchCommands(cloud.staging)
    reply = exchange(commands, "pair_review", **asdict(request))
    if other:
        assert reply["ok"] is False and "reference" not in reply
        cloud.session.mist_post.assert_not_called()
        return
    display = SwitchDisplay.parse(request, reply, paired=True)
    target = {"users": {"networks": ["users"], field: "172.20.2.0/24"}}
    cloud.expected_switch = {**TRANSLATED, "vrf_instances": target}
    assert json.loads(display.review.body) == cloud.expected_switch
    result = exchange(commands, "apply", reference=display.reference, answer="CONFIRM")
    assert result == {"ok": True, "switch": "created", "gateway": "created"}


@pytest.mark.parametrize("sources", ["auto", "10.0.0.0/24,10.2.0.0/24"])
def test_review_rejects_reused_loopback(tmp_path: Path, sources: str) -> None:
    """Reject a changed gateway even if both individual bodies match the approved address map."""
    cloud = Cloud(tmp_path)
    instance = {"networks": ["users"], "evpn_auto_loopback_subnet": "10.2.0.0/24"}
    cloud.detail["vrf_instances"] = {"users": instance}
    request = replace(REQUEST, allocation=replace(POOL, sources=sources))
    reply = exchange(SwitchCommands(cloud.staging), "pair_review", **asdict(request))
    gateway = json.loads(reply["gateway"]["body"])
    gateway["networks"].append({"name": "transit", "subnet": "172.20.2.0/24"})
    reply["gateway"]["body"] = json.dumps(gateway, sort_keys=True)
    with pytest.raises(PreviewError, match="Cannot verify the switch review"):
        SwitchDisplay.parse(request, reply, paired=True)
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("pool", ["10.0.0.0/24", "10.0.0.128/25", "10.2.0.1/24"])
def test_private_loopback_refusal(tmp_path: Path, pool: str) -> None:
    """Identify a source conflict without returning any part of the private template."""
    cloud = Cloud(tmp_path)
    cloud.detail["vrf_instances"] = {"users": {"networks": ["users"], "evpn_auto_loopback_subnet": pool}}
    reply = exchange(SwitchCommands(cloud.staging), "review", **asdict(REQUEST))
    assert reply == {"ok": False, "reason": "source_switch_loopbacks"}
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("drift", [False, True])
def test_pair_server_translation(tmp_path: Path, drift: bool) -> None:
    """Use one address map and preserve search order and explicit gateway flags through submission."""
    cloud = Cloud(tmp_path)
    domains = ["Lab.invalid", "voice.lab.invalid"]
    cloud.detail.update(dns_servers=["10.0.0.54", "10.0.0.53"], dns_suffix=domains, ntp_servers=[])
    cloud.gateway.update(ntp_servers=["10.0.0.123"], dnsOverride=False, ntpOverride=True)
    cloud.expected_switch = {
        **TRANSLATED,
        "dns_servers": ["172.20.1.54", "172.20.1.53"],
        "dns_suffix": domains.copy(),
        "ntp_servers": [],
    }
    request = replace(REQUEST, allocation=replace(POOL, sources="auto"))
    commands = SwitchCommands(cloud.staging)
    display = SwitchDisplay.parse(request, exchange(commands, "pair_review", **asdict(request)), paired=True)
    assert display.gateway is not None and json.loads(display.review.body) == cloud.expected_switch
    gateway = json.loads(display.gateway.body)
    assert gateway["ntp_servers"] == ["172.20.1.123"] and "dns_servers" not in gateway
    assert gateway["dnsOverride"] is False and gateway["ntpOverride"] is True
    if drift:
        domains.reverse()
    result = exchange(commands, "apply", reference=display.reference, answer="CONFIRM")
    assert result["switch"] == ("blocked" if drift else "created")
    assert cloud.session.mist_post.call_count == (0 if drift else 2)


@pytest.mark.parametrize("change", [False, True])
def test_ipv6_template_servers(tmp_path: Path, change: bool) -> None:
    """Verify the submitted IPv6 host offset through an independent destination read."""
    cloud = Cloud(tmp_path)
    cloud.detail["networks"] = {"users": {"vlan_id": 40, "subnet6": "2001:db8:1::/64"}}
    cloud.detail["dns_servers"] = ["2001:db8:1::53"]
    cloud.expected_switch = {
        "name": "lab-floor",
        "networks": {"users": {"vlan_id": 40, "subnet6": "fd00:0:0:1::/64"}},
        "dns_servers": ["fd00:0:0:1::53"],
    }
    request = replace(REQUEST, allocation=Allocation("auto", "fd00::/62", "fd00::/64"))
    review = cloud.staging.prepare(request)

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Simulate an altered server list only in the independent read."""
        reply = cloud.read(uri, query)
        if change and uri == f"{DESTINATION}/{NEW}":
            reply.data = {**reply.data, "dns_servers": []}
        return reply

    cloud.session.mist_get.side_effect = read
    assert cloud.staging.apply(review, "CONFIRM") == ("unknown" if change else "created")
    cloud.session.mist_post.assert_called_once_with(uri=DESTINATION, body=cloud.expected_switch)


def test_inherited_template_servers(inherited: Cloud) -> None:
    """An inherited host outside any named network must protect the candidate range."""
    inherited.target[0].update(dns_servers=["172.20.2.53"], ntp_servers=["172.20.2.123"])
    review = inherited.staging.prepare(REQUEST)
    assert review.prefixes == ((POOL.sources, "172.20.3.0/24"),)
    assert set(review.exclusions) == {"172.20.1.0/24", "172.20.2.53/32", "172.20.2.123/32"}
    inherited.target[0]["ntp_servers"] = ["172.20.2.124"]
    assert inherited.staging.apply(review, "CONFIRM") == "blocked"
    inherited.session.mist_post.assert_not_called()


def test_inherited_loopback_exclusion(inherited: Cloud) -> None:
    """An inherited loopback pool protects the lab even when it covers only part of a candidate."""
    instance = {"networks": ["transit"], "evpn_auto_loopback_subnet": "172.20.2.0/26"}
    inherited.target[0]["vrf_instances"] = {"transit": instance}
    review = inherited.staging.prepare(REQUEST)
    assert review.prefixes == ((POOL.sources, "172.20.3.0/24"),)
    instance["evpn_auto_loopback_subnet"] = "172.20.2.64/26"
    assert inherited.staging.apply(review, "CONFIRM") == "blocked"
    inherited.session.mist_post.assert_not_called()


def test_unmapped_aggregate_blocks_automatic_review(tmp_path: Path) -> None:
    """Do not allocate a larger range just to make a covering route fit."""
    cloud = Cloud(tmp_path)
    instance = {"networks": ["users"], "aggregate_routes": {"10.0.0.0/23": {"discard": True}}}
    cloud.detail["vrf_instances"] = {"users": instance}
    request = replace(REQUEST, allocation=replace(POOL, sources="auto"))
    response = exchange(SwitchCommands(cloud.staging), "review", **asdict(request))
    assert response["ok"] is False and "reference" not in response
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("level", ["inherited", "switch", "instance"])
def test_lab_aggregate_exclusions(inherited: Cloud, level: str) -> None:
    """Reserve even a partial intersection, then detect a new destination before submission."""
    device = inherited.devices[EAST][0]
    routes = {"172.20.2.128/25": {"discard": True, "metric": 4294967295}}
    instance = {"networks": ["transit"], "aggregate_routes": routes}
    if level == "switch":
        device["aggregate_routes"] = routes
    elif level == "instance":
        device["vrf_instances"] = {"transit": {**instance, "extra_routes": {"0.0.0.0/0": {"via": "172.20.2.7"}}}}
    else:
        inherited.target[0]["vrf_instances"] = {"transit": instance}
    review = inherited.staging.prepare(REQUEST)
    assert review.prefixes == ((POOL.sources, "172.20.3.0/24"),)
    assert ("172.20.2.7/32" in review.exclusions) == (level == "instance")
    routes["172.20.3.0/24"] = {}
    assert inherited.staging.apply(review, "CONFIRM") == "blocked"
    inherited.session.mist_post.assert_not_called()


def test_inherited_routing_instance(inherited: Cloud) -> None:
    """Exclude a lab VRF route and default next hop even outside the assigned subnet."""
    routes = {"0.0.0.0/0": {"via": "172.20.2.7"}, "172.20.2.128/25": {"via": "172.20.1.7"}}
    inherited.target[0]["vrf_instances"] = {"transit": {"networks": ["transit"], "extra_routes": routes}}
    review = inherited.staging.prepare(REQUEST)
    assert {"172.20.2.7/32", "172.20.2.128/25", "172.20.1.7/32"} <= set(review.exclusions)
    assert "172.20.3.0/24" in review.body
    inherited.target[0]["vrf_config"] = {"enabled": False}
    assert inherited.staging.apply(review, "CONFIRM") == "blocked"
    inherited.session.mist_post.assert_not_called()


@pytest.mark.parametrize("family", ["switch", "gateway", "instance"])
@pytest.mark.parametrize("ipv6", [False, True])
def test_static_template_routes(tmp_path: Path, family: str, ipv6: bool) -> None:
    """Check the actual proposed and submitted route keys, including the default selector."""
    cloud = Cloud(tmp_path)
    template = cloud.gateway if family == "gateway" else cloud.detail
    allocation = replace(POOL, sources="auto")
    field, default = "extra_routes", "0.0.0.0/0"
    source, target = ("10.0.0.128/25", "10.0.0.9"), ("172.20.1.128/25", "172.20.1.9")
    if ipv6:
        allocation = Allocation("auto", "fd00::/62", "fd00::/64")
        field, default = "extra_routes6", "::/0"
        source, target = ("2001:db8:1::80/121", "2001:db8:1::9"), ("fd00:0:0:1::80/121", "fd00:0:0:1::9")
        network = {"vlan_id": 40, "subnet6": "2001:db8:1::/64"}
        template.pop("router_id", None)
        template["networks"] = [{"name": "users", **network}] if family == "gateway" else {"users": network}
    template[field] = {default: {"via": source[1]}, source[0]: {"via": source[1]}}
    expected = {default: {"via": target[1]}, target[0]: {"via": target[1]}}
    users = {"vlan_id": 40, "subnet6": "fd00:0:0:1::/64"} if ipv6 else {"vlan_id": 40, "subnet": "172.20.1.0/24"}
    cloud.expected_switch = {"name": "lab-floor", "networks": {"users": users}, field: expected}
    if family == "instance":
        template["vrf_instances"] = {"users": {"networks": ["users"], field: template.pop(field)}}
        cloud.expected_switch.pop(field)
        cloud.expected_switch["vrf_instances"] = {"users": {"networks": ["users"], field: expected}}
    request = replace(REQUEST, family="gateway" if family == "gateway" else "switch", allocation=allocation)
    commands = SwitchCommands(cloud.staging)
    display = SwitchDisplay.parse(request, exchange(commands, "review", **asdict(request)))
    body = json.loads(display.review.body)
    assert (body["vrf_instances"]["users"] if family == "instance" else body)[field] == expected
    assert commands.run(display.decision(display.reference, "CONFIRM")) == {"ok": True, "status": "created"}
    cloud.session.mist_post.assert_called_once_with(uri=GATEWAYS if family == "gateway" else DESTINATION, body=body)


@pytest.mark.parametrize("family", ["ipv4", "ipv6", "dual"])
def test_gateway_template_interfaces(tmp_path: Path, family: str) -> None:
    """Verify the reviewed and submitted interface, not only the subnet that contains it."""
    cloud = Cloud(tmp_path)
    allocation = replace(POOL, sources="auto")
    source = {"type": "static", "ip": "10.0.0.7", "netmask": "255.255.255.0", "secondary_ips": ["10.0.0.8/24"]}
    expected = {**source, "ip": "172.20.1.7", "secondary_ips": ["172.20.1.8/24"]}
    if family == "ipv6":
        cloud.gateway.pop("router_id")
        cloud.gateway["networks"] = [{"name": "users", "subnet6": "2001:db8:1::/64"}]
        allocation = Allocation("auto", "fd00::/62", "fd00::/64")
        source, expected = {}, {}
    if family == "dual":
        cloud.gateway["networks"][0]["subnet6"] = "2001:db8:1::/64"
        allocation = Allocation("auto", "172.20.0.0/22,fd00::/62", "172.20.0.0/24,fd00::/64")
    if family != "ipv4":
        source.update(type6="static", ip6="2001:db8:1::7", netmask6="/64")
        expected.update(type6="static", ip6="fd00:0:0:1::7", netmask6="/64")
    cloud.gateway["ip_configs"] = {"users": source}
    request = replace(REQUEST, family="gateway", allocation=allocation)
    commands = SwitchCommands(cloud.staging)
    display = SwitchDisplay.parse(request, exchange(commands, "review", **asdict(request)))
    body = json.loads(display.review.body)
    assert body["ip_configs"] == {"users": expected}
    assert commands.run(display.decision(display.reference, "CONFIRM")) == {"ok": True, "status": "created"}
    cloud.session.mist_post.assert_called_once_with(uri=GATEWAYS, body=body)
    assert cloud.gateway["ip_configs"] == {"users": source}


@pytest.mark.parametrize("change", ["none", "source", "destination"])
def test_gateway_secondary_subnets(tmp_path: Path, change: str) -> None:
    """Allocate one additional subnet, preserve host order, and verify both sides of the POST."""
    cloud = Cloud(tmp_path)
    hosts = ["10.2.0.18/26", "10.0.0.8/24", "10.2.0.17/26"]
    settings = {"type": "static", "ip": "10.0.0.7", "netmask": "24", "secondary_ips": hosts}
    cloud.gateway["ip_configs"] = {"users": settings}
    request = replace(REQUEST, family="gateway", allocation=replace(POOL, sources="auto"))
    commands = SwitchCommands(cloud.staging)
    display = SwitchDisplay.parse(request, exchange(commands, "review", **asdict(request)))
    body = json.loads(display.review.body)
    assert body["ip_configs"]["users"]["secondary_ips"] == ["172.20.2.18/26", "172.20.1.8/24", "172.20.2.17/26"]
    assert display.review.prefixes == (("10.0.0.0/24", "172.20.1.0/24"), ("10.2.0.0/26", "172.20.2.0/26"))
    if change == "source":
        hosts.reverse()
    if change == "destination":
        cloud.session.mist_post.side_effect = changed_secondary(cloud)
    result = commands.run(display.decision(display.reference, "CONFIRM"))
    expected = {"none": "created", "source": "blocked", "destination": "unknown"}[change]
    assert result == {"ok": True, "status": expected}
    assert Cloud(tmp_path).staging.result(request) == expected
    if change == "source":
        cloud.session.mist_post.assert_not_called()
    else:
        cloud.session.mist_post.assert_called_once_with(uri=GATEWAYS, body=body)


def changed_secondary(cloud: Cloud) -> Callable[[str, dict[str, object]], SimpleNamespace]:
    """Change only the secondary order in the independent response."""

    def create(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Keep the submitted document separate from the returned gateway."""
        reply = cloud.create(uri, body)
        settings = json.loads(json.dumps(body["ip_configs"]))
        settings["users"]["secondary_ips"].reverse()
        cloud.gateways[-1]["ip_configs"] = settings
        return reply

    return create


@pytest.mark.parametrize("sources", ["10.0.0.0/24", "10.0.0.0/24,10.2.0.0/27"])
def test_gateway_secondary_requires_full_map(tmp_path: Path, sources: str) -> None:
    """A mapping that covers the host but not its complete subnet cannot authorize creation."""
    cloud = Cloud(tmp_path)
    interface = {"type": "static", "ip": "10.0.0.7", "netmask": "24", "secondary_ips": ["10.2.0.17/26"]}
    cloud.gateway["ip_configs"] = {"users": interface}
    request = replace(REQUEST, family="gateway", allocation=replace(POOL, sources=sources))
    with pytest.raises(ValueError, match="Check the MSP"):
        cloud.staging.prepare(request)
    cloud.session.mist_post.assert_not_called()


def test_reverse_review_rejects_missing_secondary_claim(tmp_path: Path) -> None:
    """An automatic review must explain every allocation through its translated template."""
    cloud = Cloud(tmp_path)
    settings = {"type": "static", "ip": "10.0.0.7", "netmask": "24", "secondary_ips": ["10.2.0.17/26"]}
    cloud.gateway["ip_configs"] = {"users": settings}
    request = replace(REQUEST, family="gateway", allocation=replace(POOL, sources="auto"))
    reply = exchange(SwitchCommands(cloud.staging), "review", **asdict(request))
    document = json.loads(reply["review"]["body"])
    document["ip_configs"]["users"]["secondary_ips"] = []
    reply["review"]["body"] = json.dumps(document, sort_keys=True)
    with pytest.raises(PreviewError, match="Cannot verify the gateway review"):
        SwitchDisplay.parse(request, reply)
    cloud.session.mist_post.assert_not_called()


def test_lab_secondary_excludes_subnet(tmp_path: Path) -> None:
    """An inherited secondary address reserves the complete range until submission."""
    cloud = Cloud(tmp_path)
    cloud.lab_gateways.append({"id": FLOOR, "org_id": LAB})
    hosts = ["172.20.1.29/26"]
    interface = {"type": "static", "ip": "192.0.2.1", "netmask": "24", "secondary_ips": hosts}
    networks = [{"name": "transit", "subnet": "192.0.2.0/24"}]
    detail = {"id": FLOOR, "org_id": LAB, "name": "edge", "networks": networks, "ip_configs": {"transit": interface}}
    cloud.gateways.append(detail)
    review = cloud.staging.prepare(REQUEST)
    assert "172.20.1.0/26" in review.exclusions
    assert review.prefixes == ((POOL.sources, "172.20.2.0/24"),)
    hosts.append("172.20.2.29/26")
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("after", [False, True])
def test_gateway_interface_evidence(tmp_path: Path, after: bool) -> None:
    """A changed address inside the same subnet blocks submission or leaves an uncertain result."""
    cloud = Cloud(tmp_path)
    settings = {"type": "static", "ip": "10.0.0.7", "netmask": "24", "secondary_ips": []}
    cloud.gateway["ip_configs"] = {"users": settings}
    request = replace(REQUEST, family="gateway")
    review = cloud.staging.prepare(request)
    assert json.loads(review.body)["ip_configs"]["users"]["secondary_ips"] == []

    def create(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Let the detail GET return a different interface from the approved one."""
        reply = cloud.create(uri, body)
        cloud.gateways[-1]["ip_configs"] = {"users": {**settings, "ip": "172.20.1.8"}}
        return reply

    cloud.session.mist_post.side_effect = create
    if not after:
        settings["ip"] = "10.0.0.8"
    expected = "unknown" if after else "blocked"
    assert cloud.staging.apply(review, "CONFIRM") == expected
    assert cloud.session.mist_post.call_count == int(after)
    assert Cloud(tmp_path).staging.result(request) == expected


@pytest.mark.parametrize("location", ["device", "gateway", "switch"])
def test_lab_static_route_exclusions(tmp_path: Path, location: str) -> None:
    """Protect both the next hop and destination and block a route change after review."""
    cloud = Cloud(tmp_path)
    routes = {"0.0.0.0/0": {"via": "172.20.1.2"}, "172.20.2.0/24": {"via": "172.20.1.2"}}
    if location == "device":
        cloud.devices[EAST][0]["extra_routes"] = routes
    else:
        assigned = {"id": FLOOR, "org_id": LAB}
        derived, templates = (
            (cloud.lab_gateways, cloud.gateways) if location == "gateway" else (cloud.lab_derived, cloud.target)
        )
        derived.append(assigned)
        templates.append({**assigned, "name": "transit", "extra_routes": routes})
    review = cloud.staging.prepare(REQUEST)
    assert review.exclusions == ("172.20.1.2/32", "172.20.2.0/24")
    assert review.prefixes == ((POOL.sources, "172.20.3.0/24"),)
    routes["0.0.0.0/0"]["via"] = "172.20.3.2"
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("prefix,hop", [("192.0.2.0/24", "10.0.0.2"), ("0.0.0.0/0", "192.0.2.1")])
def test_static_routes_cannot_supply_missing_mappings(tmp_path: Path, prefix: str, hop: str) -> None:
    """Do not infer a new subnet from a next hop or a routed destination."""
    cloud = Cloud(tmp_path)
    cloud.gateway["extra_routes"] = {prefix: {"via": hop}}
    request = replace(REQUEST, family="gateway", allocation=replace(POOL, sources="auto"))
    with pytest.raises(ValueError, match="Check the MSP"):
        cloud.staging.prepare(request)
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("change", ["none", "source", "destination"])
def test_switch_policy_creation(tmp_path: Path, change: str) -> None:
    """Keep BGP term order and verify both source and destination policy attributes."""
    cloud = Cloud(tmp_path)
    cloud.expected_switch = deepcopy(TRANSLATED)
    actions = {"accept": True, "community": ["64512:80"], "prepend_as_path": ["64512 64512"]}
    last = {"name": "reject", "actions": {"accept": False}}
    for record, subnet in ((cloud.detail, "10.0.0.64/26"), (cloud.expected_switch, "172.20.1.64/26")):
        match = {"prefix": [subnet], "protocol": ["evpn"], "as_path": [64513, 64513]}
        first = {"name": "fabric", "matching": match, "actions": deepcopy(actions)}
        record["routing_policies"] = {"edge": {"terms": [first, deepcopy(last)]}}
    review = cloud.staging.prepare(REQUEST)
    assert json.loads(review.body) == cloud.expected_switch
    if change == "source":
        cloud.detail["routing_policies"]["edge"]["terms"].reverse()
    if change == "destination":
        cloud.session.mist_get.side_effect = changed_policy(cloud)
    status = cloud.staging.apply(review, "CONFIRM")
    assert status == {"none": "created", "source": "blocked", "destination": "unknown"}[change]
    if change == "source":
        cloud.session.mist_post.assert_not_called()
    else:
        cloud.session.mist_post.assert_called_once_with(uri=DESTINATION, body=cloud.expected_switch)


def changed_policy(cloud: Cloud) -> Callable[..., SimpleNamespace]:
    """Change only the independent response, not the submitted policy."""

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Return a different community on the new template."""
        reply = cloud.read(uri, query)
        if uri == f"{DESTINATION}/{NEW}":
            reply.data = deepcopy(reply.data)
            reply.data["routing_policies"]["edge"]["terms"][0]["actions"]["community"] = ["64512:81"]
        return reply

    return read


def test_gateway_review_preserves_routing_and_separates_history(tmp_path: Path) -> None:
    """Translate the peer, router ID, gateway, and policy with one allocation."""
    cloud = Cloud(tmp_path)
    peer = {"neighbor_as": 64513, "import_policy": "edge"}
    group = {"via": "lan", "type": "external", "local_as": 64512, "bfd_multiplier": 4, "networks": ["users"]}
    cloud.gateway["bgp_config"] = {"transit": {**group, "neighbors": {"10.0.0.3": peer}}}
    term = {"matching": {"prefix": ["10.0.0.128/25"]}, "actions": {"accept": True}}
    cloud.gateway["routing_policies"] = {"edge": {"terms": [term]}}
    request = replace(REQUEST, family="gateway", allocation=replace(POOL, sources="auto"))
    commands = SwitchCommands(cloud.staging)
    reply = exchange(commands, "review", **asdict(request))
    display = SwitchDisplay.parse(request, reply)
    body = json.loads(display.review.body)
    assert body["bgp_config"] == {"transit": {**group, "neighbors": {"172.20.1.3": peer}}}
    assert body["router_id"] == "172.20.1.2" and body["networks"][0]["gateway"] == "172.20.1.1"
    assert body["routing_policies"]["edge"]["terms"][0]["matching"]["prefix"] == ["172.20.1.128/25"]
    cloud.session.mist_post.assert_not_called()
    assert commands.run(display.decision(display.reference, "CONFIRM")) == {"ok": True, "status": "created"}
    cloud.session.mist_post.assert_called_once_with(uri=GATEWAYS, body=body)
    assert Cloud(tmp_path).staging.result(request) == "created"
    assert Cloud(tmp_path).staging.result(REQUEST) is None


@pytest.mark.parametrize("family", ["switch", "gateway"])
@pytest.mark.parametrize("change", ["none", "settings", "assignment", "foreign", "unsupported"])
def test_lab_gateway_protection(family: str, change: str, tmp_path: Path) -> None:
    """A single lab router ID can exclude a whole block even outside the inherited network."""
    cloud = Cloud(tmp_path)
    cloud.lab_gateways.append({"id": FLOOR, "org_id": LAB})
    networks = [{"name": "transit", "subnet": "172.20.2.128/25"}]
    detail = {"id": FLOOR, "org_id": LAB, "name": "edge", "router_id": "172.20.1.9", "networks": networks}
    detail["ip_configs"] = {"transit": {"type": "static", "ip": "172.20.2.129", "netmask": "/25"}}
    cloud.gateways.append(detail)
    request = replace(REQUEST, family=family)
    review = cloud.staging.prepare(request)
    assert review.exclusions == ("172.20.1.9/32", "172.20.2.128/25")
    assert review.prefixes == ((POOL.sources, "172.20.3.0/24"),)
    if change == "none":
        cloud.staging.discard()
        return
    if change == "assignment":
        cloud.lab_site["gatewaytemplate_id"] = FLOOR
    else:
        key = {"settings": "router_id", "foreign": "org_id", "unsupported": "ip_configs"}[change]
        detail[key] = "192.0.2.9"
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["foreign", "spoke", "unmapped", "service", "conflict", "revoked", "missing"])
def test_gateway_preflight_refuses_unsafe_changes(case: str, tmp_path: Path) -> None:
    """A gateway decision cannot create an unreviewed dependency or overwrite a new name."""
    cloud = Cloud(tmp_path)
    request = replace(REQUEST, family="gateway")
    review = cloud.staging.prepare(request)
    if case == "conflict":
        cloud.gateways.append({"name": "LAB-floor", "id": FLOOR, "org_id": LAB})
    elif case == "revoked":
        cloud.grant["role"] = "read"
    elif case == "missing":
        del cloud.gateway["type"]
    else:
        cloud.gateway.update(
            {
                "foreign": {"org_id": LAB},
                "spoke": {"type": "spoke"},
                "unmapped": {"router_id": "192.0.2.1"},
                "service": {
                    "service_policies": [
                        {"name": "office", "services": ["missing"], "tenants": ["users"], "action": "allow"}
                    ]
                },
            }[case]
        )
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    message = "destination gateway template name is in use" if case == "conflict" else "Check the MSP"
    with pytest.raises(ValueError, match=message):
        cloud.staging.prepare(request)
    cloud.session.mist_post.assert_not_called()


def test_gateway_family_cannot_change_after_review(tmp_path: Path) -> None:
    """Reject a different family in a saved review or a decision, without submitting either template."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    request = replace(REQUEST, family="gateway")
    reply = exchange(commands, "review", **asdict(request))
    with pytest.raises(ValueError, match="Cannot verify the switch review"):
        SwitchDisplay.parse(REQUEST, reply)
    reply["review"]["body"] = json.dumps(TRANSLATED, sort_keys=True)
    with pytest.raises(ValueError, match="Cannot verify the gateway review"):
        SwitchDisplay.parse(request, reply)
    args = {"reference": reply["reference"], "answer": "CONFIRM"}
    assert exchange(commands, "apply", **args, family="switch")["reason"] == "invalid_switch_request"
    assert exchange(commands, "apply", **args)["reason"] == "invalid_switch_review"
    cloud.session.mist_post.assert_not_called()


def test_one_unattached_template(caplog: pytest.LogCaptureFixture, tmp_path: Path) -> None:
    """Check both selected scopes, the exact body, and independent read-back."""
    caplog.set_level(logging.DEBUG)
    cloud = Cloud(tmp_path)
    review = cloud.staging.prepare(REQUEST)
    assert review.source == ("Production", "West") and review.destination == ("Test", "East")
    assert review.source_template.identity == (FLOOR, "floor")
    assert review.request == REQUEST and json.loads(review.body) == TRANSLATED
    assert review.prefixes == (("10.0.0.0/24", "172.20.1.0/24"),)
    assert "another client" in review.warning.lower()
    cloud.session.mist_post.assert_not_called()
    assert cloud.staging.apply(review, "CONFIRM") == "created"
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    assert Cloud(tmp_path).staging.result(REQUEST) == "created"
    cloud.session.mist_post.assert_called_once_with(uri=DESTINATION, body=TRANSLATED)
    assert cloud.paths.count(DESTINATION) == 3 and f"{DESTINATION}/{NEW}" in cloud.paths
    assert cloud.session._MAX_429_RETRIES == 3 and cloud.session._session.max_redirects == 30
    assert {method[0] for method in cloud.session.method_calls} == {"mist_get", "mist_post"}
    assert all(value not in caplog.text for value in (MSP, USER, WEST, LAB, FLOOR, "172.20.", "lab-floor"))


@pytest.mark.parametrize("changed", [False, True])
def test_automatic_source_requires_fresh_evidence(tmp_path: Path, changed: bool) -> None:
    """A changed source must not reuse the previous address decision."""
    cloud = Cloud(tmp_path)
    request = replace(REQUEST, allocation=replace(POOL, sources="auto"))
    review = cloud.staging.prepare(request)
    assert review.request == request and review.prefixes == (("10.0.0.0/24", "172.20.1.0/24"),)
    assert json.loads(review.body) == TRANSLATED
    cloud.session.mist_post.assert_not_called()
    if changed:
        cloud.detail["networks"] = {"users": {"vlan_id": 40, "subnet": "10.1.0.0/24"}}
        assert cloud.staging.apply(review, "CONFIRM") == "blocked"
        cloud.session.mist_post.assert_not_called()
    else:
        assert cloud.staging.apply(review, "CONFIRM") == "created"
        cloud.session.mist_post.assert_called_once_with(uri=DESTINATION, body=TRANSLATED)


def test_automatic_ipv6_review_preserves_gateway_and_request(tmp_path: Path) -> None:
    """Do not accept a manual request or a missing pair in place of automatic discovery."""
    cloud = Cloud(tmp_path)
    subnet = "2001:db8:1::/64"
    cloud.detail["networks"] = {"users": {"vlan_id": 40, "subnet6": subnet, "gateway6": "2001:db8:1::9"}}
    request = replace(REQUEST, allocation=replace(POOL, sources="auto", pool="fd00::/62", protected="fd00::/64"))
    reply = exchange(SwitchCommands(cloud.staging), "review", **asdict(request))
    display = SwitchDisplay.parse(request, reply)
    assert display.review.prefixes == ((subnet, "fd00:0:0:1::/64"),)
    assert json.loads(display.review.body)["networks"]["users"]["gateway6"] == "fd00:0:0:1::9"
    manual = replace(request, allocation=replace(request.allocation, sources=subnet))
    with pytest.raises(ValueError, match="Cannot verify the switch review"):
        SwitchDisplay.parse(manual, reply)
    reply["review"]["prefixes"] = []
    with pytest.raises(ValueError, match="Cannot verify the switch review"):
        SwitchDisplay.parse(request, reply)
    cloud.session.mist_post.assert_not_called()


def test_automatic_source_orders_blocks_and_rejects_extra_pair(tmp_path: Path) -> None:
    """Resolve larger blocks first and reject an allocation that the template cannot explain."""
    cloud = Cloud(tmp_path)
    cloud.detail["networks"] = {
        "small": {"vlan_id": 10, "subnet": "10.0.0.0/25", "gateway": "10.0.0.9"},
        "large": {"vlan_id": 40, "subnet": "10.1.0.0/24"},
    }
    request = replace(REQUEST, allocation=replace(POOL, sources="auto"))
    reply = exchange(SwitchCommands(cloud.staging), "review", **asdict(request))
    display = SwitchDisplay.parse(request, reply)
    assert display.review.prefixes == (("10.1.0.0/24", "172.20.1.0/24"), ("10.0.0.0/25", "172.20.2.0/25"))
    assert json.loads(display.review.body)["networks"]["small"]["gateway"] == "172.20.2.9"
    reply["review"]["prefixes"].append(["10.0.1.0/25", "172.20.2.128/25"])
    with pytest.raises(ValueError, match="Cannot verify the switch review"):
        SwitchDisplay.parse(request, reply)
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("damage", ["empty", "duplicate", "overlap", "mixed", "too-many", "invalid-pool"])
def test_automatic_source_withholds_ambiguous_templates(damage: str, tmp_path: Path) -> None:
    """Never infer missing ranges or silently omit a second family."""
    cloud = Cloud(tmp_path)
    other = {"duplicate": "10.0.0.0/24", "overlap": "10.0.0.128/25"}
    networks = cloud.detail["networks"]
    if damage in other:
        networks["voice"] = {"vlan_id": 20, "subnet": other[damage]}
    if damage == "mixed":
        networks["users"]["subnet6"] = "2001:db8::/64"
    if damage == "empty":
        del networks["users"]["subnet"]
    if damage == "too-many":
        for index in range(1, 33):
            networks[f"lab-{index}"] = {"vlan_id": index, "subnet": f"10.1.{index}.0/24"}
    pool = "invalid" if damage == "invalid-pool" else "172.20.0.0/16"
    request = replace(REQUEST, allocation=replace(POOL, sources="auto", pool=pool))
    with pytest.raises(ValueError, match="Check the MSP"):
        cloud.staging.prepare(request)
    if damage == "invalid-pool":
        cloud.session.mist_get.assert_not_called()
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("change", [{"networks": {}}, {"name": "different"}, {"other": True}])
def test_source_projection_conflict_prevents_review_and_submission(tmp_path: Path, change: dict[str, object]) -> None:
    """Refuse a contradictory setting even if the template ID stays the same."""
    cloud = Cloud(tmp_path)
    cloud.derived[0].update({"site_id": WEST, "name": "floor"})
    review = cloud.staging.prepare(REQUEST)
    cloud.derived[0].update(change)
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    with pytest.raises(ValueError, match="Check the MSP"):
        cloud.staging.prepare(REQUEST)
    cloud.session.mist_post.assert_not_called()


def test_source_projection_compares_json_types_and_presence(tmp_path: Path) -> None:
    """A changed projection needs another review even when JSON numbers compare equal in Python."""
    cloud = Cloud(tmp_path)
    review = cloud.staging.prepare(REQUEST)
    cloud.derived[0]["networks"] = cloud.detail["networks"]
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    cloud.staging.prepare(REQUEST)
    cloud.derived[0]["networks"] = {"users": {"vlan_id": 40.0, "subnet": "10.0.0.0/24"}}
    with pytest.raises(ValueError, match="Check the MSP"):
        cloud.staging.prepare(REQUEST)
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["same-org", "same-site", "path", "name", "empty", "none"])
def test_invalid_request_never_reaches_the_cloud(case: str) -> None:
    """Reject reused identifiers, invalid paths, and missing lab inputs at construction."""
    changes = {
        "same-org": {"destination": SiteScope(PROD, EAST)},
        "same-site": {"destination": SiteScope(LAB, WEST)},
        "path": {"msp": "../private"},
        "name": {"name": "floor"},
        "empty": {"name": ""},
        "none": {"allocation": None},
    }
    with pytest.raises(ValueError):
        replace(REQUEST, **changes[case])


@pytest.mark.parametrize(
    "case,reason",
    [
        ("commands", "source_commands"),
        ("unknown", "source_gateway_fields"),
        ("switch", "destination_switch_name"),
        ("gateway", "destination_gateway_name"),
        ("revoked", "switch_unavailable"),
    ],
)
def test_refused_replacement(tmp_path: Path, case: str, reason: str, caplog: pytest.LogCaptureFixture) -> None:
    """A diagnostic must disclose no source value and must invalidate the previous approval."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    reference = exchange(commands, "review", **asdict(REQUEST))["reference"]
    if case in ("commands", "revoked"):
        cloud.detail["additional_config_cmds"] = ["private-marker"]
    if case == "revoked":
        cloud.grant["role"] = "read"
    if case == "unknown":
        cloud.gateway["private-marker"] = True
    if case in ("switch", "gateway"):
        target = cloud.target if case == "switch" else cloud.gateways
        target.append({"name": "LAB-Floor", "id": FLOOR, "org_id": LAB})
    assert exchange(commands, "pair_review", **asdict(REQUEST)) == {"ok": False, "reason": reason}
    assert "private-marker" not in caplog.text
    assert exchange(commands, "apply", reference=reference, answer="CONFIRM")["reason"] == "invalid_switch_review"
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize(
    "case,reason",
    [
        ("ambiguous", "switch_unavailable"),
        ("invalid-peer", "source_gateway_fields"),
        ("revoked-peer", "switch_unavailable"),
        ("nested", "source_switch_fields"),
        ("isolation", "source_switch_isolation"),
    ],
)
def test_automatic_pair_refusal(tmp_path: Path, case: str, reason: str) -> None:
    """Do not turn ambiguous names into a conflict or inspect a peer before the administrator check."""
    cloud = Cloud(tmp_path)
    if case == "ambiguous":
        cloud.target.extend(
            [{"name": "other", "id": OTHER, "org_id": LAB}, {"name": "OTHER", "id": NEW, "org_id": LAB}]
        )
    elif case == "nested":
        cloud.detail["networks"]["users"]["private-marker"] = True
    elif case == "isolation":
        cloud.detail["networks"]["users"]["isolation"] = True
    else:
        cloud.gateway["ip_configs"] = {"users": {"type": "dhcp"}}
        if case == "revoked-peer":
            cloud.grant["role"] = "read"
    request = replace(REQUEST, allocation=replace(POOL, sources="auto"))
    reply = exchange(SwitchCommands(cloud.staging), "pair_review", **asdict(request))
    assert reply == {"ok": False, "reason": reason}
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["existing", "secret", "no-role", "ambiguous", "foreign", "incomplete"])
def test_invalid_initial_review(case: str, tmp_path: Path) -> None:
    """Withhold the review if a name, role, assignment, page, or setting is unsafe."""
    cloud = Cloud(tmp_path)
    if case == "existing":
        cloud.target.append({"name": "Lab-Floor", "id": OTHER, "org_id": LAB})
    elif case == "secret":
        cloud.detail["additional_config_cmds"] = ["private-marker"]
    elif case == "no-role":
        cloud.grant["role"] = "read"
    elif case == "ambiguous":
        cloud.derived.clear()
    elif case == "foreign":
        cloud.detail["org_id"] = LAB
    else:
        cloud.target.append({"id": NEW, "org_id": LAB})
    messages = {"existing": "destination switch template name is in use", "secret": "source additional_config_cmds"}
    with pytest.raises(ValueError, match=messages.get(case, "Check the MSP grant")) as failure:
        cloud.staging.prepare(REQUEST)
    assert failure.value.__context__ is None
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("assignment", [OTHER, None])
def test_changed_site_assignment_blocks_submission(assignment: str | None, tmp_path: Path) -> None:
    """Do not treat an omitted field and an explicit null as identical evidence."""
    cloud = Cloud(tmp_path)
    review = cloud.staging.prepare(REQUEST)
    cloud.lab_site["networktemplate_id"] = assignment
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    cloud.session.mist_post.assert_not_called()


def test_attachment_after_post_requires_reconciliation(tmp_path: Path) -> None:
    """A matching template must not hide an unexpected change to its destination site."""
    cloud = Cloud(tmp_path)

    def attach(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Simulate an external assignment between submission and verification."""
        cloud.lab_site["networktemplate_id"] = NEW
        return cloud.create(uri, body)

    cloud.session.mist_post.side_effect = attach
    review = cloud.staging.prepare(REQUEST)
    assert cloud.staging.apply(review, "CONFIRM") == "unknown"
    cloud.session.mist_post.assert_called_once_with(uri=DESTINATION, body=TRANSLATED)


@pytest.mark.parametrize("case", ["missing-page", "no-template", "empty-template", "invalid-response"])
def test_review_requires_complete_evidence(case: str, tmp_path: Path) -> None:
    """Missing inventory, missing assignments, and empty source settings cannot support a create."""
    cloud = Cloud(tmp_path)

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Change only the requested evidence to distinguish refusals from transport failures."""
        reply = cloud.read(uri, query)
        if case == "missing-page" and uri == DESTINATION:
            reply.headers = {}
        if case == "no-template" and uri == f"/api/v1/sites/{WEST}":
            del reply.data["networktemplate_id"]
        if case == "invalid-response" and uri == f"/api/v1/sites/{EAST}":
            reply.data = []
        return reply

    cloud.session.mist_get.side_effect = read
    if case == "empty-template":
        cloud.detail["networks"] = {}
    message = "source switch template" if case == "empty-template" else "Check the MSP grant"
    with pytest.raises(ValueError, match=message):
        cloud.staging.prepare(REQUEST)
    cloud.session.mist_post.assert_not_called()


def test_review_expires_during_final_check(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A slow inventory refresh must not extend the original approval lifetime."""
    clock = Mock(side_effect=[1.0, 2.0, 300.0, 301.0])
    monkeypatch.setattr("src.mist.access.auth.operator.worker.campus.staging.monotonic", clock)
    cloud = Cloud(tmp_path)
    review = cloud.staging.prepare(REQUEST)
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    assert cloud.paths.count(DESTINATION) == 2
    cloud.session.mist_post.assert_not_called()


def test_review_cannot_cross_workers(tmp_path: Path) -> None:
    """Even identical display data cannot identify a pending approval from another session."""
    first, second = Cloud(tmp_path), Cloud(tmp_path)
    review = first.staging.prepare(REQUEST)
    other = second.staging.prepare(REQUEST)
    assert other == review
    assert second.staging.apply(review, "CONFIRM") == "blocked"
    assert second.staging.apply(other, "CONFIRM") == "blocked"
    second.session.mist_post.assert_not_called()


@pytest.mark.parametrize("answer", ["", None, "confirm", " CONFIRM", "CONFIRM ", "CONFIRM\n"])
def test_wrong_answer_consumes_review(answer: object, tmp_path: Path) -> None:
    """Refuse padded answers and prevent a second attempt."""
    cloud = Cloud(tmp_path)
    review = cloud.staging.prepare(REQUEST)
    assert cloud.staging.apply(review, answer) == "blocked"
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("change", ["role", "source", "collision", "derived", "inventory", "retry"])
def test_preflight_changes_prevent_submission(change: str, tmp_path: Path) -> None:
    """A previous valid review must not outlive any of its evidence."""
    cloud = Cloud(tmp_path)
    review = cloud.staging.prepare(REQUEST)
    if change == "role":
        cloud.grant["role"] = "read"
    elif change == "source":
        cloud.detail["networks"]["users"]["vlan_id"] = 42
    elif change == "derived":
        cloud.derived.append({"id": OTHER, "org_id": PROD})
    elif change == "retry":
        cloud.session._session.mount("https://", requests.adapters.HTTPAdapter(max_retries=2))
    else:
        name = "LAB-Floor" if change == "collision" else "neighbor"
        cloud.target.append({"name": name, "id": OTHER, "org_id": LAB})
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("template", TEMPLATES)
@pytest.mark.parametrize("case", ["duplicate", "wrong-org", "changed", "reused"])
def test_read_back_requires_a_unique_new_object(case: str, tmp_path: Path, template: tuple[str, str, dict]) -> None:
    """Detect a race after the final check without a retry, deletion, or repair."""
    cloud = Cloud(tmp_path)
    family, endpoint, expected = template
    target = cloud.target if family == "switch" else cloud.gateways
    request = replace(REQUEST, family=family)
    if case == "reused":
        target.append({"id": NEW, "name": "existing", "org_id": LAB})
    review = cloud.staging.prepare(request)

    def race(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Change the observed result independently from the create reply."""
        reply = cloud.create(uri, body)
        if case == "duplicate":
            target.append({**reply.data, "id": OTHER})
        elif case == "wrong-org":
            reply.data = {**reply.data, "org_id": PROD}
        elif case == "changed":
            target[0] = {**reply.data, "networks": {}}
        return reply

    cloud.session.mist_post.side_effect = race
    assert cloud.staging.apply(review, "CONFIRM") == "unknown"
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    with pytest.raises(ValueError, match="uncertain"):
        cloud.staging.prepare(request)
    cloud.session.mist_post.assert_called_once_with(uri=endpoint, body=expected)


@pytest.mark.parametrize("template", TEMPLATES)
@pytest.mark.parametrize("status", [400, 403, 429, 500, None])
def test_submission_failure_never_retries(status: int | None, tmp_path: Path, template: tuple[str, str, dict]) -> None:
    """Report unknown results separately from a definite rejection."""
    cloud = Cloud(tmp_path)
    family, endpoint, expected = template
    review = cloud.staging.prepare(replace(REQUEST, family=family))
    response = SimpleNamespace(status_code=status, proxy_error=False, data={}, next=None)
    cloud.session.mist_post.side_effect = [response if status else requests.Timeout("private")]
    assert cloud.staging.apply(review, "CONFIRM") == ("failed" if status in (400, 403) else "unknown")
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    assert cloud.session._MAX_429_RETRIES == 3 and cloud.session._session.max_redirects == 30
    cloud.session.mist_post.assert_called_once_with(uri=endpoint, body=expected)


@pytest.mark.parametrize("template", TEMPLATES)
@pytest.mark.parametrize(
    "status, truncated",
    [(307, False), (308, False), (429, False), (500, False), (400, False), (200, False), (200, True)],
)
def test_real_sdk_empty_body_and_malformed_json(
    status: int, truncated: bool, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, template: tuple[str, str, dict]
) -> None:
    """Check the real request loop and redirect handling without a network connection."""
    cloud = Cloud(tmp_path)
    sdk = APIRequest()
    sdk._cloud_uri = "api.example.invalid"
    sdk._session.trust_env = False
    monkeypatch.setattr(sdk, "mist_get", cloud.read)
    response = requests.Response()
    response.status_code = status
    response.headers["Location"] = "https://other.example.invalid/forbidden"
    response._content = b'{"id":' if truncated else b""
    with pytest.raises(requests.exceptions.JSONDecodeError):
        response.json()
    family, endpoint, body = template
    request = replace(REQUEST, family=family)
    response.url = f"https://api.example.invalid{endpoint}"
    send = Mock(return_value=response)
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    staging = SwitchStaging(sdk, cloud.identity, tmp_path)
    review = staging.prepare(request)
    expected = "failed" if status == 400 else "unknown"
    assert staging.apply(review, "CONFIRM") == expected
    assert SwitchHistory(tmp_path, cloud.identity.mist_user_id).result(request) == expected
    assert send.call_count == 1
    sent = send.call_args.args[0]
    assert sent.method == "POST" and sent.url == response.url
    assert json.loads(sent.body) == body
    assert sdk._MAX_429_RETRIES == 3 and sdk._session.max_redirects == 30


@pytest.mark.parametrize("template", TEMPLATES)
def test_sdk_success_needs_matching_read_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, template: tuple[str, str, dict]
) -> None:
    """Verify a successful SDK POST and a second, independent destination observation."""
    cloud = Cloud(tmp_path)
    family, endpoint, body = template
    target = cloud.target if family == "switch" else cloud.gateways
    sdk = APIRequest()
    sdk._cloud_uri = "api.example.invalid"
    sdk._session.trust_env = False
    monkeypatch.setattr(sdk, "mist_get", cloud.read)

    def accept(request: requests.PreparedRequest, **_kwargs: object) -> requests.Response:
        """Store a synthetic new object so the subsequent GET reads what the SDK sent."""
        assert request.method == "POST" and request.url == f"https://api.example.invalid{endpoint}"
        assert cloud.paths[-1] == endpoint
        assert isinstance(request.body, bytes) and json.loads(request.body) == body
        target.append({"id": NEW, "org_id": LAB, **body})
        response = requests.Response()
        response.status_code, response.url, response.request = 200, request.url, request
        response._content = json.dumps(target[0]).encode()
        return response

    send = Mock(side_effect=accept)
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    staging = SwitchStaging(sdk, cloud.identity, tmp_path)
    assert staging.apply(staging.prepare(replace(REQUEST, family=family)), "CONFIRM") == "created"
    assert send.call_count == 1 and cloud.paths.count(f"{endpoint}/{NEW}") == 1
    after_detail = cloud.paths[cloud.paths.index(f"{endpoint}/{NEW}") + 1 :]
    assert LAB_DERIVED in after_detail and f"/api/v1/sites/{EAST}/gatewaytemplates/derived" in after_detail
    assert LAB_NETWORKS in after_detail and f"/api/v1/sites/{EAST}/setting" in after_detail
    assert after_detail[-3:] == [f"/api/v1/orgs/{LAB}/sites", f"/api/v1/sites/{EAST}", "/api/v1/self"]


def test_interrupted_post_survives_restart(tmp_path: Path) -> None:
    """A second local worker must not repeat an unverified request even with stale cloud inventory."""
    first, second = Cloud(tmp_path), Cloud(tmp_path)
    second_review = second.staging.prepare(replace(REQUEST, name="lab-FLOOR"))
    first.session.mist_post.side_effect = KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        first.staging.apply(first.staging.prepare(REQUEST), "CONFIRM")
    assert second.staging.apply(second_review, "CONFIRM") == "blocked"
    second.session.mist_post.assert_not_called()
    restarted = Cloud(tmp_path)
    assert restarted.staging.result(REQUEST) == "unknown"
    with pytest.raises(ValueError, match="uncertain"):
        restarted.staging.prepare(REQUEST)
    independent = replace(REQUEST, name="lab-independent")
    assert restarted.staging.prepare(independent).request == independent
    database = (tmp_path / "operator_exports" / ".campus" / "results.sqlite3").read_bytes()
    assert all(text.encode() not in database for text in (MSP, USER, LAB, "lab-floor", "172.20.", "operator@"))


def test_result_requires_the_original_operator_and_current_access(tmp_path: Path) -> None:
    """The same MSP grant cannot disclose a different operator's result."""
    cloud = Cloud(tmp_path)
    cloud.session.mist_post.side_effect = requests.Timeout("private")
    assert cloud.staging.apply(cloud.staging.prepare(REQUEST), "CONFIRM") == "unknown"
    other = Cloud(tmp_path)
    other.identity = replace(other.identity, mist_user_id=OTHER)
    worker = SwitchStaging(other.session, other.identity, tmp_path)
    assert worker.result(REQUEST) is None
    with pytest.raises(ValueError, match="uncertain"):
        worker.prepare(REQUEST)
    cloud.grant["role"] = "read"
    with pytest.raises(ValueError):
        cloud.staging.result(REQUEST)
    other.session.mist_post.assert_not_called()


def test_definite_rejection_requires_a_new_review(tmp_path: Path) -> None:
    """A verified rejection permits another review but never automatic resubmission."""
    cloud = Cloud(tmp_path)
    cloud.session.mist_post.side_effect = [SimpleNamespace(status_code=400, proxy_error=False)]
    assert cloud.staging.apply(cloud.staging.prepare(REQUEST), "CONFIRM") == "failed"
    restarted = Cloud(tmp_path)
    assert restarted.staging.result(REQUEST) == "failed"
    assert restarted.staging.apply(restarted.staging.prepare(REQUEST), "CONFIRM") == "created"
    assert cloud.staging.result(REQUEST) == "created"
    assert cloud.session.mist_post.call_count == restarted.session.mist_post.call_count == 1


def test_private_store_failure_before_submission(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A worker cannot write when it cannot verify private storage."""
    cloud = Cloud(tmp_path)
    review = cloud.staging.prepare(REQUEST)
    monkeypatch.setattr(BackupAccess, "verify", Mock(side_effect=PermissionError("private")))
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    cloud.session.mist_post.assert_not_called()


def test_final_record_failure_preserves_uncertainty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A matching cloud read cannot substitute for the durable final state."""
    cloud = Cloud(tmp_path)
    review = cloud.staging.prepare(REQUEST)
    monkeypatch.setattr(SwitchHistory, "finish", Mock(side_effect=OSError("private")))
    assert cloud.staging.apply(review, "CONFIRM") == "unknown"
    assert Cloud(tmp_path).staging.result(REQUEST) == "unknown"
    cloud.session.mist_post.assert_called_once_with(uri=DESTINATION, body=TRANSLATED)


def test_concurrent_claims_across_operators(tmp_path: Path) -> None:
    """Hold two operators at the last local decision before one commits the reservation."""
    barrier = Barrier(2, timeout=10)
    review = Cloud(tmp_path).staging.prepare(REQUEST)

    def claim(operator: str) -> str:
        """Use separate connections so the database must resolve the race."""
        history = SwitchHistory(tmp_path, operator)
        history.require_free(REQUEST)
        (attempt,) = history.begin(review)
        barrier.wait()
        try:
            history.reserve(review, attempt)
        except sqlite3.IntegrityError:
            return "blocked"
        return "reserved"

    with ThreadPoolExecutor(max_workers=2) as workers:
        assert sorted(workers.map(claim, [USER, OTHER])) == ["blocked", "reserved"]
    statuses = [SwitchHistory(tmp_path, operator).result(REQUEST) for operator in (USER, OTHER)]
    assert sorted(statuses) == ["blocked", "unknown"]


def test_expiry_during_reservation_prevents_submission(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A slow local commit cannot extend the approval lifetime or release an in-flight change."""
    clock = Mock(side_effect=[1.0, 2.0, 3.0, 4.0, 301.0])
    monkeypatch.setattr("src.mist.access.auth.operator.worker.campus.staging.monotonic", clock)
    cloud = Cloud(tmp_path)
    assert cloud.staging.apply(cloud.staging.prepare(REQUEST), "CONFIRM") == "blocked"
    assert cloud.staging.result(REQUEST) == "blocked"
    cloud.session.mist_post.assert_not_called()


def exchange(commands: SwitchCommands, operation: str, **args: object) -> dict:
    """Exercise the same JSON value boundary in both directions as the process pipe."""
    message = {"op": "campus_switch", "name": operation, "args": args}
    return json.loads(json.dumps(commands.run(json.loads(json.dumps(message)))))


def policy_request(cloud: Cloud) -> PolicyRequest:
    """Bind the comparison to the service order of the two source policy rules."""
    cloud.matched_services()
    reads = CampusReads(cloud.session, cloud.identity)
    scope = {"msp_id": MSP, "org_id": PROD, "site_id": WEST}
    digests = []
    for name in ("devices", "networks", "fabric_plan"):
        reply = reads.run({"op": "campus", "name": name, "args": scope})
        digests.append(SourceEvidence.fingerprint(reply))
    inputs = replace(POOL, evidence=SourceEvidence(*digests, None))
    records = [
        {key: value for key, value in cloud.lab_services[index].items() if key not in ("org_id", "id")}
        for index in (2, 0, 1)
    ]
    digest = ServiceMatches.fingerprint({"services": records})
    return PolicyRequest(MSP, SOURCE, TARGET, REQUEST.name, inputs, digest, (OTHER,), family="gateway")


@pytest.mark.parametrize("paired", [False, True])
@pytest.mark.parametrize("change", ["none", "before", "after"])
def test_linked_policy_creation(tmp_path: Path, paired: bool, change: str) -> None:
    """Keep rule order, private identifiers, exact lab links, and evidence across a restart."""
    cloud = Cloud(tmp_path)
    args = asdict(policy_request(cloud))
    cloud.link_policy()
    if paired:
        args.update(family="switch", members=[FLOOR])
    commands = SwitchCommands(cloud.staging)
    reply = exchange(commands, "policy_pair_review" if paired else "policy_review", **args)
    assert reply["ok"] is True and reply["gateway" if paired else "review"]["linked"] == ["first"]
    assert all(cloud.policies[key][0]["id"] not in json.dumps(reply) for key in (PROD, LAB))
    if change == "before":
        cloud.policies[LAB][0]["id"] = cloud.policies[EAST][0]["id"] = USER
    cloud.session.mist_post.side_effect = linked_creation(cloud, change)
    result = exchange(commands, "apply", answer="CONFIRM", reference=reply["reference"])
    status = {"none": "created", "before": "blocked", "after": "unknown"}[change]
    assert result["gateway" if paired else "status"] == ("skipped" if paired and change == "before" else status)
    assert cloud.session.mist_post.call_count == (0 if change == "before" else 1 + int(paired))
    if change == "after":
        restarted = Cloud(tmp_path)
        restarted.gateways = cloud.gateways
        gateway = replace(REQUEST, family="gateway")
        assert restarted.staging.observe(gateway) == "matching"
        restarted.gateways[0]["service_policies"][0]["servicepolicy_id"] = USER
        assert restarted.staging.observe(gateway) == "different"
        restarted.session.mist_post.assert_not_called()


@pytest.mark.parametrize("origin", [True, False])
def test_linked_policy_between_submissions(tmp_path: Path, origin: bool) -> None:
    """Stop only the pending gateway when either policy ID changes after switch creation."""
    cloud = Cloud(tmp_path)
    args = asdict(policy_request(cloud))
    cloud.link_policy()
    args.update(family="switch", members=[FLOOR])
    commands = SwitchCommands(cloud.staging)
    reply = exchange(commands, "policy_pair_review", **args)

    def create(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Keep the replacement rule and both of its directory entries consistent."""
        result = cloud.create(uri, body)
        organization, site = (PROD, WEST) if origin else (LAB, EAST)
        cloud.policies[organization][0]["id"] = cloud.policies[site][0]["id"] = USER
        if origin:
            cloud.gateway["service_policies"][0]["servicepolicy_id"] = USER
        return result

    cloud.session.mist_post.side_effect = create
    result = exchange(commands, "apply", answer="CONFIRM", reference=reply["reference"])
    assert result == {"ok": True, "switch": "created", "gateway": "blocked"}
    assert cloud.session.mist_post.call_count == 1
    assert cloud.gateways == []


def linked_creation(cloud: Cloud, change: str) -> Callable[[str, dict[str, object]], SimpleNamespace]:
    """Change one policy definition only after the lab accepts the gateway template."""

    def create(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Use the original strict request checks for every submission."""
        result = cloud.create(uri, body)
        if change == "after" and uri == GATEWAYS:
            cloud.policies[LAB][0]["action"] = cloud.policies[EAST][0]["action"] = "allow"
        return result

    return create


@pytest.mark.parametrize("case", ["missing", "foreign", "alias", "same_id", "partial", "different"])
def test_linked_policy_refusal(tmp_path: Path, case: str) -> None:
    """Reject incomplete policy evidence even when all service records match."""
    cloud = Cloud(tmp_path)
    args = asdict(policy_request(cloud))
    cloud.link_policy()
    if case == "missing":
        cloud.policies[PROD].clear()
    elif case == "foreign":
        cloud.policies[EAST][0]["org_id"] = PROD
    elif case == "alias":
        cloud.policies[LAB].append({**cloud.policies[LAB][0], "id": NEW, "name": "FIRST"})
    elif case == "same_id":
        cloud.policies[EAST][0]["id"] = cloud.policies[LAB][0]["id"] = cloud.policies[PROD][0]["id"]
    elif case == "partial":
        del cloud.policies[WEST][0]["local_routing"]
    else:
        cloud.policies[EAST][0]["local_routing"] = cloud.policies[LAB][0]["local_routing"] = 0
    reply = exchange(SwitchCommands(cloud.staging), "policy_review", **args)
    assert reply == {"ok": False, "reason": "switch_unavailable"}
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("paired", [False, True])
@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ("group", "source_policy_services"),
        ("tenant", "source_policy_tenants"),
        ("override", "source_policy_override"),
        ("lab", "switch_unavailable"),
    ],
)
def test_unverified_policy_dependency(tmp_path: Path, paired: bool, case: str, reason: str) -> None:
    """Name each source dependency that the Mist contract cannot define. Keep a lab gap generic."""
    cloud = Cloud(tmp_path)
    args = asdict(policy_request(cloud))
    rule = cloud.gateway["service_policies"][1]
    if case == "group":
        rule["services"] = ["voice", "branch-apps"]  # A service group has no service record to compare.
    elif case == "tenant":
        rule["tenants"] = ["users", "contractors"]  # A user tenant is not a network in the template.
    elif case == "lab":
        cloud.lab_services.pop(1)  # The lab lacks a service, which is a lab gap and not a source limit.
    else:
        cloud.link_policy()
        cloud.gateway["service_policies"][0]["action"] = "allow"  # An override has no defined precedence.
    if paired:
        args.update(family="switch", members=[FLOOR])
    reply = exchange(SwitchCommands(cloud.staging), "policy_pair_review" if paired else "policy_review", **args)
    assert reply == {"ok": False, "reason": reason}
    assert "branch-apps" not in json.dumps(reply) and "contractors" not in json.dumps(reply)
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("path", [f"/orgs/{PROD}/servicepolicies", f"/sites/{EAST}/servicepolicies/derived"])
@pytest.mark.parametrize("failure", [400, 500, "proxy", "partial"])
def test_linked_policy_incomplete_read(tmp_path: Path, path: str, failure: int | str) -> None:
    """A valid record in an incomplete or failed response cannot establish its identity."""
    cloud = Cloud(tmp_path)
    args = asdict(policy_request(cloud))
    cloud.link_policy()

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Keep the valid policy list and change only its transport evidence."""
        reply = cloud.read(uri, query)
        if uri.endswith(path):
            reply.status_code = failure if isinstance(failure, int) else 200
            reply.proxy_error = failure == "proxy"
            if failure == "partial":
                reply.headers["X-Page-Total"] = "2"
        return reply

    cloud.session.mist_get.side_effect = read
    reply = exchange(SwitchCommands(cloud.staging), "policy_review", **args)
    assert reply == {"ok": False, "reason": "switch_unavailable"}
    assert any(uri.endswith(path) for uri in cloud.paths)
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("gateways", [[], [OTHER, OTHER], [FLOOR], [NEW], [OTHER, FLOOR]])
def test_policy_gateway_selection(tmp_path: Path, gateways: list[str]) -> None:
    """The device inventory digest cannot substitute for a selected source gateway."""
    cloud = Cloud(tmp_path)
    args = asdict(policy_request(cloud))
    args["gateways"] = gateways
    reply = exchange(SwitchCommands(cloud.staging), "policy_review", **args)
    malformed = not gateways or len(set(gateways)) != len(gateways)
    assert reply == {"ok": False, "reason": "invalid_switch_request" if malformed else "switch_unavailable"}
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["manual", "switch", "body", "stale", "ordinary", "partial", "different", "no-rules"])
def test_policy_review_contract(tmp_path: Path, case: str) -> None:
    """A matching service name alone cannot authorize a gateway submission."""
    cloud = Cloud(tmp_path)
    args = asdict(policy_request(cloud))
    cloud.paths.clear()
    if case == "manual":
        args["allocation"]["evidence"] = None
    if case == "switch":
        args["family"] = "switch"
    if case == "body":
        args["services"] = []
    if case == "stale":
        args["service_digest"] = "0" * 64
    if case == "partial":
        del cloud.derived_services[WEST][2]["specs"]
    if case == "different":
        cloud.lab_services[2]["specs"] = cloud.derived_services[EAST][2]["specs"] = [{"protocol": "any"}]
    if case == "no-rules":
        del cloud.gateway["service_policies"]
    if case == "ordinary":
        del args["service_digest"]
        del args["gateways"]
    check_policy_refusal(cloud, case, args)


def check_policy_refusal(cloud: Cloud, case: str, args: dict[str, object]) -> None:
    """Reject malformed input before discovery and stale evidence before approval."""
    operation = "review" if case == "ordinary" else "policy_review"
    reply = exchange(SwitchCommands(cloud.staging), operation, **args)
    malformed = case in ("manual", "switch", "body")
    assert reply == {"ok": False, "reason": "invalid_switch_request" if malformed else "switch_unavailable"}
    assert bool(cloud.paths) is not malformed
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["missing", "reordered", "edited", "noncanonical"])
def test_policy_client_rejects_changed_matches(tmp_path: Path, case: str) -> None:
    """Only the original canonical service records may accompany the reviewed rule order."""
    cloud = Cloud(tmp_path)
    request = policy_request(cloud)
    reply = exchange(SwitchCommands(cloud.staging), "policy_review", **asdict(request))
    records = reply["review"]["services"]
    if case == "missing":
        records.clear()
    if case == "reordered":
        records.reverse()
    if case == "edited":
        records[0] = records[0].replace("8080", "8888")
    if case == "noncanonical":
        records[0] += " "
    with pytest.raises(PreviewError, match="Cannot verify"):
        SwitchDisplay.parse(request, reply)
    cloud.session.mist_post.assert_not_called()


def test_policy_unknown_recovery(tmp_path: Path) -> None:
    """Retain an uncertain reservation across restarts even when the template body matches."""
    cloud = Cloud(tmp_path)
    request = policy_request(cloud)
    commands = SwitchCommands(cloud.staging)
    reply = exchange(commands, "policy_review", **asdict(request))

    def create(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Replace a service without changing its name or settings after submission."""
        result = cloud.create(uri, body)
        cloud.services[2]["id"] = cloud.derived_services[WEST][2]["id"] = USER
        return result

    cloud.session.mist_post.side_effect = create
    decision = {"reference": reply["reference"], "answer": "CONFIRM"}
    assert exchange(commands, "apply", **decision) == {"ok": True, "status": "unknown"}
    assert exchange(commands, "apply", **decision) == {"ok": False, "reason": "invalid_switch_review"}
    restarted = Cloud(tmp_path)
    scope = replace(REQUEST, family="gateway")
    assert restarted.staging.result(scope) == "unknown"
    refused = exchange(SwitchCommands(restarted.staging), "policy_review", **asdict(policy_request(restarted)))
    assert refused == {"ok": False, "reason": "switch_reserved"}
    cloud.session.mist_post.assert_called_once()
    restarted.session.mist_post.assert_not_called()


@pytest.mark.parametrize(
    "case,switch,gateway",
    [
        ("success", "created", "created"),
        ("rejected", "failed", "created"),
        ("uncertain", "unknown", "skipped"),
        ("before", "blocked", "skipped"),
        ("between", "created", "blocked"),
    ],
)
def test_policy_pair_execution(tmp_path: Path, case: str, switch: str, gateway: str) -> None:
    """Verify both dependencies before the first POST and check the gateway again after the switch."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    args = {**asdict(policy_request(cloud)), "family": "switch", "members": [FLOOR]}
    reply = exchange(commands, "policy_pair_review", **args)
    assert reply["ok"] is True and reply["reference"].startswith("pair-")
    assert reply["review"]["prefixes"] == reply["gateway"]["prefixes"] == [["10.0.0.0/24", "172.20.1.0/24"]]
    assert json.loads(reply["review"]["body"]) == TRANSLATED
    expected = {**EDGE_BODY, "service_policies": cloud.gateway["service_policies"]}
    assert json.loads(reply["gateway"]["body"]) == expected
    if case == "before":
        cloud.derived_services[EAST].clear()
    cloud.session.mist_post.side_effect = pair_response(cloud, case)
    decision = {"reference": reply["reference"], "answer": "CONFIRM"}
    assert exchange(commands, "apply", **decision) == {"ok": True, "switch": switch, "gateway": gateway}
    assert exchange(commands, "apply", **decision)["reason"] == "invalid_switch_review"
    submitted = [call.kwargs["uri"] for call in cloud.session.mist_post.call_args_list]
    assert submitted == ([DESTINATION] if switch != "blocked" else []) + ([GATEWAYS] if gateway == "created" else [])
    if gateway == "created":
        assert cloud.session.mist_post.call_args.kwargs["body"] == expected
    restarted = Cloud(tmp_path).staging
    assert restarted.result(REQUEST) == switch and restarted.result(replace(REQUEST, family="gateway")) == gateway


@pytest.mark.parametrize("operation", ["site_review", "pair_review", "policy_review", "review", "site_profiles_review"])
def test_policy_pair_scope(tmp_path: Path, operation: str) -> None:
    """No other operation may accept a pair with private service evidence."""
    cloud = Cloud(tmp_path)
    args = {**asdict(policy_request(cloud)), "family": "switch", "members": [FLOOR]}
    cloud.paths.clear()
    assert exchange(SwitchCommands(cloud.staging), operation, **args)["reason"] == "invalid_switch_request"
    assert cloud.paths == []
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("paired", [False, True])
@pytest.mark.parametrize("change", ["subcategory", "local", "quality", "limit", "measurement", "failover"])
def test_changed_policy_options(tmp_path: Path, paired: bool, change: str) -> None:
    """A changed match or rule after review must stop even the first switch submission."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    args = asdict(policy_request(cloud))
    if paired:
        args.update(family="switch", members=[FLOOR])
    reply = exchange(commands, "policy_pair_review" if paired else "policy_review", **args)
    assert reply["ok"] is True
    if change == "subcategory":
        for row in (cloud.lab_services[1], cloud.derived_services[EAST][1]):
            row["app_subcategories"] = ["Audio", "Video"]
    elif change == "limit":
        for row in (cloud.lab_services[2], cloud.derived_services[EAST][2]):
            del row["client_limit_down"]
    elif change == "measurement":
        del cloud.derived_services[WEST][1]["sle_enabled"]
    elif change == "failover":
        for row in (cloud.lab_services[1], cloud.derived_services[EAST][1]):
            row["failover_policy"] = "revertible"
    elif change == "local":
        cloud.gateway["service_policies"][0]["local_routing"] = True
    else:
        del cloud.gateway["service_policies"][1]["appqoe"]
    result = exchange(commands, "apply", reference=reply["reference"], answer="CONFIRM")
    assert result == (
        {"ok": True, "switch": "blocked", "gateway": "skipped"} if paired else {"ok": True, "status": "blocked"}
    )
    cloud.session.mist_post.assert_not_called()


def test_policy_pair_shared_ranges(tmp_path: Path) -> None:
    """Bind an extra switch network to the policy decision and refuse a forged site offer."""
    cloud = Cloud(tmp_path)
    cloud.detail["networks"]["voice"] = {"vlan_id": 50, "subnet": "10.1.0.0/24"}
    source = policy_request(cloud)
    allocation = replace(source.allocation, sources="10.0.0.0/24,10.1.0.0/24")
    request = PolicyPairRequest(
        MSP, SOURCE, TARGET, REQUEST.name, allocation, source.service_digest, (OTHER,), (FLOOR,), family="switch"
    )
    commands = SwitchCommands(cloud.staging)
    reply = exchange(commands, "policy_pair_review", **asdict(request))
    display = SwitchDisplay.parse(request, reply, paired=True)
    assert display.gateway is not None and display.gateway.prefixes == display.review.prefixes
    assert json.loads(display.review.body)["networks"]["voice"]["subnet"] == "172.20.2.0/24"
    assert "172.20.1.64/26" in "\n".join(display.lines())
    site = {**reply, "warning": SiteReview.warning, "reference": reply["reference"].replace("pair-", "site-")}
    with pytest.raises(PreviewError, match="Cannot verify"):
        SwitchDisplay.parse(request, site, paired=True, new_site=True)
    reply["gateway"]["services"].reverse()
    with pytest.raises(PreviewError, match="Cannot verify"):
        SwitchDisplay.parse(request, reply, paired=True)
    assert exchange(commands, "cancel", reference=display.reference) == {"ok": True, "status": "canceled"}
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("members", [[], [FLOOR, FLOOR], [OTHER], [NEW]])
def test_policy_pair_switch_selection(tmp_path: Path, members: list[str]) -> None:
    """Refuse missing, repeated, wrong-type, or foreign switch selections."""
    cloud = Cloud(tmp_path)
    args = {**asdict(policy_request(cloud)), "family": "switch", "members": members}
    reply = exchange(SwitchCommands(cloud.staging), "policy_pair_review", **args)
    assert reply["reason"] == ("switch_unavailable" if members == [NEW] else "invalid_switch_request")
    cloud.session.mist_post.assert_not_called()


def build_inputs(cloud: Cloud) -> dict[str, object]:
    """Map both members to lab switches in reverse order."""
    cloud.build_switches()
    return {
        "msp": MSP,
        "source": asdict(SOURCE),
        "destination": asdict(TARGET),
        "name": "lab-floor",
        "pool": POOL.pool,
        "protected": POOL.protected,
        "members": [OTHER, FLOOR],
        "targets": [NEW, USER],
    }


@pytest.mark.parametrize(
    "case", ["success", "wrong", "cancel", "role", "model", "mac", "lab", "expired", "pod-name", "grant", "port"]
)
def test_evpn_build(tmp_path: Path, case: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the unchanged, confirmed infrastructure may reach the destination SDK."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    reply = exchange(commands, "build_review", **build_inputs(cloud))
    assert reply["ok"] is True and reply["reference"].startswith("build-")
    assert [row["device"] for row in reply["build"]["switches"]] == [USER, NEW]
    assert reply["build"]["port_roles"] == {NEW: "matching", USER: "different"}
    assert reply["build"]["port_overrides"] == {
        NEW: {"member": "unavailable", "topology": "unavailable"},
        USER: {"member": "matching", "topology": "different"},
    }
    assert "PRIVATE-OVERRIDE" not in json.dumps(reply)
    assert "PRIVATE-PORT" not in json.dumps(reply) and "xe-0/0/41" not in json.dumps(reply)
    assert "02000000" not in json.dumps(reply)
    change_build(cloud, case, monkeypatch)
    args = {"reference": reply["reference"], "answer": "confirm" if case == "wrong" else "CONFIRM"}
    if case == "cancel":
        result = exchange(commands, "cancel", reference=args["reference"])
        assert result == {"ok": True, "status": "canceled"}
    else:
        result = exchange(commands, "apply", **args)
        assert result == {"ok": True, "status": "generated" if case == "success" else "blocked"}
    assert cloud.session.mist_post.call_count == int(case == "success")
    assert exchange(commands, "apply", **args) == {"ok": False, "reason": "invalid_switch_review"}


@pytest.mark.parametrize("change", ["member", "topology", "unsupported", "removed"])
def test_evpn_build_override_change(tmp_path: Path, change: str) -> None:
    """Bind both origins even when a private change leaves the displayed comparison unchanged."""
    cloud = Cloud(tmp_path)
    args = build_inputs(cloud)
    commands = SwitchCommands(cloud.staging)
    member = cloud.members[0]["config"]
    topology = cloud.fabric["switch_configs"]["02:00:00:00:00:AB"]
    member["port_config"] = {}
    if change == "unsupported":
        topology["port_config"] = {"xe-0/0/0-2": {"usage": "PRIVATE-RANGE"}}
    review = exchange(commands, "build_review", **args)
    expected = "unsupported" if change == "unsupported" else "different"
    assert review["build"]["port_overrides"][USER] == {"member": "different", "topology": expected}
    assert "PRIVATE-" not in json.dumps(review)
    if change == "removed":
        del member["port_config"]
    elif change == "member":
        member["port_config"]["xe-0/0/3"] = {"usage": "default"}
    else:
        next(iter(topology["port_config"].values()))["description"] = "changed"
    result = exchange(commands, "apply", reference=review["reference"], answer="CONFIRM")
    assert result == {"ok": True, "status": "blocked"}
    cloud.session.mist_post.assert_not_called()


def change_build(cloud: Cloud, case: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Change one observed field after review, without changing the submitted identifiers."""
    if case == "role":
        cloud.members[1]["role"] = "core"
    if case == "port":
        cloud.devices[EAST][0]["port_config"]["xe-0/0/41"]["usage"] = "evpn_downlink"
    if case == "pod-name":
        cloud.fabric["pod_names"]["1"] = "Changed"
    if case == "grant":
        cloud.grant["role"] = "read"
    if case == "model":
        cloud.devices[EAST][1]["model"] = "EX4100"
    if case == "mac":
        cloud.devices[EAST][1]["mac"] = "020000000019"
    if case == "lab":
        cloud.devices[EAST][1]["evpntopo_id"] = OTHER
    if case == "expired":
        monkeypatch.setattr("src.mist.access.auth.operator.worker.campus.staging.monotonic", lambda: float("inf"))


@pytest.mark.parametrize(
    "case",
    [
        "timeout",
        "persistence",
        "wrong-scope",
        "different",
        "address",
        "rejected",
        "error",
        "proxy",
        "malformed",
        "overwrite",
        "device",
        "labels",
        "options",
    ],
)
def test_evpn_build_recovery(tmp_path: Path, case: str) -> None:
    """Keep an uncertain lab site reserved across logins, even under a second name."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    request = build_inputs(cloud)
    reply = exchange(commands, "build_review", **request)
    cloud.session.mist_post.side_effect = build_response(cloud, case)
    result = exchange(commands, "apply", reference=reply["reference"], answer="CONFIRM")
    differences = {
        "different": "membership",
        "address": "addresses",
        "labels": "pod names",
        "options": "routing settings",
    }
    status = "different" if case in differences else "failed" if case == "rejected" else "unknown"
    saved = {"ok": True, "status": status}
    assert result == (saved | {"difference": differences[case]} if case in differences else saved)
    if case in differences:
        assert differences[case] in SwitchOutcome.build("apply", result).text
    assert cloud.session.mist_post.call_count == 1
    login = SwitchCommands(SwitchStaging(cloud.session, cloud.identity, tmp_path))
    scope = {key: request[key] for key in ("msp", "source", "destination", "name")}
    assert exchange(login, "result", family="build", **scope) == saved
    if status == "unknown":
        cloud.lab_fabric.clear()
        request["name"] = "lab-other"
        assert exchange(login, "build_review", **request)["ok"] is False
        assert cloud.session.mist_post.call_count == 1


def build_response(cloud: Cloud, case: str) -> Callable[..., SimpleNamespace]:
    """Distinguish a definite refusal from a changed or unverifiable outcome."""

    def respond(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Change only the generated reply or the separate lab observation."""
        reply = cloud.generate(uri, body)
        if case == "timeout":
            raise requests.Timeout
        if case == "persistence":
            cloud.lab_fabric.append({"id": OTHER, "site_id": EAST, "org_id": LAB, "for_site": True, **reply.data})
        if case == "wrong-scope":
            reply.data["site_id"] = WEST
        if case == "different":
            reply.data["switches"][0]["pods"].reverse()
        if case == "address":
            reply.data["switches"][0]["router_id"] = "172.20.2.20"
        if case == "rejected":
            reply.status_code = 400
        if case == "error":
            reply.status_code = 500
        if case == "proxy":
            reply.proxy_error = True
        if case == "malformed":
            reply.data["switches"][0] = None
        if case == "overwrite":
            reply.data["overwrite"] = 0
        if case == "device":
            cloud.devices[EAST][0]["evpntopo_id"] = OTHER
        if case == "labels":
            reply.data["pod_names"].clear()
        if case == "options":
            reply.data["evpn_options"]["overlay"]["as"] += 1
        return reply

    return respond


@pytest.mark.parametrize("change", [{"overwrite": True}, {"body": {}}, {"members": [FLOOR]}, {"targets": [NEW, NEW]}])
def test_evpn_build_invalid_fields(tmp_path: Path, change: dict[str, object]) -> None:
    """Reject caller-controlled bodies and invalid mappings before an SDK read."""
    cloud = Cloud(tmp_path)
    reply = exchange(SwitchCommands(cloud.staging), "build_review", **(build_inputs(cloud) | change))
    assert reply == {"ok": False, "reason": "invalid_switch_request"}
    cloud.session.mist_get.assert_not_called()
    cloud.session.mist_post.assert_not_called()


def test_evpn_build_reservation_race(tmp_path: Path) -> None:
    """Two operators with different names must not submit against one uncertain site."""
    barrier = Barrier(2, timeout=10)
    scope = SwitchScope(MSP, SOURCE, TARGET, "lab-first", family="build")

    def claim(operator: str) -> str:
        """Reserve after both workers see the same free site."""
        journal = SwitchHistory(tmp_path, operator).builds
        candidate = replace(scope, name="lab-second") if operator == OTHER else scope
        journal.check(candidate)
        barrier.wait()
        try:
            journal.reserve(candidate)
        except sqlite3.IntegrityError:
            return "blocked"
        assert journal.check(candidate, lookup=True) == "unknown"
        assert SwitchHistory(tmp_path, NEW).builds.check(candidate, lookup=True) is None
        return "reserved"

    with ThreadPoolExecutor(max_workers=2) as workers:
        assert sorted(workers.map(claim, [USER, OTHER])) == ["blocked", "reserved"]


@pytest.mark.parametrize(
    "case",
    [
        "peer",
        "member",
        "private",
        "model",
        "reference",
        "pool",
        "routing",
        "tenant",
        "missing",
        "foreign",
        "text",
        "origin",
        "override",
        "extra",
        "absent",
    ],
)
def test_evpn_build_report_limits(tmp_path: Path, case: str) -> None:
    """A changed review may not expose a private address or authorize a different generation."""
    cloud = Cloud(tmp_path)
    args = build_inputs(cloud)
    request = SwitchCommand.parse({"op": "campus_switch", "name": "build_review", "args": args})
    assert isinstance(request, BuildRequest)
    report = BuildReport(request, ("EX4400-48P", "EX4400-48P"))
    reply = exchange(SwitchCommands(cloud.staging), "build_review", **args)
    assert BuildDisplay.parse(report, reply).reference == reply["reference"]
    data = reply["build"]
    changes = {
        "origin": lambda: data["port_overrides"][USER].pop("member"),
        "override": lambda: data["port_overrides"][USER].update(topology="PRIVATE-OVERRIDE"),
        "extra": lambda: data["port_overrides"][NEW].update(other="matching"),
        "absent": lambda: data["port_overrides"].pop(NEW),
        "missing": lambda: data["port_roles"].pop(USER),
        "foreign": lambda: data["port_roles"].update({FLOOR: "matching"}),
        "text": lambda: data["port_roles"].update({USER: "PRIVATE-PORT"}),
        "peer": lambda: data["switches"][0].update(downlinks=[USER]),
        "member": lambda: data["switches"][1].update(device=USER),
        "private": lambda: data["switches"][1].update(mac="020000000012"),
        "model": lambda: data["models"].clear(),
        "reference": lambda: reply.update(reference=reply["reference"].removeprefix("build-")),
        "pool": lambda: data["prefixes"][0].reverse(),
        "routing": lambda: data["options"].pop("overlay"),
        "tenant": lambda: data["options"].update(vs_instances={"test": {}}),
    }
    changes[case]()
    with pytest.raises(PreviewError, match="administrator access"):
        BuildDisplay.parse(report, reply)
    cloud.session.mist_post.assert_not_called()


def profile_inputs(
    cloud: Cloud, *, dual: bool = False, combined: bool = False, tenants: bool = False
) -> dict[str, object]:
    """Obtain all four source fingerprints through the read-only worker contract."""
    if dual or combined:
        cloud.router_interfaces(ipv6=True)
    else:
        cloud.dual_routers()
    if combined:
        cloud.shared_switch()
    if tenants:
        for number, device in enumerate(cloud.devices[WEST][1:], 1):
            addresses = [f"10.0.0.10{number}", f"2001:db8:1::{number}00/120"]
            device["networks"][0]["tenants"] = {"local-tools": {"addresses": addresses}}
    reads = CampusReads(cloud.session, cloud.identity)

    def fingerprint(name: str, **extra: object) -> str:
        """Include the exact site report envelope in the reviewed evidence."""
        args = {"msp_id": MSP, "org_id": PROD, "site_id": WEST, **extra}
        reply = reads.run({"op": "campus", "name": name, "args": args})
        assert reply["ok"] is True
        return SourceEvidence.fingerprint(reply)

    routers = RouterEvidence(OTHER, USER, fingerprint("router_plan", first=OTHER, second=USER))
    fabric = fingerprint("fabric_interfaces", switches=[FLOOR]) if combined else fingerprint("fabric_plan")
    evidence = SourceEvidence(
        fingerprint("devices"), fingerprint("networks"), fabric, routers, (FLOOR,) if combined else ()
    )
    allocation = replace(POOL, sources="10.0.0.0/24,10.1.0.0/24", evidence=evidence)
    if dual or combined:
        allocation = Allocation(
            allocation.sources + ",2001:db8:1::/64", POOL.pool + ",fd00::/62", POOL.protected + ",fd00::/64", evidence
        )
    return {
        **asdict(REQUEST),
        "family": "profile",
        "topology": OTHER,
        "members": [FLOOR],
        "allocation": asdict(allocation),
    }


def test_switch_override_origin_change(tmp_path: Path) -> None:
    """A matching new override still changes the reviewed source of the interface."""
    cloud = Cloud(tmp_path)
    args = profile_inputs(cloud, combined=True)
    commands = SwitchCommands(cloud.staging)
    review = exchange(commands, "site_profiles_review", **args)
    assert review["ok"] is True
    device = cloud.devices[WEST][0]
    cloud.members[0]["config"] = {key: device[key] for key in ("networks", "other_ip_configs")}
    result = exchange(commands, "apply", reference=review["reference"], answer="CONFIRM")
    assert result["statuses"] == ["blocked", "skipped", "skipped"]
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("field,changed", [("pods", [1, 3]), ("router_id", "192.0.2.2"), ("downlink_ips", [])])
def test_source_placement_change(tmp_path: Path, field: str, changed: object) -> None:
    """Changing even an unmapped source host must invalidate the pending approval."""
    cloud = Cloud(tmp_path)
    cloud.members[0].update(pods=[3, 1], router_id="192.0.2.1", downlink_ips=["10.1.0.5/31"])
    args = profile_inputs(cloud, combined=True)
    commands = SwitchCommands(cloud.staging)
    review = exchange(commands, "site_profiles_review", **args)
    assert review["ok"] is True
    cloud.members[0][field] = changed
    result = exchange(commands, "apply", reference=review["reference"], answer="CONFIRM")
    assert result["statuses"] == ["blocked", "skipped", "skipped"]
    assert result["site"] == "skipped"
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize(
    "kind,count,eligible",
    [
        ("ap", 1000, True),
        ("switch", 999, True),
        ("switch", 1000, False),
        ("gateway", 998, True),
        ("gateway", 999, False),
    ],
)
def test_combined_profile_capacity(tmp_path: Path, kind: str, count: int, eligible: bool) -> None:
    """Reserve space for each device type independently while retaining one name namespace."""
    cloud = Cloud(tmp_path)
    cloud.profiles = [
        {"id": str(UUID(int=3000 + index)), "org_id": LAB, "type": kind, "name": f"existing-{index}"}
        for index in range(count)
    ]
    args = profile_inputs(cloud, combined=True)
    result = exchange(SwitchCommands(cloud.staging), "profile_review", **args)
    assert result["ok"] is eligible
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize(
    "case,expected,posts",
    [
        ("created", ["created"] * 6, 6),
        ("template", ["blocked"] + ["skipped"] * 5, 0),
        ("collision", ["blocked"] + ["skipped"] * 5, 0),
        ("router", ["blocked"] + ["skipped"] * 5, 0),
        ("unknown", ["unknown"] + ["skipped"] * 5, 1),
        ("rejected", ["failed"] + ["created"] * 5, 6),
        ("refused", ["created"] * 3 + ["failed", "created", "skipped"], 5),
        ("changed", ["created"] * 5 + ["blocked"], 5),
        ("late", ["created"] * 5 + ["unknown"], 6),
        ("uncertain-switch", ["created"] * 3 + ["unknown", "skipped", "skipped"], 4),
    ],
)
def test_site_profiles(tmp_path: Path, case: str, expected: list[str], posts: int) -> None:
    """Keep independent profiles separate from the two mandatory site dependencies."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    args = profile_inputs(cloud, combined=True)
    reply = exchange(commands, "site_profiles_review", **args)
    assert reply["ok"] is True and reply["reference"].startswith("campus-3-")
    assert "directory" not in reply["profiles"] and "directory" not in reply
    if case == "template":
        cloud.gateway["router_id"] = "10.0.0.77"
    if case == "collision":
        cloud.lab_sites[0]["name"] = "LAB-FLOOR"
    if case == "router":
        cloud.devices[WEST][2]["router_id"] = "10.0.0.78"
    cloud.session.mist_post.side_effect = campus_response(cloud, case)
    decision = {"reference": reply["reference"], "answer": "CONFIRM"}
    result = exchange(commands, "apply", **decision)
    assert result == dict(ok=True, statuses=expected[:3], switch=expected[3], gateway=expected[4], site=expected[5])
    assert cloud.session.mist_post.call_count == posts
    assert exchange(commands, "apply", **decision)["reason"] == "invalid_switch_review"
    check_campus_history(Cloud(tmp_path), expected)


def campus_response(cloud: Cloud, case: str) -> Callable[[str, dict[str, object]], SimpleNamespace]:
    """Inject the first rejection or change a profile before the final site check."""

    def submit(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Use distinct template identities so swapped site references fail."""
        if body["name"] == "lab-floor-1" and case in ("unknown", "rejected"):
            return SimpleNamespace(status_code=500 if case == "unknown" else 400, proxy_error=False)
        if uri == DESTINATION and case == "refused":
            return SimpleNamespace(status_code=400, proxy_error=False)
        if uri == DESTINATION and case == "uncertain-switch":
            raise TimeoutError("No switch reply.")
        reply = cloud.create(uri, body)
        if uri == SITES and case == "late":
            cloud.profiles[0]["networks"] = {}
        if uri == GATEWAYS:
            reply.data["id"] = str(UUID(int=111))
            if case == "changed":
                cloud.profiles[0]["networks"] = {}
        return reply

    return submit


def check_campus_history(cloud: Cloud, expected: list[str]) -> None:
    """Recover the six original names in a new worker, including deferred actions."""
    commands = SwitchCommands(cloud.staging)
    scope = asdict(REQUEST)
    del scope["allocation"]
    for index, family in enumerate(("profile", "profile", "profile", "switch", "gateway", "site")):
        name = f"lab-floor-{index + 1}" if family == "profile" else "lab-floor"
        result = exchange(commands, "result", **{**scope, "family": family, "name": name})
        assert result["ok"] is True and result["status"] == expected[index]
        if family == "switch" and expected[index] == "skipped":
            assert "Check the profile results" in SavedTemplate.describe(REQUEST, result)
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("prefix", ["site-", "pair-", "profiles-", "combined-3-", "campus-7-"])
def test_site_profiles_substitution(tmp_path: Path, prefix: str) -> None:
    """A narrower approval cannot consume or retain the full site decision."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    reply = exchange(commands, "site_profiles_review", **profile_inputs(cloud, combined=True))
    reference = reply["reference"]
    for value in (prefix + reference[-64:], reference):
        assert exchange(commands, "apply", reference=value, answer="CONFIRM")["ok"] is False
    cloud.session.mist_post.assert_not_called()


def test_site_profiles_maximum(tmp_path: Path) -> None:
    """Verify ten separate actions and a subnet that only the source template claims."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    args = switch_profile_inputs(cloud, 5, combined=True)
    cloud.gateway["networks"].append({"name": "office", "subnet": "10.3.0.0/24", "gateway": "10.3.0.1"})
    args["allocation"]["sources"] += ",10.3.0.0/24"
    reply = exchange(commands, "site_profiles_review", **args)
    assert reply["reference"].startswith("campus-7-")
    assert ["10.3.0.0/24", "172.20.3.0/24"] in reply["profiles"]["prefixes"]
    cloud.session.mist_post.side_effect = campus_response(cloud, "created")
    result = exchange(commands, "apply", reference=reply["reference"], answer="CONFIRM")
    assert result == {
        "ok": True,
        "statuses": ["created"] * 7,
        "switch": "created",
        "gateway": "created",
        "site": "created",
    }
    assert [item.kwargs["uri"] for item in cloud.session.mist_post.call_args_list] == [
        *([PROFILES] * 7),
        DESTINATION,
        GATEWAYS,
        SITES,
    ]
    assert cloud.gateways[0]["networks"][1]["gateway"] == "172.20.3.1"


@pytest.mark.parametrize(
    "statuses", [["unknown", "skipped", "skipped"], ["created"] * 2, ["blocked", "created", "created"]]
)
def test_site_profiles_invalid_result(statuses: list[str]) -> None:
    """Never report success when the claimed site follows missing or stopped profiles."""
    reply = dict(ok=True, statuses=statuses, switch="created", gateway="created", site="created")
    result = SwitchOutcome.campus(reply, 3)
    assert result.successful is False and SwitchOutcome.UNKNOWN in result.text


@pytest.mark.parametrize("case", ["created", "switch", "router", "collision", "late"])
def test_combined_profiles(tmp_path: Path, case: str) -> None:
    """Bind both device types to the reviewed map, including the last numbered target."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    args = profile_inputs(cloud, combined=True)
    if case == "collision":
        cloud.profiles.append({"id": NEW, "org_id": LAB, "type": "ap", "name": "LAB-FLOOR-3"})
    reply = exchange(commands, "profile_review", **args)
    if case == "collision":
        assert reply == {"ok": False, "reason": "switch_unavailable"}
        cloud.session.mist_post.assert_not_called()
        return
    assert reply["ok"] is True and reply["reference"].startswith("combined-3-")
    if case == "switch":
        cloud.devices[WEST][0]["other_ip_configs"]["users"]["ip"] = "10.0.0.18"
    if case == "router":
        cloud.devices[WEST][2]["ip_configs"]["users"]["ip6"] = "2001:db8:1::63"
    if case == "late":
        cloud.session.mist_post.side_effect = change_first_switch(cloud)
    reference = reply["reference"]
    check_combined_results(cloud, exchange(commands, "apply", reference=reference, answer="CONFIRM"), case)


def change_first_switch(cloud: Cloud) -> Callable[[str, dict[str, object]], SimpleNamespace]:
    """Change the earlier switch during the first gateway submission."""

    def submit(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Keep the original switch name and ID so only the settings check detects the change."""
        if body["name"] == "lab-floor-2":
            cloud.profiles[0]["other_ip_configs"]["users"]["ip"] = "172.20.1.18"
        return cloud.create(uri, body)

    return submit


def check_combined_results(cloud: Cloud, result: dict[str, object], case: str) -> None:
    """Verify cross-type drift, shared dual-stack offsets, and ordered durable actions."""
    if case in ("switch", "router"):
        assert result == {"ok": True, "statuses": ["blocked", "skipped", "skipped"]}
        cloud.session.mist_post.assert_not_called()
        return
    if case == "late":
        assert result == {"ok": True, "statuses": ["created", "unknown", "skipped"]}
        assert cloud.session.mist_post.call_count == 2
        return
    assert result == {"ok": True, "statuses": ["created"] * 3}
    assert [row["type"] for row in cloud.profiles] == ["switch", "gateway", "gateway"]
    for index, host in enumerate(("17", "61", "62")):
        body = cloud.profiles[index]
        assert body["name"] == f"lab-floor-{index + 1}"
        settings = body["ip_configs" if index else "other_ip_configs"]["users"]
        assert settings["ip"] == f"172.20.1.{host}" and settings["ip6"] == f"fd00:0:0:1::{host}"


@pytest.mark.parametrize("empty", [False, True])
def test_combined_tenant_scope(tmp_path: Path, empty: bool) -> None:
    """Keep explicit empty maps and identical maps without adding gateway fields to switch networks."""
    cloud = Cloud(tmp_path)
    tenant = {} if empty else {"local-tools": {"addresses": ["10.0.0.101", "2001:db8:1::100/120"]}}
    cloud.source_networks[0]["tenants"] = tenant
    args = profile_inputs(cloud, combined=True)
    commands = SwitchCommands(cloud.staging)
    review = exchange(commands, "profile_review", **args)
    assert review["ok"] is True
    reply = exchange(commands, "apply", reference=review["reference"], answer="CONFIRM")
    assert reply == {"ok": True, "statuses": ["created"] * 3}
    switch, first, second = cloud.session.mist_post.call_args_list
    assert "tenants" not in switch.kwargs["body"]["networks"]["users"]
    matches = {} if empty else {"local-tools": {"addresses": ["172.20.1.101", "fd00:0:0:1::100/120"]}}
    for call in (first, second):
        assert call.kwargs["body"]["networks"][0]["tenants"] == matches


@pytest.mark.parametrize("case", ["created", "changed", "conflict"])
def test_organization_profile_tenants(tmp_path: Path, case: str) -> None:
    """Retain reachable organization matches unless an explicit local definition contradicts them."""
    cloud = Cloud(tmp_path)
    addresses = ["10.0.0.8", "2001:db8:1::100/120"]
    cloud.source_networks[0]["tenants"] = {"office": {"addresses": addresses}}
    args = profile_inputs(cloud, dual=True, tenants=case == "conflict")
    commands = SwitchCommands(cloud.staging)
    review = exchange(commands, "profile_review", **args)
    if case == "conflict":
        assert review["ok"] is False and "reference" not in review
        cloud.session.mist_post.assert_not_called()
        return
    assert review["ok"] is True
    if case == "changed":
        addresses.reverse()
    reply = exchange(commands, "apply", reference=review["reference"], answer="CONFIRM")
    if case == "changed":
        assert reply == {"ok": True, "first": "blocked", "second": "skipped"}
        cloud.session.mist_post.assert_not_called()
        return
    assert reply == {"ok": True, "first": "created", "second": "created"}
    assert cloud.session.mist_post.call_count == 2
    expected = {"office": {"addresses": ["172.20.1.8", "fd00:0:0:1::100/120"]}}
    assert [call.kwargs["body"]["networks"][0]["tenants"] for call in cloud.session.mist_post.call_args_list] == [
        expected,
        expected,
    ]


@pytest.mark.parametrize("case", ["created", "blocked", "unknown"])
def test_gateway_profile_tenants(tmp_path: Path, case: str) -> None:
    """Keep same-name tenants independent across a dual-stack gateway pair and its recovery records."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    args = profile_inputs(cloud, dual=True, tenants=True)
    review = exchange(commands, "profile_review", **args)
    assert review["ok"] is True
    if case == "blocked":
        cloud.devices[WEST][2]["networks"][0]["tenants"]["local-tools"]["addresses"].reverse()
    if case == "unknown":
        cloud.session.mist_get.side_effect = profile_read(cloud, "lost-tenants")
    reply = exchange(commands, "apply", reference=review["reference"], answer="CONFIRM")
    second = "created" if case == "created" else "skipped"
    assert reply == {"ok": True, "first": case, "second": second}
    verify_profile_history(tmp_path, args, case, second)
    assert cloud.session.mist_post.call_count == {"created": 2, "blocked": 0, "unknown": 1}[case]
    for number, call in enumerate(cloud.session.mist_post.call_args_list, 1):
        expected = [f"172.20.1.10{number}", f"fd00:0:0:1::{number}00/120"]
        assert call.kwargs["body"]["networks"][0]["tenants"] == {"local-tools": {"addresses": expected}}


@pytest.mark.parametrize("drift", [False, True])
def test_gateway_profile_dual_stack(tmp_path: Path, drift: bool) -> None:
    """Bind the two distinct IPv6 hosts to the same approval as the ordered IPv4 settings."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    reply = exchange(commands, "profile_review", **profile_inputs(cloud, dual=True))
    assert reply["ok"] is True
    if drift:
        cloud.devices[WEST][2]["ip_configs"]["users"]["ip6"] = "2001:db8:1::ff"
    result = exchange(commands, "apply", reference=reply["reference"], answer="CONFIRM")
    if drift:
        assert result == {"ok": True, "first": "blocked", "second": "skipped"}
        cloud.session.mist_post.assert_not_called()
        return
    assert result == {"ok": True, "first": "created", "second": "created"}
    assert cloud.session.mist_post.call_count == 2
    for number, call in enumerate(cloud.session.mist_post.call_args_list, 1):
        assert call.kwargs["uri"] == PROFILES
        assert call.kwargs["body"]["ip_configs"] == {
            "users": {
                "type": "static",
                "ip": f"172.20.1.6{number}",
                "netmask": "24",
                "type6": "static",
                "ip6": f"fd00:0:0:1::6{number}",
                "netmask6": "/64",
                "secondary_ips": [f"172.20.1.7{number}/24"],
            }
        }


@pytest.mark.parametrize(
    "case", ["switch", "duplicate", "partial", "missing", "foreign", "extra", "long", "topology", "type", "member"]
)
def test_profile_review_limits(tmp_path: Path, case: str) -> None:
    """Reject mixed commands and incomplete inventories, even when the gateway list is empty."""
    cloud = Cloud(tmp_path)
    args = profile_inputs(cloud)
    record = {"id": NEW, "org_id": LAB, "type": "switch", "name": "LAB-FLOOR-1" if case == "switch" else "other"}
    cloud.profiles.append(record)
    if case == "duplicate":
        cloud.profiles.append({**record, "type": "ap", "name": "unique"})
    if case == "foreign":
        record["org_id"] = PROD
    if case in ("partial", "missing"):
        cloud.session.mist_get.side_effect = profile_read(cloud, case)
    changes = {
        "extra": {"body": {}},
        "long": {"name": "lab-" + "x" * 58},
        "topology": {"topology": WEST},
        "member": {"members": [FLOOR, USER]},
    }
    result = exchange(
        SwitchCommands(cloud.staging),
        "review" if case == "type" else "profile_review",
        **(args | changes.get(case, {})),
    )
    assert result == {
        "ok": False,
        "reason": "invalid_switch_request" if case in ("extra", "long", "type") else "switch_unavailable",
    }
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("prefix", ["", "pair-", "site-", "profiles-", "switches-3-", "combined-7-"])
def test_profile_decision_namespace(tmp_path: Path, prefix: str) -> None:
    """Consume the pending decision even when a template or site prefix replaces the profile prefix."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    combined = prefix in ("profiles-", "switches-3-", "combined-7-")
    reply = exchange(commands, "profile_review", **profile_inputs(cloud, combined=combined))
    reference = reply["reference"]
    for supplied in (prefix + reference[-64:], reference):
        result = exchange(commands, "apply", reference=supplied, answer="CONFIRM")
        assert result == {"ok": False, "reason": "invalid_switch_review"}
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("first,second", [("unknown", "created"), ("blocked", "failed"), ("created", None)])
def test_profile_response_sequence(first: str, second: str | None) -> None:
    """Do not treat a contradictory or truncated worker reply as proof of creation."""
    result = SwitchOutcome.profiles({"ok": True, "first": first, "second": second})
    assert result.successful is False
    assert result.text == SwitchOutcome.UNKNOWN + " Check both saved profile results."


@pytest.mark.parametrize(
    "statuses",
    [[], ["created"], ["created"] * 3, ["unknown", "created"], ["blocked", "failed"], ["skipped", "skipped"]],
)
def test_switch_profile_sequence(statuses: list[str]) -> None:
    """Reject a reply with the wrong action count or an impossible submission sequence."""
    result = SwitchOutcome.numbered_profiles({"ok": True, "statuses": statuses}, 2)
    assert result.successful is False
    assert result.text == SwitchOutcome.UNKNOWN + " Check each saved profile result."


def switch_profile_inputs(cloud: Cloud, count: int, *, combined: bool = False) -> dict[str, object]:
    """Select explicit switch interfaces in reverse order through the real discovery boundary."""
    devices = []
    cloud.members.clear()
    for number in range(1, count + 1):
        mac = f"0200000000{number:02x}"
        cloud.members.append({"mac": mac, "role": "access"})
        device = {**cloud.devices[WEST][0], "mac": mac, "org_id": PROD, "id": str(UUID(int=1000 + number))}
        device["networks"] = {"users": {"subnet": "10.0.0.0/24", "vlan_id": 40}}
        device["other_ip_configs"] = {"users": {"type": "static", "ip": f"10.0.0.{number}", "netmask": "/24"}}
        devices.append(device)
    if combined:
        cloud.dual_routers()
        devices.extend(cloud.devices[WEST][1:])
    cloud.devices[WEST] = devices
    return switch_evidence(cloud, replace(POOL, sources="10.0.0.0/24,10.1.0.0/24"))


def switch_evidence(cloud: Cloud, pool: Allocation) -> dict[str, object]:
    """Fingerprint the final source records before the worker reconstructs the profile bodies."""
    members = [device["id"] for device in reversed(cloud.devices[WEST]) if device["type"] == "switch"]
    reads = CampusReads(cloud.session, cloud.identity)
    scope = {"msp_id": MSP, "org_id": PROD, "site_id": WEST}
    digests = []
    for name in ("devices", "networks", "fabric_interfaces"):
        args = {**scope, "switches": members} if name == "fabric_interfaces" else scope
        digests.append(SourceEvidence.fingerprint(reads.run({"op": "campus", "name": name, "args": args})))
    routers = None
    if len(members) != len(cloud.devices[WEST]):
        args = {**scope, "first": OTHER, "second": USER}
        report = reads.run({"op": "campus", "name": "router_plan", "args": args})
        routers = RouterEvidence(OTHER, USER, SourceEvidence.fingerprint(report))
    evidence = SourceEvidence(*digests, routers, tuple(members))
    allocation = replace(pool, evidence=evidence)
    fields = {"family": "profile", "topology": OTHER, "members": members, "allocation": asdict(allocation)}
    return {**asdict(REQUEST), **fields}


@pytest.mark.parametrize("case", ["seven", "excess", "reordered", "overlap", "duplicate"])
def test_combined_members(tmp_path: Path, case: str) -> None:
    """Verify both boundary counts and preserve switch order before the gateway pair."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    args = switch_profile_inputs(cloud, 6 if case == "excess" else 5, combined=True)
    if case == "reordered":
        args["members"].reverse()
    if case == "overlap":
        args["allocation"]["evidence"]["router_plan"]["first"] = args["members"][0]
    if case == "duplicate":
        args["members"][1] = args["members"][0]
    reply = exchange(commands, "profile_review", **args)
    if case != "seven":
        assert reply == {"ok": False, "reason": "invalid_switch_request"}
        cloud.session.mist_post.assert_not_called()
        return
    assert reply["reference"].startswith("combined-7-")
    result = exchange(commands, "apply", reference=reply["reference"], answer="CONFIRM")
    assert result == {"ok": True, "statuses": ["created"] * 7}
    assert [row["type"] for row in cloud.profiles] == ["switch"] * 5 + ["gateway"] * 2
    assert [row["name"] for row in cloud.profiles] == [f"lab-floor-{index}" for index in range(1, 8)]
    assert cloud.profiles[0]["other_ip_configs"]["users"]["ip"] == "172.20.1.5"


@pytest.mark.parametrize("family", ["ipv6", "dual", "drift"])
@pytest.mark.parametrize("mask", [{}, {"netmask6": "/64"}])
def test_switch_profile_ipv6(tmp_path: Path, mask: dict[str, str], family: str) -> None:
    """Keep only the active families on a dual-stack network and bind each to the review."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    subnet = "2001:db8:1::/64"
    cloud.source_networks[0]["subnet6"] = subnet
    device = cloud.devices[WEST][0]
    cloud.devices[WEST] = [device]
    device.update(org_id=PROD, ip_config={"type": "static", "ip": "192.0.2.17"})
    device["networks"] = {"users": {"vlan_id": 40, "subnet": "10.0.0.0/24", "subnet6": subnet}}
    settings = {"type6": "static", "ip6": "2001:db8:1::abc", "evpn_anycast": False, **mask}
    network = {"vlan_id": 40, "subnet6": "fd00:0:0:1::/64"}
    expected = {**settings, "ip6": "fd00:0:0:1::abc"}
    if family != "ipv6":
        settings.update(type="static", ip="10.0.0.17", netmask="255.255.255.0")
        expected.update(type="static", ip="172.20.1.17", netmask="255.255.255.0")
        network["subnet"] = "172.20.1.0/24"
    device["other_ip_configs"] = {"users": settings}
    pool = Allocation(f"10.0.0.0/24,10.1.0.0/24,{subnet}", "172.20.0.0/22,fd00::/62", "172.20.0.0/24,fd00::/64")
    reply = exchange(commands, "profile_review", **switch_evidence(cloud, pool))
    if family == "drift":
        settings["ip6"] = "2001:db8:1::def"
    result = exchange(commands, "apply", reference=reply["reference"], answer="CONFIRM")
    if family == "drift":
        assert result == {"ok": True, "statuses": ["blocked"]}
        cloud.session.mist_post.assert_not_called()
        return
    assert result == {"ok": True, "statuses": ["created"]}
    cloud.session.mist_post.assert_called_once_with(
        uri=PROFILES,
        body={
            "name": "lab-floor-1",
            "type": "switch",
            "networks": {"users": network},
            "other_ip_configs": {"users": expected},
        },
    )


@pytest.mark.parametrize(
    "status,expected", [(400, ["failed", "created", "created"]), (500, ["unknown", "skipped", "skipped"])]
)
@pytest.mark.parametrize("combined", [False, True])
def test_switch_profile_partial(tmp_path: Path, status: int, expected: list[str], combined: bool) -> None:
    """Keep the original numbering after rejection and never retry an uncertain submission."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    args = profile_inputs(cloud, combined=True) if combined else switch_profile_inputs(cloud, 3)
    reply = exchange(commands, "profile_review", **args)

    def submit(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Reject only the first profile so independent submissions can succeed."""
        if body["name"] == "lab-floor-1":
            return SimpleNamespace(status_code=status, proxy_error=False)
        return cloud.create(uri, body)

    cloud.session.mist_post.side_effect = submit
    result = exchange(commands, "apply", reference=reply["reference"], answer="CONFIRM")
    assert result == {"ok": True, "statuses": expected}
    assert cloud.session.mist_post.call_count == 1 + expected.count("created")
    assert [row["name"] for row in cloud.profiles] == (["lab-floor-2", "lab-floor-3"] if status == 400 else [])
    restarted = SwitchCommands(Cloud(tmp_path).staging)
    scope = {key: args[key] for key in ("msp", "source", "destination", "family")}
    for number, outcome in enumerate(expected, 1):
        saved = exchange(restarted, "result", **scope, name=f"lab-floor-{number}")
        assert saved == {"ok": True, "status": outcome}


@pytest.mark.parametrize("case", ["five", "excess", "reordered", "wrong-count", "missing", "late"])
def test_switch_profile_batch(tmp_path: Path, case: str) -> None:
    """Bind the review to all five source IDs and stop when an earlier profile changes."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    args = switch_profile_inputs(cloud, 6 if case == "excess" else 5)
    if case == "reordered":
        args["members"] = list(reversed(args["members"]))
    if case == "missing":
        del cloud.devices[WEST][0]["other_ip_configs"]
    reply = exchange(commands, "profile_review", **args)
    if case in ("excess", "reordered", "missing"):
        assert reply["ok"] is False and "reference" not in reply
        cloud.session.mist_post.assert_not_called()
        return
    reference = reply["reference"]
    assert reference.startswith("switches-5-")
    if case == "wrong-count":
        forged = reference.replace("switches-5-", "switches-1-")
        for supplied in (forged, reference):
            assert exchange(commands, "apply", reference=supplied, answer="CONFIRM")["ok"] is False
        cloud.session.mist_post.assert_not_called()
        return
    check_switch_batch(cloud, commands, reference, case)


def check_switch_batch(cloud: Cloud, commands: SwitchCommands, reference: str, case: str) -> None:
    """Change the second profile after its verification to detect checks limited to the first profile."""

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Change only the saved profile, not the source or the name directory."""
        response = cloud.read(uri, query)
        if case == "late" and uri == PROFILES and len(cloud.profiles) == 2 and query["type"] == "gateway":
            cloud.profiles[1]["other_ip_configs"] = {}
        return response

    cloud.session.mist_get.side_effect = read
    result = exchange(commands, "apply", reference=reference, answer="CONFIRM")
    expected = ["created"] * 5 if case == "five" else ["created", "created", "blocked", "skipped", "skipped"]
    assert result == {"ok": True, "statuses": expected}
    assert len(cloud.profiles) == cloud.session.mist_post.call_count == expected.count("created")
    if case == "five":
        for number, row in enumerate(cloud.profiles, 1):
            assert row["name"] == f"lab-floor-{number}"
            assert row["other_ip_configs"]["users"] == {
                "type": "static",
                "ip": f"172.20.1.{6-number}",
                "netmask": "/24",
            }


def profile_read(cloud: Cloud, case: str) -> Callable[..., SimpleNamespace]:
    """Change only the private page or detail that the test selects."""

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Keep the creation response distinct from the independent lookup."""
        response = cloud.read(uri, query)
        if case == "partial" and uri == PROFILES:
            response.headers["X-Page-Total"] = "20"
        if case == "missing" and uri == PROFILES:
            del response.headers
        if case == "detail" and uri.startswith(PROFILES + "/"):
            response.data = {**response.data, "router_id": "172.20.1.99"}
        if case == "lost-tenants" and uri.startswith(PROFILES + "/"):
            network = {**response.data["networks"][0], "tenants": {}}
            response.data = {**response.data, "networks": [network]}
        if uri == PROFILES and cloud.profiles and query["type"] == "gateway":
            if case == "between":
                cloud.lab_settings["ntp_servers"] = ["172.20.1.61"]
            if case == "changed":
                cloud.profiles[0]["router_id"] = "172.20.1.88"
        return response

    return read


@pytest.mark.parametrize(
    "case,first,second,count",
    [
        ("success", "created", "created", 2),
        ("second", "created", "failed", 2),
        ("between", "created", "blocked", 1),
        ("changed", "created", "blocked", 1),
        ("lab", "blocked", "skipped", 0),
        ("expired", "blocked", "skipped", 0),
        ("access", "blocked", "skipped", 0),
        ("detail", "unknown", "skipped", 1),
        ("timeout", "unknown", "skipped", 1),
        ("server", "unknown", "skipped", 1),
        ("limit", "unknown", "skipped", 1),
        ("empty", "unknown", "skipped", 1),
        ("proxy", "unknown", "skipped", 1),
    ],
)
def test_profile_recovery(tmp_path: Path, case: str, first: str, second: str, count: int) -> None:
    """Keep independent restart-safe results and prevent replay of a consumed decision."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    args = profile_inputs(cloud)
    reply = exchange(commands, "profile_review", **args)
    assert reply["ok"] is True and reply["reference"].startswith("profiles-")
    cloud.session.mist_get.side_effect = profile_read(cloud, case)
    cloud.session.mist_post.side_effect = profile_post(cloud, case)
    if case == "lab":
        cloud.lab_settings["dns_servers"] = ["172.20.1.11"]
    if case == "access":
        cloud.grant["role"] = "read"
    if case == "expired":
        cloud.staging._deadline = 0
    decision = {"reference": reply["reference"], "answer": "CONFIRM"}
    assert exchange(commands, "apply", **decision) == {"ok": True, "first": first, "second": second}
    assert exchange(commands, "apply", **decision) == {"ok": False, "reason": "invalid_switch_review"}
    assert cloud.session.mist_post.call_count == count
    verify_profile_history(tmp_path, args, first, second)


def profile_post(cloud: Cloud, case: str) -> Callable[..., SimpleNamespace]:
    """Separate a definite second refusal from proxy and server uncertainty."""

    def submit(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Model a single API response, not a retry."""
        assert uri == PROFILES
        if case == "timeout":
            raise requests.Timeout("PRIVATE-DEVICE")
        if case in ("empty", "proxy"):
            return SimpleNamespace(status_code=400 if case == "proxy" else 200, proxy_error=case == "proxy", data=None)
        if case in ("server", "limit"):
            return SimpleNamespace(status_code=500 if case == "server" else 429, proxy_error=False)
        if case == "second" and cloud.profiles:
            return SimpleNamespace(status_code=400, proxy_error=False)
        return cloud.create(uri, body)

    return submit


def verify_profile_history(tmp_path: Path, args: dict[str, object], first: str, second: str) -> None:
    """Use a new worker with an empty cloud inventory to prove local reservations survive."""
    restarted = Cloud(tmp_path)
    restarted.dual_routers()
    commands = SwitchCommands(restarted.staging)
    scope = {key: args[key] for key in ("msp", "source", "destination", "family")}
    for suffix, expected in enumerate((first, second), 1):
        result = exchange(commands, "result", **scope, name=f"lab-floor-{suffix}")
        assert result == {"ok": True, "status": expected}
    if first in ("created", "unknown"):
        assert exchange(commands, "profile_review", **args) == {"ok": False, "reason": "switch_reserved"}
    restarted.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["success", "collision", "late", "drift", "changed", "rejected", "uncertain", "wrong"])
def test_new_site_execution(tmp_path: Path, case: str) -> None:
    """Require two fresh IDs and a complete directory before a dependent site submission."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    if case == "collision":
        cloud.lab_sites[0]["name"] = "LAB-FLOOR"
    reply = exchange(commands, "site_review", **asdict(REQUEST))
    cloud.session.mist_post.assert_not_called()
    if case == "collision":
        assert reply == {"ok": False, "reason": "switch_unavailable"}
        return
    assert reply["reference"].startswith("site-") and "new site" in reply["warning"]
    if case == "late":
        cloud.lab_sites[0]["name"] = "lab-floor"
    cloud.session.mist_post.side_effect = site_response(cloud, case)
    args = {"reference": reply["reference"], "answer": " CONFIRM" if case == "wrong" else "CONFIRM"}
    result = exchange(commands, "apply", **args)
    assert exchange(commands, "apply", **args)["reason"] == "invalid_switch_review"
    expected = {"success": "created", "changed": "unknown", "drift": "blocked"}.get(case, "skipped")
    assert result["site"] == expected
    assert cloud.session.mist_post.call_count == {
        "success": 3,
        "changed": 3,
        "drift": 2,
        "uncertain": 1,
        "rejected": 2,
    }.get(case, 0)
    scope = asdict(REQUEST)
    del scope["allocation"]
    saved = exchange(SwitchCommands(Cloud(tmp_path).staging), "result", **{**scope, "family": "site"})
    assert saved == {"ok": True, "status": None if case == "wrong" else expected}


def site_response(cloud: Cloud, case: str) -> Callable[[str, dict[str, object]], SimpleNamespace]:
    """Keep the two server-issued template IDs distinct to expose swapped associations."""

    def respond(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Change a template before attachment or a site assignment after creation."""
        reply = pair_response(cloud, case)(uri, body)
        if uri == GATEWAYS:
            reply.data["id"] = str(UUID(int=111))
            if case == "drift":
                cloud.target[0]["networks"] = {}
        if uri == SITES and case == "changed":
            assert reply.data["id"] == NEW_SITE
            cloud.lab_sites[-1]["networktemplate_id"] = FLOOR
        return reply

    return respond


@pytest.mark.parametrize("case", [400, 403, 429, 500, "timeout", "duplicate", "owner", "name", "protected"])
def test_site_submission_outcomes(tmp_path: Path, case: int | str) -> None:
    """Do not retry an ambiguous association or discard either verified template on failure."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    review = exchange(commands, "site_review", **asdict(REQUEST))

    def submit(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Keep a lost response distinct from a definite refusal."""
        if uri != SITES:
            return site_response(cloud, "success")(uri, body)
        if isinstance(case, int):
            return SimpleNamespace(status_code=case, proxy_error=False, next=None, data={})
        reply = cloud.create(uri, body)
        if case == "timeout":
            raise TimeoutError("private-marker")
        if case == "protected":
            cloud.lab_settings["ntp_servers"] = ["192.0.2.15"]
        else:
            reply.data.update({"duplicate": {"id": EAST}, "owner": {"org_id": PROD}, "name": {"name": "other"}}[case])
        return reply

    cloud.session.mist_post.side_effect = submit
    reply = exchange(commands, "apply", reference=review["reference"], answer="CONFIRM")
    status = "failed" if case in (400, 403) else "unknown"
    assert reply == {"ok": True, "switch": "created", "gateway": "created", "site": status}
    assert cloud.session.mist_post.call_count == 3
    scope = {key: value for key, value in asdict(REQUEST).items() if key != "allocation"}
    restarted = SwitchCommands(Cloud(tmp_path).staging)
    for family, expected in (("switch", "created"), ("gateway", "created"), ("site", status)):
        assert exchange(restarted, "result", **{**scope, "family": family}) == {"ok": True, "status": expected}


@pytest.mark.parametrize("original,replacement", [("pair", "site"), ("site", "pair")])
def test_site_decision_scope(tmp_path: Path, original: str, replacement: str) -> None:
    """The action count belongs to the reviewed decision, not to a client-supplied prefix."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    reply = exchange(commands, original + "_review", **asdict(REQUEST))
    with pytest.raises(PreviewError, match="Cannot verify"):
        SwitchDisplay.parse(REQUEST, reply, paired=True, new_site=replacement == "site")
    forged = reply["reference"].replace(original, replacement)
    assert exchange(commands, "apply", reference=forged, answer="CONFIRM")["reason"] == "invalid_switch_review"
    with pytest.raises(ValueError):
        replace(REQUEST, family="site")
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("results", [("unknown", "created", "skipped"), ("created", "failed", "created")])
def test_invalid_site_sequence(results: tuple[str, str, str]) -> None:
    """Never claim a dependent action succeeded or was skipped on contradictory evidence."""
    outcome = SwitchOutcome.site({"ok": True, **dict(zip(("switch", "gateway", "site"), results, strict=True))})
    assert not outcome.successful and outcome.text == SwitchOutcome.UNKNOWN + " Check all three saved results."


@pytest.mark.parametrize(
    "case,switch,gateway",
    [
        ("success", "created", "created"),
        ("rejected", "failed", "created"),
        ("uncertain", "unknown", "skipped"),
        ("late", "created", "blocked"),
        ("drift", "blocked", "skipped"),
        ("wrong", "blocked", "skipped"),
    ],
)
def test_pair_execution(tmp_path: Path, case: str, switch: str, gateway: str) -> None:
    """Use one approval and two independent reservations. Refuse stale evidence before each POST."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    reply = exchange(commands, "pair_review", **asdict(REQUEST))
    assert reply["ok"] is True and reply["reference"].startswith("pair-")
    assert json.loads(reply["review"]["body"]) == TRANSLATED
    assert json.loads(reply["gateway"]["body"]) == EDGE_BODY
    cloud.session.mist_post.assert_not_called()
    if case == "drift":
        cloud.gateway["router_id"] = "10.0.0.4"
    cloud.session.mist_post.side_effect = pair_response(cloud, case)
    args = {"reference": reply["reference"], "answer": "confirm" if case == "wrong" else "CONFIRM"}
    assert exchange(commands, "apply", **args) == {"ok": True, "switch": switch, "gateway": gateway}
    assert exchange(commands, "apply", **args)["reason"] == "invalid_switch_review"
    submitted = [call.kwargs["uri"] for call in cloud.session.mist_post.call_args_list]
    expected = [] if switch == "blocked" else [DESTINATION]
    assert submitted == (expected + [GATEWAYS] if gateway == "created" else expected)
    restarted = Cloud(tmp_path).staging
    assert restarted.result(REQUEST) == (None if case == "wrong" else switch)
    assert restarted.result(replace(REQUEST, family="gateway")) == (None if case == "wrong" else gateway)


@pytest.mark.parametrize("failure", ["activate", "result"])
def test_pair_storage_interruption(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    """A storage interruption must not cause the immediate report to contradict the saved action."""
    cloud = Cloud(tmp_path)
    pair = cloud.staging.prepare_pair(REQUEST)
    with monkeypatch.context() as local:
        local.setattr(SwitchHistory, failure, Mock(side_effect=OSError("private")))
        reply = cloud.staging.apply_pair(pair, "CONFIRM")
    restarted = Cloud(tmp_path).staging
    expected = "created" if failure == "activate" else "unknown"
    assert restarted.result(REQUEST) == expected
    assert restarted.result(pair.gateway.request) == "skipped"
    assert reply == {"switch": expected, "gateway": "skipped"}
    outcome = SwitchOutcome.paired({"ok": True, **reply})
    assert "Gateway: Skipped" in outcome.text and outcome.successful is False
    assert cloud.session.mist_post.call_count == int(failure == "activate")


def test_pair_storage_failure_rolls_back_both_actions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A duplicate attempt ID makes the second insert fail after the first action reaches SQLite."""
    cloud = Cloud(tmp_path)
    pair = cloud.staging.prepare_pair(REQUEST)
    monkeypatch.setattr("src.mist.access.auth.operator.worker.campus.staging.history.uuid4", lambda: UUID(int=1))
    assert cloud.staging.apply_pair(pair, "CONFIRM") == {"switch": "blocked", "gateway": "skipped"}
    assert cloud.staging.result(REQUEST) is None
    assert cloud.staging.result(pair.gateway.request) is None
    cloud.session.mist_post.assert_not_called()


def test_interrupted_pair_keeps_both_actions(tmp_path: Path) -> None:
    """A killed worker cannot record the deferred gateway after the switch request."""
    cloud = Cloud(tmp_path)
    pair = cloud.staging.prepare_pair(REQUEST)
    cloud.session.mist_post.side_effect = KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        cloud.staging.apply_pair(pair, "CONFIRM")
    restarted = Cloud(tmp_path)
    assert restarted.staging.result(REQUEST) == "unknown"
    assert restarted.staging.result(pair.gateway.request) == "skipped"
    assert SwitchHistory(tmp_path, OTHER).result(pair.gateway.request) is None
    assert restarted.staging.prepare(pair.gateway.request).request == pair.gateway.request
    restarted.session.mist_post.assert_not_called()


def pair_response(cloud: Cloud, case: str) -> Callable[[str, dict[str, object]], SimpleNamespace]:
    """Change the second action only after the switch submission."""

    def respond(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Simulate only the selected change at the transport boundary."""
        if uri == DESTINATION and case in {"rejected", "uncertain"}:
            return SimpleNamespace(status_code=400 if case == "rejected" else 500, proxy_error=False)
        response = cloud.create(uri, body)
        if uri == DESTINATION and case == "late":
            cloud.gateway["router_id"] = "10.0.0.4"
        if uri == DESTINATION and case == "between":
            cloud.lab_services[2]["id"] = cloud.derived_services[EAST][2]["id"] = USER
        return response

    return respond


@pytest.mark.parametrize("sources", ["auto", "10.0.0.0/24,10.1.0.0/24"])
def test_pair_requires_one_allocation(tmp_path: Path, sources: str) -> None:
    """Share an exact subnet once and keep the additional switch network in both address maps."""
    cloud = Cloud(tmp_path)
    cloud.detail["networks"]["voice"] = {"vlan_id": 50, "subnet": "10.1.0.0/24"}
    commands = SwitchCommands(cloud.staging)
    request = replace(REQUEST, allocation=replace(POOL, sources=sources))
    reply = exchange(commands, "pair_review", **asdict(request))
    assert reply["ok"] is True
    display = SwitchDisplay.parse(request, reply, paired=True)
    assert display.gateway is not None and json.loads(display.gateway.body) == EDGE_BODY
    assert json.loads(display.review.body)["networks"]["voice"]["subnet"] == "172.20.2.0/24"
    assert (
        reply["review"]["prefixes"]
        == reply["gateway"]["prefixes"]
        == [
            ["10.0.0.0/24", "172.20.1.0/24"],
            ["10.1.0.0/24", "172.20.2.0/24"],
        ]
    )
    cloud.session.mist_post.assert_not_called()


def test_automatic_pair_gateway_only_subnet(tmp_path: Path) -> None:
    """The other family's extra prefix must survive a complete preflight and both submissions."""
    cloud = Cloud(tmp_path)
    cloud.gateway["networks"].append({"name": "extra", "subnet": "10.1.0.0/25", "gateway": "10.1.0.9"})
    request = replace(REQUEST, allocation=replace(POOL, sources="auto"))
    commands = SwitchCommands(cloud.staging)
    reply = exchange(commands, "pair_review", **asdict(request))
    assert reply["ok"] is True
    display = SwitchDisplay.parse(request, reply, paired=True)
    assert display.gateway is not None
    assert json.loads(display.gateway.body)["networks"][1]["gateway"] == "172.20.2.9"
    result = exchange(commands, "apply", reference=display.reference, answer="CONFIRM")
    assert result == {"ok": True, "switch": "created", "gateway": "created"}
    assert [call.kwargs["uri"] for call in cloud.session.mist_post.call_args_list] == [DESTINATION, GATEWAYS]


@pytest.mark.parametrize("extra", ["10.0.0.0/24", "10.0.0.128/25", "10.1.0.0/22"])
def test_automatic_pair_rejects_ambiguous_or_exhausted_map(tmp_path: Path, extra: str) -> None:
    """Do not hide a duplicate within one family, a partial overlap, or an exhausted pool."""
    cloud = Cloud(tmp_path)
    cloud.gateway["networks"].append({"name": "other", "subnet": extra})
    request = replace(REQUEST, allocation=replace(POOL, sources="auto"))
    reply = exchange(SwitchCommands(cloud.staging), "pair_review", **asdict(request))
    assert reply == {"ok": False, "reason": "switch_unavailable"}
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["created", "blocked", "unknown"])
def test_gateway_tenant_read_back(tmp_path: Path, case: str) -> None:
    """Detect a changed match order on either side of the single submission."""
    cloud = Cloud(tmp_path)
    addresses = ["10.0.0.9", "2001:db8:1::12", "10.0.0.64/26", "2001:db8:1::100/120"]
    network = cloud.gateway["networks"][0]
    network.update(subnet6="2001:db8:1::/64", tenants={"printers": {"addresses": addresses}})
    inputs = Allocation("auto", "172.20.0.0/22,fd00::/62", "172.20.0.0/24,fd00::/64")
    request = replace(REQUEST, family="gateway", allocation=inputs)
    review = cloud.staging.prepare(request)
    body = json.loads(review.body)
    expected = ["172.20.1.9", "fd00:0:0:1::12", "172.20.1.64/26", "fd00:0:0:1::100/120"]
    assert body["networks"][0]["tenants"] == {"printers": {"addresses": expected}}

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Keep the submitted request independent of the returned settings."""
        reply = cloud.read(uri, query)
        if case == "unknown" and uri == f"{GATEWAYS}/{NEW}":
            altered = {**body["networks"][0], "tenants": {"printers": {"addresses": expected[::-1]}}}
            reply.data = {**reply.data, "networks": [altered]}
        return reply

    if case == "blocked":
        addresses.reverse()
    cloud.session.mist_get.side_effect = read
    assert cloud.staging.apply(review, "CONFIRM") == case
    assert Cloud(tmp_path).staging.result(request) == case
    if case == "blocked":
        cloud.session.mist_post.assert_not_called()
    else:
        cloud.session.mist_post.assert_called_once_with(uri=GATEWAYS, body=body)


@pytest.mark.parametrize("case", ["created", "blocked", "unknown"])
def test_gateway_relay_read_back(tmp_path: Path, case: str) -> None:
    """Check both translated server lists and reject changed source or destination order."""
    cloud = Cloud(tmp_path)
    cloud.gateway["networks"][0]["subnet6"] = "2001:db8:1::/64"
    relay = {"type": "relay", "type6": "relay", "servers": ["10.0.0.8", "10.0.0.7"], "server_id_override": False}
    cloud.gateway["dhcpd_config"] = {"enabled": True, "users": {**relay, "serversv6": ["2001:db8:1::7"]}}
    inputs = Allocation("auto", "172.20.0.0/22,fd00::/62", "172.20.0.0/24,fd00::/64")
    request = replace(REQUEST, family="gateway", allocation=inputs)
    review = cloud.staging.prepare(request)
    expected = {**relay, "servers": ["172.20.1.8", "172.20.1.7"], "serversv6": ["fd00:0:0:1::7"]}
    assert json.loads(review.body)["dhcpd_config"] == {"enabled": True, "users": expected}

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Change only the independent response, not the body the worker sent."""
        reply = cloud.read(uri, query)
        if case == "unknown" and uri == f"{GATEWAYS}/{NEW}":
            altered = {**expected, "servers": list(reversed(expected["servers"]))}
            reply.data = {**reply.data, "dhcpd_config": {"enabled": True, "users": altered}}
        return reply

    if case == "blocked":
        relay["servers"].reverse()
    cloud.session.mist_get.side_effect = read
    assert cloud.staging.apply(review, "CONFIRM") == case
    assert Cloud(tmp_path).staging.result(request) == case
    if case == "blocked":
        cloud.session.mist_post.assert_not_called()
    else:
        cloud.session.mist_post.assert_called_once_with(uri=GATEWAYS, body=json.loads(review.body))


@pytest.mark.parametrize("location", ["template", "device"])
def test_lab_gateway_relay(tmp_path: Path, location: str) -> None:
    """Exclude both upstream hosts and check changes outside the requested pool."""
    cloud = Cloud(tmp_path)
    relay = {"type": "relay", "type6": "relay", "servers": ["172.20.1.7"], "serversv6": ["fd00::7"]}
    settings = {"dhcpd_config": {"enabled": True, "transit": relay}}
    if location == "device":
        cloud.devices[EAST].append({"id": FLOOR, "site_id": EAST, "type": "gateway", **settings})
    else:
        local = {"name": "transit", "subnet": "192.0.2.0/24", "subnet6": "fd01::/64"}
        cloud.lab_gateways.append({"id": FLOOR, "org_id": LAB})
        cloud.gateways.append({"id": FLOOR, "org_id": LAB, "name": "edge", "networks": [local], **settings})
    review = cloud.staging.prepare(REQUEST)
    assert review.exclusions == ("172.20.1.7/32",)
    assert review.prefixes == ((POOL.sources, "172.20.2.0/24"),)
    relay["serversv6"] = ["fd00::8"]
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("drift", [False, True])
def test_dual_stack_pair(tmp_path: Path, drift: bool) -> None:
    """Use both organization subnets, check the independent map, and recheck IPv6 before the first POST."""
    cloud = Cloud(tmp_path)
    cloud.detail["networks"]["users"]["subnet6"] = "2001:db8:1::/64"
    cloud.gateway["dns_servers"] = ["2001:db8:1::53", "10.0.0.53"]
    users = {"vlan_id": 40, "subnet": "172.20.2.0/24", "subnet6": "fd00:0:0:2::/64"}
    cloud.expected_switch = {**TRANSLATED, "networks": {"users": users}}
    subnet = {"subnet": "172.20.1.0/24", "subnet6": "fd00:0:0:1::/64"}
    cloud.networks.append({"org_id": LAB, "id": WEST, "name": "lab", **subnet})
    request = replace(REQUEST, allocation=Allocation("auto", "fd00::/62,172.20.0.0/22", "172.20.0.0/24,fd00::/64"))
    commands = SwitchCommands(cloud.staging)
    reply = exchange(commands, "pair_review", **asdict(request))
    display = SwitchDisplay.parse(request, reply, paired=True)
    assert display.review.exclusions == ("172.20.1.0/24", "fd00:0:0:1::/64")
    assert json.loads(reply["gateway"]["body"])["dns_servers"] == ["fd00:0:0:2::53", "172.20.2.53"]
    reply["review"]["exclusions"].pop()
    with pytest.raises(ValueError, match="Cannot verify"):
        SwitchDisplay.parse(request, reply, paired=True)
    if drift:
        cloud.lab_settings["ntp_servers"] = ["fd00:0:0:2::123"]
    result = exchange(commands, "apply", reference=display.reference, answer="CONFIRM")
    assert result["switch"] == ("blocked" if drift else "created")
    assert result["gateway"] == ("skipped" if drift else "created")
    assert cloud.session.mist_post.call_count == (0 if drift else 2)


def test_automatic_pair_rechecks_both_sources(tmp_path: Path) -> None:
    """Reject a plausible map with a missing claim and a source change after review."""
    cloud = Cloud(tmp_path)
    cloud.gateway["networks"].append({"name": "larger", "subnet": "10.1.0.0/23"})
    request = replace(REQUEST, allocation=replace(POOL, sources="auto"))
    commands = SwitchCommands(cloud.staging)
    reply = exchange(commands, "pair_review", **asdict(request))
    review = SwitchDisplay.parse(request, reply, paired=True)
    assert review.review.prefixes == (("10.1.0.0/23", "172.20.2.0/23"), ("10.0.0.0/24", "172.20.1.0/24"))
    body = json.loads(reply["gateway"]["body"])
    body["networks"].pop()
    reply["gateway"]["body"] = json.dumps(body, sort_keys=True)
    with pytest.raises(ValueError, match="Cannot verify"):
        SwitchDisplay.parse(request, reply, paired=True)
    cloud.gateway["networks"].pop()
    result = exchange(commands, "apply", reference=review.reference, answer="CONFIRM")
    assert result == {"ok": True, "switch": "blocked", "gateway": "skipped"}
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["missing", "reference", "owner", "request", "body", "exclusions"])
def test_pair_rejects_inconsistent_reply(tmp_path: Path, case: str) -> None:
    """Never issue a decision for a partial reply, a changed map, or a different gateway."""
    cloud = Cloud(tmp_path)
    reply = exchange(SwitchCommands(cloud.staging), "pair_review", **asdict(REQUEST))
    if case == "missing":
        del reply["gateway"]
    elif case == "reference":
        reply["reference"] = reply["reference"].removeprefix("pair-")
    elif case == "owner":
        reply["gateway"]["destination"] = ["Other", "East"]
    elif case == "request":
        reply["gateway"]["request"]["name"] = "lab-replaced"
    elif case == "body":
        reply["gateway"]["body"] = reply["review"]["body"]
    else:
        reply["gateway"]["exclusions"] = ["172.20.3.0/24"]
    with pytest.raises(ValueError, match="Cannot verify") as error:
        SwitchDisplay.parse(REQUEST, reply, paired=True)
    assert error.value.__context__ is None
    cloud.session.mist_post.assert_not_called()


def test_pair_cannot_split_or_extend_approval(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Do not let one family reuse an approval or start a new deadline for the second action."""
    cloud = Cloud(tmp_path)
    pair = cloud.staging.prepare_pair(REQUEST)
    assert cloud.staging.apply(pair.switch, "CONFIRM") == "blocked"
    assert cloud.staging.apply_pair(pair, "CONFIRM") == {"switch": "blocked", "gateway": "skipped"}
    clock = Mock(return_value=1.0)
    monkeypatch.setattr("src.mist.access.auth.operator.worker.campus.staging.monotonic", clock)
    fresh = cloud.staging.prepare_pair(REQUEST)

    def expire(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Simulate a slow switch verification at the review deadline."""
        clock.return_value = 301.0
        return cloud.create(uri, body)

    cloud.session.mist_post.side_effect = expire
    assert cloud.staging.apply_pair(fresh, "CONFIRM") == {"switch": "created", "gateway": "blocked"}
    cloud.session.mist_post.assert_called_once_with(uri=DESTINATION, body=TRANSLATED)


@pytest.mark.parametrize("answer", ["CONFIRM", "confirm", " CONFIRM", "CONFIRM ", "", "CONFIRM\t"])
def test_display_and_decision(
    answer: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify the displayed evidence and pass only a final decision to the worker."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    reply = exchange(commands, "review", **asdict(REQUEST))
    display = SwitchDisplay.parse(REQUEST, reply)
    stream = Mock()
    stream.readline.return_value = answer + "\n"
    monkeypatch.setattr(sys, "stdin", stream)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    decision = display.terminal()
    text = capsys.readouterr().out
    assert all(value in text for value in (MSP, PROD, LAB, WEST, EAST, FLOOR, REQUEST.name, POOL.protected, POOL.pool))
    assert all(value in text for value in ("Production", "West", "Test", "East", reply["warning"], "172.20.1.0/24"))
    assert reply["reference"] not in text and reply["review"]["body"] in text
    assert set(decision["args"]) == ({"reference", "answer"} if answer == "CONFIRM" else {"reference"})
    expected = "created" if answer == "CONFIRM" else "canceled"
    assert commands.run(decision) == {"ok": True, "status": expected}
    assert commands.run(decision) == {"ok": False, "reason": "invalid_switch_review"}
    assert cloud.session.mist_post.call_count == int(answer == "CONFIRM")


@pytest.mark.parametrize(
    "field,value",
    [
        ("request", asdict(replace(REQUEST, name="lab-other"))),
        ("source", ["Production", "West\nDestination: Lab"]),
        ("destination", ["Lab"]),
        ("source_template", ["not-an-id", "name"]),
        ("source_template", {"identity": ["not-an-id", "name"], "usage": [1, 0], "derived_only": False}),
        ("source_template", {"identity": [FLOOR, "floor"], "usage": [1, 0], "derived_only": False, "private": "x"}),
        ("source_template", {"identity": [FLOOR, "floor"], "usage": [True, 0], "derived_only": False}),
        ("source_template", {"identity": [FLOOR, "floor"], "usage": [1, 0], "derived_only": 1}),
        ("source_template", {"identity": [FLOOR, "floor"], "usage": [0, 0], "derived_only": False}),
        ("source_template", {"identity": [FLOOR, "floor"], "usage": [1, 1999], "derived_only": True}),
        ("prefixes", [[POOL.sources, POOL.protected]]),
        ("exclusions", None),
        ("exclusions", ["192.0.2.0/24"]),
        ("exclusions", ["172.20.1.0/24"]),
        ("exclusions", ["172.20.1.0/24,172.20.2.0/24"]),
        ("body", None),
        ("body", json.dumps({**TRANSLATED, "name": "lab-other"}, sort_keys=True)),
        ("body", json.dumps({**TRANSLATED, "password": "private-marker"}, sort_keys=True)),
        ("body", json.dumps(TRANSLATED, sort_keys=True).replace("172.20.1.0", "172.20.0.0")),
        ("body", '{"name":"hidden", ' + json.dumps(TRANSLATED)[1:]),
        ("original", "private-marker"),
    ],
)
def test_invalid_display(field: str, value: object, tmp_path: Path) -> None:
    """Withhold altered scopes, address evidence, unsafe settings, and private fields."""
    cloud = Cloud(tmp_path)
    reply = exchange(SwitchCommands(cloud.staging), "review", **asdict(REQUEST))
    reply["review"][field] = value
    with pytest.raises(ValueError, match="Cannot verify the switch review") as failure:
        SwitchDisplay.parse(REQUEST, reply)
    assert failure.value.__context__ is None
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("field,value", [("ok", 1), ("warning", ""), ("reference", "a" * 63), ("extra", "hidden")])
def test_reject_partial_review_envelope(field: str, value: object, tmp_path: Path) -> None:
    """Only the original risk warning and a complete reference can support a decision."""
    cloud = Cloud(tmp_path)
    reply = exchange(SwitchCommands(cloud.staging), "review", **asdict(REQUEST))
    reply[field] = value
    with pytest.raises(ValueError, match="Cannot verify the switch review"):
        SwitchDisplay.parse(REQUEST, reply)
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize(
    "fields",
    [
        {"ok": 0},
        {"ok": 0, "reason": "switch_reserved"},
        {"reason": ["source_commands"]},
        {"reason": "private-marker"},
        {"reason": "destination_gateway_name"},
        {"reason": "source_gateway_relay"},
        {"reason": "source_policy_services"},
        {"extra": "private-marker"},
    ],
)
def test_untrusted_refusal(fields: dict[str, object]) -> None:
    """Never display a malformed diagnostic or treat a failed apply as a refused review."""
    reply = {"ok": False, "reason": "source_commands", **fields}
    service = Mock()
    service.status.return_value = {"signed_in": True, "msp_operator": True}
    service.run_campus.return_value = reply
    with pytest.raises(PreviewError, match="Cannot verify the switch review") as error:
        SwitchFlow(service, "session").inspect(REQUEST)
    assert "private-marker" not in str(error.value)
    assert SwitchOutcome.describe("apply", reply).text == SwitchOutcome.UNKNOWN


@pytest.mark.parametrize("paired", [False, True])
@pytest.mark.parametrize(
    ("reason", "text"),
    [
        ("source_policy_services", "cannot verify service groups"),
        ("source_policy_tenants", "cannot verify user tenants"),
        ("source_policy_override", "cannot verify override precedence"),
    ],
)
def test_policy_refusal_guidance(tmp_path: Path, paired: bool, reason: str, text: str) -> None:
    """Show local guidance for a gateway or paired review. A switch review cannot produce the code."""
    source = policy_request(Cloud(tmp_path))
    request = source
    if paired:
        fields = (source.allocation, source.service_digest, (OTHER,), (FLOOR,))
        request = PolicyPairRequest(MSP, SOURCE, TARGET, REQUEST.name, *fields, family="switch")
    service = Mock()
    service.status.return_value = {"signed_in": True, "msp_operator": True}
    service.run_campus.return_value = {"ok": False, "reason": reason}
    with pytest.raises(PreviewError, match=text):
        SwitchFlow(service, "session").inspect(request, paired=paired)
    with pytest.raises(PreviewError, match="Cannot verify the switch review"):
        SwitchFlow(service, "session").inspect(REQUEST)


def test_worker_review_and_recovery(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Only the worker keeps the original template and its neighboring inventory."""
    caplog.set_level(logging.DEBUG)
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    args = asdict(REQUEST)
    reply = exchange(commands, "review", **args)
    assert set(reply) == {"ok", "reference", "review", "warning"} and reply["ok"] is True
    review = reply["review"]
    assert set(review) == {"request", "source", "destination", "source_template", "prefixes", "body", "exclusions"}
    assert review["request"] == args
    assert review["source_template"] == {"identity": [FLOOR, "floor"], "usage": [1, 0], "derived_only": False}
    assert review["source"] == ["Production", "West"] and review["destination"] == ["Test", "East"]
    assert json.loads(review["body"]) == TRANSLATED and "unattached" in reply["warning"]
    cloud.session.mist_post.assert_not_called()
    approval = {"reference": reply["reference"], "answer": "CONFIRM"}
    assert exchange(commands, "apply", **approval) == {"ok": True, "status": "created"}
    assert exchange(commands, "apply", **approval) == {"ok": False, "reason": "invalid_switch_review"}
    cloud.session.mist_post.assert_called_once_with(uri=DESTINATION, body=TRANSLATED)
    del args["allocation"]
    restarted = SwitchCommands(Cloud(tmp_path).staging)
    assert exchange(restarted, "result", **args) == {"ok": True, "status": "created"}
    assert reply["reference"] not in caplog.text


@pytest.mark.parametrize("change", ["replace", "cancel", "foreign", "extra", "spaces", "lower", "revoked"])
def test_single_use_worker_reference(change: str, tmp_path: Path) -> None:
    """A copied, canceled, replaced, or altered approval cannot submit the original review."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    reference = exchange(commands, "review", **asdict(REQUEST))["reference"]
    approval = {"reference": reference, "answer": "CONFIRM"}
    if change == "replace":
        assert exchange(commands, "review", **asdict(REQUEST))["reference"] != reference
    elif change == "cancel":
        assert exchange(commands, "cancel", reference=reference) == {"ok": True, "status": "canceled"}
    elif change == "foreign":
        commands = SwitchCommands(cloud.staging)
    elif change == "extra":
        assert exchange(commands, "apply", **approval, body=TRANSLATED)["ok"] is False
    elif change == "revoked":
        cloud.grant["role"] = "read"
        assert exchange(commands, "apply", **approval) == {"ok": True, "status": "blocked"}
    else:
        answer = " CONFIRM" if change == "spaces" else "confirm"
        assert exchange(commands, "apply", reference=reference, answer=answer) == {"ok": True, "status": "blocked"}
    assert exchange(commands, "apply", **approval) == {"ok": False, "reason": "invalid_switch_review"}
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("change", ["path", "identity", "site", "body", "pool", "operation", "empty", "none", "family"])
def test_invalid_wire_scope_precedes_discovery(change: str, tmp_path: Path) -> None:
    """Do not forward caller-controlled paths, owners, settings, or malformed scopes."""
    cloud = Cloud(tmp_path)
    args = asdict(REQUEST)
    message = {"op": "campus_switch", "name": "review", "args": args}
    if change == "operation":
        message["op"] = "read"
    elif change == "site":
        args["source"]["id"] = FLOOR
    elif change == "pool":
        args["allocation"]["unexpected"] = True
    elif change in ("empty", "none"):
        args["allocation"] = {} if change == "empty" else None
    else:
        args[change] = "private"
    assert SwitchCommands(cloud.staging).run(message) == {"ok": False, "reason": "invalid_switch_request"}
    assert cloud.paths == []
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize(
    "change",
    [
        {"networks": None},
        {"fabric_plan": True},
        {"router_plan": {}},
        {"router_plan": {"first": FLOOR, "second": OTHER, "fingerprint": "A" * 64}},
        {"router_plan": {"first": FLOOR, "second": FLOOR, "fingerprint": "a" * 64}},
        {"router_plan": {"first": "private", "second": OTHER, "fingerprint": "a" * 64}},
        {"switches": [FLOOR, FLOOR]},
        {"switches": [None]},
        {"switches": [FLOOR] * 201},
        {"path": "private"},
        {"auto": True},
        {},
    ],
    ids=[
        "null",
        "type",
        "partial",
        "uppercase",
        "same",
        "invalid",
        "duplicate",
        "not-id",
        "excess",
        "extra",
        "auto",
        "stale",
    ],
)
def test_selected_source_contract(tmp_path: Path, change: dict[str, object], caplog: pytest.LogCaptureFixture) -> None:
    """Malformed evidence cannot start discovery. Valid but stale evidence cannot produce an approval."""
    cloud = Cloud(tmp_path)
    args = asdict(REQUEST)
    digest = "a" * 64
    evidence = {"devices": digest, "networks": digest, "fabric_plan": digest, "router_plan": None, "switches": []}
    if "auto" in change:
        args["allocation"]["sources"] = "auto"
    else:
        evidence.update(change)
    args["allocation"]["evidence"] = evidence
    reply = exchange(SwitchCommands(cloud.staging), "review", **args)
    reason = "invalid_switch_request" if change else "switch_unavailable"
    assert reply == {"ok": False, "reason": reason}
    assert bool(cloud.paths) == (not change)
    assert digest not in caplog.text and "private" not in caplog.text
    cloud.session.mist_post.assert_not_called()


def test_closed_review_rejects_all_commands(tmp_path: Path) -> None:
    """An ended login must not retain a usable reference or allow new discovery."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    reference = exchange(commands, "review", **asdict(REQUEST))["reference"]
    commands.close()
    cloud.paths.clear()
    closed = {"ok": False, "reason": "worker_closed"}
    assert exchange(commands, "apply", reference=reference, answer="CONFIRM") == closed
    assert exchange(commands, "review", **asdict(REQUEST)) == closed
    assert cloud.paths == []
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("answer", [None, False, {}, "X" * 129])
def test_malformed_answer_consumes_reference(tmp_path: Path, answer: object) -> None:
    """A malformed answer is not an implicit cancellation or permission to try again."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    reference = exchange(commands, "review", **asdict(REQUEST))["reference"]
    refusal = exchange(commands, "apply", reference=reference, answer=answer)
    assert refusal == {"ok": False, "reason": "invalid_switch_request"}
    assert exchange(commands, "apply", reference=reference, answer="CONFIRM")["reason"] == "invalid_switch_review"
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize(
    "reply",
    [
        {"ok": True, "status": "skipped", "observation": "matching"},
        {"ok": True, "status": "created", "observation": "matching"},
        {"ok": True, "status": "unknown", "observation": "private-marker"},
        {"ok": 1, "status": "unknown", "observation": "matching"},
        {"ok": True, "status": "unknown"},
    ],
)
def test_reject_unverified_saved_switch_result(reply: dict[str, object]) -> None:
    """A damaged worker response must not invite a second submission."""
    with pytest.raises(PreviewError, match="Do not submit again") as caught:
        SavedTemplate.describe(REQUEST, reply)
    assert "private-marker" not in str(caught.value)


def test_legacy_unknown_reservation(tmp_path: Path) -> None:
    """An earlier database has no settings fingerprint. Keep its reservation and require inspection."""
    cloud = Cloud(tmp_path)
    cloud.session.mist_post.side_effect = TimeoutError("private")
    assert cloud.staging.apply(cloud.staging.prepare(REQUEST), "CONFIRM") == "unknown"
    database = tmp_path / "operator_exports" / ".campus" / "results.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE review_evidence")
    connection.close()
    restarted = Cloud(tmp_path)
    scope = asdict(REQUEST)
    del scope["allocation"]
    reply = exchange(SwitchCommands(restarted.staging), "result", **scope)
    assert reply == {"ok": True, "status": "unknown", "observation": "unavailable"}
    assert DESTINATION not in restarted.paths
    with pytest.raises(ValueError, match="uncertain"):
        restarted.staging.prepare(REQUEST)
    restarted.session.mist_post.assert_not_called()


def test_uncertain_result_and_revoked_access(tmp_path: Path) -> None:
    """Keep the result private when the operator loses the MSP grant after an ambiguous POST."""
    cloud = Cloud(tmp_path)
    commands = SwitchCommands(cloud.staging)
    scope = asdict(REQUEST)
    del scope["allocation"]
    assert exchange(commands, "result", **scope) == {"ok": True, "status": None}
    reference = exchange(commands, "review", **asdict(REQUEST))["reference"]
    cloud.session.mist_post.side_effect = requests.Timeout("private")
    assert exchange(commands, "apply", reference=reference, answer="CONFIRM") == {"ok": True, "status": "unknown"}
    assert exchange(commands, "review", **asdict(REQUEST)) == {"ok": False, "reason": "switch_reserved"}
    assert exchange(commands, "result", **scope) == {"ok": True, "status": "unknown", "observation": "absent"}
    cloud.grant["role"] = "read"
    assert exchange(commands, "result", **scope) == {"ok": False, "reason": "switch_unavailable"}
    cloud.session.mist_post.assert_called_once_with(uri=DESTINATION, body=TRANSLATED)


@pytest.mark.parametrize("family", ["switch", "gateway"])
@pytest.mark.parametrize("case", ["matching", "different", "ambiguous", "revoked"])
def test_unknown_observation(tmp_path: Path, family: str, case: str, caplog: pytest.LogCaptureFixture) -> None:
    """Even an exact match does not prove who created the template or permit another submission."""
    cloud = Cloud(tmp_path)
    request = replace(REQUEST, family=family)
    review = cloud.staging.prepare(request)
    cloud.session.mist_post.side_effect = TimeoutError("private")
    assert cloud.staging.apply(review, "CONFIRM") == "unknown"
    restarted = Cloud(tmp_path)
    target = restarted.target if family == "switch" else restarted.gateways
    target.append({"org_id": LAB, "id": NEW, **json.loads(review.body)})
    change_observation(restarted, target, case)
    scope = asdict(request)
    del scope["allocation"]
    reply = exchange(SwitchCommands(restarted.staging), "result", **scope)
    if case == "revoked":
        assert reply == {"ok": False, "reason": "switch_unavailable"}
    else:
        observation = "unavailable" if case == "ambiguous" else case
        assert reply == {"ok": True, "status": "unknown", "observation": observation}
        message = SavedTemplate.describe(request, reply)
        assert "Do not submit again" in message and "Created and verified" not in message
    assert "private-marker" not in caplog.text and "172.20." not in caplog.text
    with pytest.raises(ValueError, match="uncertain"):
        Cloud(tmp_path).staging.prepare(request)
    restarted.session.mist_post.assert_not_called()


def change_observation(cloud: Cloud, target: list[dict[str, object]], case: str) -> None:
    """Simulate ambiguity, changed settings, or loss of authority on the last detail read."""
    if case == "different":
        target[0]["extra"] = "private-marker"
    if case == "ambiguous":
        target.append({"org_id": LAB, "id": OTHER, "name": "LAB-FLOOR"})
    if case == "revoked":

        def revoke(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
            """Preserve the actual detail reply while the next identity read loses access."""
            response = cloud.read(uri, query)
            if uri.endswith(f"/{NEW}"):
                cloud.grant["role"] = "read"
            return response

        cloud.session.mist_get.side_effect = revoke


@pytest.fixture
def inherited(tmp_path: Path) -> Cloud:
    """Use a lab switch template with a transit subnet absent from the organization networks."""
    cloud = Cloud(tmp_path)
    networks = {"transit": {"vlan_id": 10, "subnet": "172.20.1.0/24", "gateway": "172.20.1.1"}}
    cloud.lab_derived.append({"id": OTHER, "org_id": LAB})
    cloud.target.append({"id": OTHER, "org_id": LAB, "name": "private", "networks": networks})
    return cloud


def test_inherited_snooping_change(inherited: Cloud) -> None:
    """Detect a lab control change even when it does not change the protected subnet."""
    controls = {"enabled": False, "all_networks": False, "networks": ["transit"]}
    inherited.target[0]["dhcp_snooping"] = controls
    review = inherited.staging.prepare(REQUEST)
    assert "transit" not in json.dumps(asdict(review))
    controls["enabled"] = True
    assert inherited.staging.apply(review, "CONFIRM") == "blocked"
    inherited.session.mist_post.assert_not_called()


def test_inherited_port_profile_change(inherited: Cloud) -> None:
    """A lab profile change invalidates approval even when its subnet stays the same."""
    profile = {"mode": "trunk", "networks": ["transit"], "port_network": "transit"}
    inherited.target[0]["port_usages"] = {"private-link": profile}
    review = inherited.staging.prepare(REQUEST)
    assert review.exclusions == ("172.20.1.0/24",)
    assert "private-link" not in json.dumps(asdict(review))
    profile["disabled"] = True
    assert inherited.staging.apply(review, "CONFIRM") == "blocked"
    inherited.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["unresolved", "disagreement", "gateway"])
def test_invalid_inherited_profile(inherited: Cloud, case: str) -> None:
    """Reject unresolved VLANs, inconsistent derivation, and switch settings on a gateway."""
    profiles = {"desk": {"mode": "access", "port_network": "users" if case == "unresolved" else "transit"}}
    inherited.target[0]["port_usages"] = profiles
    if case == "disagreement":
        inherited.lab_derived[0]["port_usages"] = {}
    if case == "gateway":
        assigned = {"id": FLOOR, "org_id": LAB}
        inherited.lab_gateways.append(assigned)
        inherited.gateways.append({**assigned, "name": "edge", "port_usages": {}})
    reply = exchange(SwitchCommands(inherited.staging), "review", **asdict(REQUEST))
    assert reply == {"ok": False, "reason": "switch_unavailable"}
    inherited.session.mist_post.assert_not_called()


@pytest.mark.parametrize("direct", [True, False])
def test_lab_template_protection(inherited: Cloud, direct: bool) -> None:
    """Protect both kinds of assignment and combine them with the existing network exclusions."""
    if direct:
        inherited.lab_site["networktemplate_id"] = OTHER
    else:
        inherited.target[0]["port_usages"] = {}
    inherited.networks.append({"org_id": LAB, "id": WEST, "name": "lab", "subnet": "172.20.2.0/24"})
    expected = {"name": "lab-floor", "networks": {"users": {"vlan_id": 40, "subnet": "172.20.3.0/24"}}}

    def create(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Persist the exact new object without replacing the existing lab template."""
        assert uri == inherited.paths[-1] == DESTINATION and body == expected
        inherited.target.append({"id": NEW, "org_id": LAB, **body})
        return SimpleNamespace(status_code=200, proxy_error=False, data=inherited.target[-1], next=None)

    inherited.session.mist_post.side_effect = create
    review = inherited.staging.prepare(REQUEST)
    assert review.exclusions == ("172.20.1.0/24", "172.20.2.0/24")
    assert all(text not in json.dumps(asdict(review)) for text in ("private", "transit", OTHER, "172.20.1.1"))
    assert inherited.staging.apply(review, "CONFIRM") == "created"
    inherited.session.mist_post.assert_called_once_with(uri=DESTINATION, body=expected)
    assert inherited.paths.count(LAB_DERIVED) == inherited.paths.count(f"{DESTINATION}/{OTHER}") == 3


@pytest.mark.parametrize("case", ["missing", "foreign", "inconsistent", "unsupported", "invalid", "excess"])
def test_lab_template_requires_complete_evidence(inherited: Cloud, case: str) -> None:
    """Never proceed on contradictory inheritance, unsupported settings, or absent organization evidence."""
    if case == "missing":
        inherited.lab_site["networktemplate_id"] = FLOOR
    if case == "foreign":
        inherited.target[0]["org_id"] = PROD
    if case == "inconsistent":
        inherited.lab_derived[0]["networks"] = {}
    if case == "unsupported":
        inherited.target[0]["switch_mgmt"] = {"ip": "private"}
    if case == "invalid":
        inherited.target[0]["networks"] = {"transit": {"vlan_id": 5, "subnet": "172.20.1.5/24"}}
    if case == "excess":
        inherited.lab_derived.extend({"id": str(UUID(int=index)), "org_id": LAB} for index in range(10, 15))
    assert exchange(SwitchCommands(inherited.staging), "review", **asdict(REQUEST)) == {
        "ok": False,
        "reason": "switch_unavailable",
    }
    inherited.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["absent", "revoked", "assignment"])
def test_lab_template_access_change(inherited: Cloud, case: str) -> None:
    """Detect a lost grant, a missing list entry, or a new assignment during the lab reads."""

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Change one response after the worker verifies the lab site."""
        reply = inherited.read(uri, query)
        if case == "absent" and uri == DESTINATION:
            reply.data = []
            reply.headers["X-Page-Total"] = "0"
        if case == "revoked" and uri == LAB_DERIVED:
            inherited.grant["role"] = "read"
        if case == "assignment" and uri == f"{DESTINATION}/{OTHER}":
            inherited.lab_site["networktemplate_id"] = OTHER
        return reply

    inherited.session.mist_get.side_effect = read
    with pytest.raises(ValueError, match="Check the MSP grant"):
        inherited.staging.prepare(REQUEST)
    if case == "revoked":
        assert f"{DESTINATION}/{OTHER}" not in inherited.paths
    inherited.session.mist_post.assert_not_called()


@pytest.mark.parametrize("after", [False, True])
def test_lab_template_change_invalidates_snapshot(inherited: Cloud, after: bool) -> None:
    """A change outside the pool still invalidates the reviewed template settings."""
    inherited.target[0]["networks"] = {"users": {"vlan_id": 44, "subnet": "192.0.2.0/24"}}
    review = inherited.staging.prepare(REQUEST)

    def change() -> None:
        """Retain the ID and name but change a setting that does not affect allocation."""
        inherited.target[0]["networks"] = {"users": {"vlan_id": 45, "subnet": "192.0.2.0/24"}}

    def create(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Model a concurrent change after the final lab check."""
        change()
        return inherited.create(uri, body)

    if after:
        inherited.session.mist_post.side_effect = create
    else:
        change()
    assert inherited.staging.apply(review, "CONFIRM") == ("unknown" if after else "blocked")
    assert inherited.session.mist_post.call_count == int(after)


@pytest.fixture
def organization_fabric(tmp_path: Path) -> Cloud:
    """Place an independent fabric outside the lab site's topology list."""
    cloud = Cloud(tmp_path)
    cloud.organization_fabric.append(
        {"id": OTHER, "org_id": LAB, "for_site": False, "switches": [], "evpn_options": {}, "name": "private-core"}
    )
    return cloud


@pytest.mark.parametrize("after", [False, True])
def test_organization_fabric_drift(organization_fabric: Cloud, after: bool) -> None:
    """A changed organization topology invalidates the result even outside the selected pool."""
    cloud = organization_fabric
    allocation = Allocation(POOL.sources, "172.16.192.0/22", POOL.protected)
    review = cloud.staging.prepare(replace(REQUEST, allocation=allocation))
    assert review.prefixes == ((POOL.sources, "172.16.193.0/24"),)
    assert "private-core" not in json.dumps(asdict(review))
    cloud.expected_switch = json.loads(review.body)

    def create(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Change a private range after the last successful preflight."""
        cloud.organization_fabric[0]["evpn_options"] = {"underlay": {"subnet": "192.0.2.0/24"}}
        return cloud.create(uri, body)

    if after:
        cloud.session.mist_post.side_effect = create
    else:
        cloud.organization_fabric.clear()
    assert cloud.staging.apply(review, "CONFIRM") == ("unknown" if after else "blocked")
    assert cloud.session.mist_post.call_count == int(after)


@pytest.mark.parametrize(
    "case", ["site", "foreign", "missing", "duplicate", "paging", "revoked", "detail", "options", "denied", "lost"]
)
def test_invalid_organization_fabric(organization_fabric: Cloud, case: str) -> None:
    """Never infer a free lab range from incomplete organization evidence."""
    cloud = organization_fabric
    item = cloud.organization_fabric[0]
    if case == "missing":
        item.pop("for_site")
    if case == "duplicate":
        cloud.organization_fabric.append(dict(item))
    if case == "options":
        item.pop("evpn_options")
    if case == "site":
        item.update(for_site=True, site_id=EAST)
    if case == "foreign":
        item["org_id"] = PROD
    cloud.session.mist_get.side_effect = invalid_organization_reply(cloud, case)
    result = exchange(SwitchCommands(cloud.staging), "review", **asdict(REQUEST))
    assert result == {"ok": False, "reason": "switch_unavailable"}
    cloud.session.mist_post.assert_not_called()
    if case not in ("detail", "options", "denied", "lost"):
        assert f"/api/v1/orgs/{LAB}/evpn_topologies/{OTHER}" not in cloud.paths


def invalid_organization_reply(cloud: Cloud, case: str) -> Callable[..., SimpleNamespace]:
    """Introduce a permission, paging, or scope change at the actual SDK boundary."""
    collection = f"/api/v1/orgs/{LAB}/evpn_topologies"

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Leave the valid site list intact so only the organization read can fail."""
        reply = cloud.read(uri, query)
        if uri == collection and case == "paging":
            reply.headers = {}
        if uri == collection and case == "revoked":
            cloud.grant["role"] = "read"
        if uri == f"{collection}/{OTHER}" and case == "detail":
            reply.data = {**reply.data, "site_id": EAST}
        if uri == f"{collection}/{OTHER}" and case == "denied":
            reply.status_code = 403
        if uri == f"{collection}/{OTHER}" and case == "lost":
            cloud.grant["role"] = "read"
        return reply

    return read


@pytest.mark.parametrize("count", [5, 6])
def test_organization_fabric_bound(organization_fabric: Cloud, count: int) -> None:
    """Read every detail up to the bound and reject the sixth row before the first detail."""
    cloud = organization_fabric
    original = cloud.organization_fabric[0]
    cloud.organization_fabric.extend(dict(original, id=str(UUID(int=index))) for index in range(50, 49 + count))
    cloud.organization_fabric[-1]["evpn_options"] = {"auto_loopback_subnet": "172.20.1.0/24"}
    collection = f"/api/v1/orgs/{LAB}/evpn_topologies/"
    if count == 5:
        assert cloud.staging.prepare(REQUEST).prefixes == ((POOL.sources, "172.20.2.0/24"),)
        assert sum(path.startswith(collection) for path in cloud.paths) == 5
    else:
        reply = exchange(SwitchCommands(cloud.staging), "review", **asdict(REQUEST))
        assert reply == {"ok": False, "reason": "switch_unavailable"}
        assert collection.rstrip("/") in cloud.paths
        assert not any(path.startswith(collection) for path in cloud.paths)
    cloud.session.mist_post.assert_not_called()


@pytest.fixture
def site_fabric(tmp_path: Path) -> Cloud:
    """Keep the lab fabric separate from the source and the new template."""
    cloud = Cloud(tmp_path)
    cloud.lab_fabric.append(
        {"id": OTHER, "org_id": LAB, "site_id": EAST, "for_site": True, "switches": [], "evpn_options": {}}
    )
    return cloud


def test_site_fabric_pools_protect_the_lab(site_fabric: Cloud) -> None:
    """Reserve all reported IPv4 pools, including partial overlaps, without exporting membership."""
    site_fabric.lab_fabric[0]["evpn_options"] = {
        "auto_loopback_subnet": "172.20.1.0/25",
        "auto_router_id_subnet": "172.20.1.128/25",
        "underlay": {"subnet": "172.20.2.0/24"},
    }
    review = site_fabric.staging.prepare(REQUEST)
    assert review.exclusions == ("172.20.1.0/25", "172.20.1.128/25", "172.20.2.0/24")
    assert review.prefixes == ((POOL.sources, "172.20.3.0/24"),)
    assert OTHER not in json.dumps(asdict(review))
    site_fabric.session.mist_post.assert_not_called()


def test_site_fabric_member_hosts_protect_the_lab(site_fabric: Cloud) -> None:
    """Exclude explicit addresses even without a matching device or automatic address pool."""
    member = {"mac": "0200000000ab", "role": "core", "router_id": "172.20.1.8", "downlink_ips": ["172.20.2.5/31"]}
    site_fabric.lab_fabric[0]["switches"] = [member]
    review = site_fabric.staging.prepare(REQUEST)
    assert set(review.exclusions) == {"172.20.1.8/32", "172.20.2.4/31"}
    assert review.prefixes == ((POOL.sources, "172.20.3.0/24"),)
    assert "0200000000ab" not in json.dumps(asdict(review))
    site_fabric.session.mist_post.assert_not_called()


@pytest.mark.parametrize("scope", ["site", "organization"])
def test_lab_override_protection(site_fabric: Cloud, scope: str) -> None:
    """Protect unmatched override networks and detect a host change inside a protected subnet."""
    topology = site_fabric.lab_fabric[0]
    if scope == "organization":
        site_fabric.lab_fabric.clear()
        topology.pop("site_id")
        topology["for_site"] = False
        site_fabric.organization_fabric.append(topology)
    settings = {"type": "static", "ip": "172.20.1.8", "netmask": "/24"}
    topology["switches"] = [{"mac": "0200000000ab", "role": "core", "config": {"router_id": "172.20.3.8"}}]
    topology["switch_configs"] = {
        "0200000000ab": {
            "networks": {"guest": {"vlan_id": 10, "subnet": "172.20.2.0/24"}},
            "other_ip_configs": {"users": settings},
        }
    }
    with pytest.raises(ValueError, match="address pool"):
        site_fabric.staging.prepare(REQUEST)
    wider = replace(REQUEST, allocation=replace(POOL, pool="172.20.0.0/21"))
    review = site_fabric.staging.prepare(wider)
    assert review.prefixes == ((POOL.sources, "172.20.4.0/24"),)
    assert set(review.exclusions) == {"172.20.1.0/24", "172.20.2.0/24", "172.20.3.8/32"}
    settings["ip"] = "172.20.1.9"
    assert site_fabric.staging.apply(review, "CONFIRM") == "blocked"
    site_fabric.session.mist_post.assert_not_called()


def test_site_fabric_member_ipv6_host(site_fabric: Cloud) -> None:
    """Reserve one explicit IPv6 host outside the default underlay."""
    allocation = Allocation("2001:db8:1::/64", "fd00::/62", "fd00::/64")
    site_fabric.detail["networks"] = {"users": {"vlan_id": 40, "subnet6": allocation.sources}}
    site_fabric.lab_fabric[0]["switches"] = [{"mac": "0200000000ab", "role": "core", "downlink_ips": ["fd00:0:0:1::9"]}]
    review = site_fabric.staging.prepare(replace(REQUEST, allocation=allocation))
    assert review.exclusions == ("fd00:0:0:1::9/128",)
    assert review.prefixes == ((allocation.sources, "fd00:0:0:2::/64"),)
    site_fabric.session.mist_post.assert_not_called()


def test_site_fabric_defaults_are_exclusions_not_settings(site_fabric: Cloud) -> None:
    """An empty options object must not make the documented default loopback range available."""
    allocation = Allocation(POOL.sources, "172.16.192.0/22", POOL.protected)
    review = site_fabric.staging.prepare(replace(REQUEST, allocation=allocation))
    assert review.exclusions == ("172.16.192.0/24",)
    assert review.prefixes == ((POOL.sources, "172.16.193.0/24"),)
    assert "auto_loopback_subnet" not in review.body


@pytest.mark.parametrize("case", ["duplicate", "excess", "member", "error"])
def test_ambiguous_site_topologies_block_staging(site_fabric: Cloud, case: str) -> None:
    """Do not approve a plan from a partial, duplicated, or ambiguous lab topology."""
    topology = site_fabric.lab_fabric[0]
    if case == "duplicate":
        site_fabric.lab_fabric.append(dict(topology))
    elif case == "excess":
        site_fabric.lab_fabric.extend(dict(topology, id=str(UUID(int=index))) for index in range(30, 35))
    elif case == "member":
        topology["switches"] = [{"mac": "0200000000ab", "role": "access"}]
        site_fabric.lab_fabric.append(dict(topology, id=NEW))
    else:
        topology["error"] = "Cannot retrieve all settings"
    with pytest.raises(ValueError, match="Check the MSP grant"):
        site_fabric.staging.prepare(REQUEST)
    site_fabric.session.mist_post.assert_not_called()


def test_site_fabric_ipv6_pools_protect_the_lab(site_fabric: Cloud) -> None:
    """Skip the default IPv6 underlay and an explicit router ID pool."""
    allocation = Allocation("2001:db8:1::/64", "fd31:5700::/62", "fd31:5700:0:3::/64")
    site_fabric.detail["networks"] = {"users": {"vlan_id": 40, "subnet6": allocation.sources}}
    site_fabric.lab_fabric[0]["evpn_options"] = {"auto_router_id_subnet6": "fd31:5700:0:1::/64"}
    review = site_fabric.staging.prepare(replace(REQUEST, allocation=allocation))
    assert review.prefixes == ((allocation.sources, "fd31:5700:0:2::/64"),)
    assert set(review.exclusions) == {"fd31:5700::/64", "fd31:5700:0:1::/64"}


@pytest.mark.parametrize("after", [False, True])
@pytest.mark.parametrize("member", [False, True])
def test_site_fabric_drift_stops_the_clone(site_fabric: Cloud, after: bool, member: bool) -> None:
    """A changed topology outside the pool still invalidates the reviewed evidence."""
    if member:
        previous = {"mac": "0200000000ab", "role": "core", "downlink_ips": ["192.0.2.4/31"]}
        site_fabric.lab_fabric[0]["switches"] = [previous]
    review = site_fabric.staging.prepare(REQUEST)

    def change() -> None:
        """Change only the host within the same protected subnet or replace the underlay."""
        if member:
            site_fabric.lab_fabric[0]["switches"][0]["downlink_ips"] = ["192.0.2.5/31"]
        else:
            site_fabric.lab_fabric[0]["evpn_options"] = {"underlay": {"subnet": "192.0.2.0/24"}}

    def create(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Simulate a concurrent change after submission."""
        change()
        return site_fabric.create(uri, body)

    if after:
        site_fabric.session.mist_post.side_effect = create
    else:
        change()
    assert site_fabric.staging.apply(review, "CONFIRM") == ("unknown" if after else "blocked")
    assert site_fabric.session.mist_post.call_count == int(after)
    assert site_fabric.paths.count(f"/api/v1/sites/{EAST}/evpn_topologies/{OTHER}") == (3 if after else 2)


@pytest.mark.parametrize("damage", ["missing", "unsupported", "paging", "revoked", "foreign", "exhausted"])
def test_site_fabric_unverified_inventory_refuses_review(site_fabric: Cloud, damage: str) -> None:
    """Do not assume an unavailable lab site topology has no address pools."""
    topology = site_fabric.lab_fabric[0]
    if damage == "missing":
        del topology["evpn_options"]
    elif damage == "unsupported":
        topology["evpn_options"] = {"unknown": "private"}
    elif damage == "foreign":
        topology["org_id"] = PROD
    elif damage == "exhausted":
        topology["evpn_options"] = {"auto_loopback_subnet": POOL.pool}

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Remove access or paging after the list request."""
        reply = site_fabric.read(uri, query)
        if uri.endswith("/evpn_topologies"):
            if damage == "paging":
                reply.headers = {}
            if damage == "revoked":
                site_fabric.grant["role"] = "read"
        return reply

    site_fabric.session.mist_get.side_effect = read
    assert exchange(SwitchCommands(site_fabric.staging), "review", **asdict(REQUEST)) == {
        "ok": False,
        "reason": "switch_unavailable",
    }
    site_fabric.session.mist_post.assert_not_called()


@pytest.mark.parametrize("kind", ["switch", "gateway"])
def test_lab_interface_drift_blocks_creation(tmp_path: Path, kind: str) -> None:
    """A lab interface change must invalidate the reviewed map before any creation."""
    cloud = Cloud(tmp_path)
    field = "other_ip_configs" if kind == "switch" else "ip_configs"
    settings = {"type": "static", "ip": "172.20.1.91", "netmask": "/24"}
    cloud.devices[EAST][0].update({"type": kind, field: {"private-lab-transit": settings}})
    review = cloud.staging.prepare(REQUEST)
    assert review.prefixes == ((POOL.sources, "172.20.2.0/24"),)
    assert review.exclusions == ("172.20.1.0/24",)
    settings["ip"] = "172.20.2.91"
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("location", ["site", "device", "management"])
def test_lab_server_preflight(tmp_path: Path, location: str) -> None:
    """Protect the lab server before review and block a new host in the same subnet."""
    cloud = Cloud(tmp_path)
    hosts = ["172.20.1.53"]
    if location == "site":
        cloud.lab_settings["dns_servers"] = hosts
    elif location == "device":
        cloud.devices[EAST][0]["ntp_servers"] = hosts
    else:
        cloud.devices[EAST][0]["ip_config"] = {"dns": hosts}
    review = cloud.staging.prepare(replace(REQUEST, family="gateway"))
    assert review.prefixes == ((POOL.sources, "172.20.2.0/24"),)
    assert review.exclusions == ("172.20.1.53/32",)
    hosts[0] = "172.20.1.54"
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    cloud.session.mist_post.assert_not_called()


def test_lab_site_server_after_submission(tmp_path: Path) -> None:
    """A site server change outside the pool also prevents a verified result."""
    cloud = Cloud(tmp_path)
    review = cloud.staging.prepare(REQUEST)

    def create(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Add a server between submission and verification."""
        reply = cloud.create(uri, body)
        cloud.lab_settings["ntp_servers"] = ["192.0.2.123"]
        return reply

    cloud.session.mist_post.side_effect = create
    assert cloud.staging.apply(review, "CONFIRM") == "unknown"
    assert Cloud(tmp_path).staging.result(REQUEST) == "unknown"
    cloud.session.mist_post.assert_called_once_with(uri=DESTINATION, body=TRANSLATED)


def test_lab_management_drift_blocks_creation(tmp_path: Path) -> None:
    """An unselected lab switch still owns its management subnet during a gateway review."""
    cloud = Cloud(tmp_path)
    settings = {"type": "static", "ip": "172.20.1.91", "netmask": "255.255.255.0"}
    cloud.devices[EAST][0]["ip_config"] = settings
    review = cloud.staging.prepare(replace(REQUEST, family="gateway"))
    assert review.prefixes == (("10.0.0.0/24", "172.20.2.0/24"),)
    settings["ip"] = "172.20.2.91"
    assert cloud.staging.apply(review, "CONFIRM") == "blocked"
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("family", ["switch", "gateway"])
def test_management_exhausts_pool(tmp_path: Path, family: str) -> None:
    """A conflicting second gateway node prevents either family from using the lab pool."""
    cloud = Cloud(tmp_path)
    secondary = {"type": "static", "ip": "172.20.1.56", "netmask": "22"}
    cloud.devices[EAST][0].update(type="gateway", oob_ip_config={"node1": secondary})
    with pytest.raises(ValueError, match="Check the MSP grant"):
        cloud.staging.prepare(replace(REQUEST, family=family))
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("after", [False, True])
def test_lab_management_change_outside_pool(tmp_path: Path, after: bool) -> None:
    """A changed subnet invalidates the evidence even if it cannot change the allocation."""
    cloud = Cloud(tmp_path)
    review = cloud.staging.prepare(REQUEST)

    def change() -> None:
        """Add an explicit management subnet outside the current pool."""
        cloud.devices[EAST][0]["oob_ip_config"] = {"ip": "192.0.2.8", "netmask": "24"}

    def create(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Change the management evidence after the only submission."""
        reply = cloud.create(uri, body)
        change()
        return reply

    cloud.session.mist_post.side_effect = create
    if not after:
        change()
    assert cloud.staging.apply(review, "CONFIRM") == ("unknown" if after else "blocked")
    assert cloud.session.mist_post.call_count == int(after)


def test_destination_subnets_extend_the_operator_exclusions(tmp_path: Path) -> None:
    """Exclude overlaps without exposing unrelated network settings in the review."""
    cloud = Cloud(tmp_path)
    cloud.networks = [
        {"org_id": LAB, "id": OTHER, "name": "private", "subnet": "172.20.1.128/25", "subnet6": "2001:db8::/64"},
        {"org_id": LAB, "id": NEW, "name": "other", "subnet": "192.0.2.0/24"},
    ]
    reply = exchange(SwitchCommands(cloud.staging), "review", **asdict(REQUEST))
    review = reply["review"]
    assert review["exclusions"] == ["172.20.1.128/25"]
    assert review["prefixes"] == [["10.0.0.0/24", "172.20.2.0/24"]]
    assert "Additional lab exclusions: 172.20.1.128/25" in SwitchDisplay.parse(REQUEST, reply).lines()
    assert json.loads(review["body"])["networks"]["users"]["subnet"] == "172.20.2.0/24"
    assert all(value not in json.dumps(reply) for value in ("private", "192.0.2.", "2001:db8", OTHER))
    assert cloud.paths.count(LAB_NETWORKS) == 1
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("change", ["foreign", "exhausted", "unsupported", "proxy", "page", "revoked"])
def test_network_evidence_failure_stops_the_review(change: str, tmp_path: Path) -> None:
    """Refuse incomplete, unsafe, or unverifiable destination address inputs."""
    cloud = Cloud(tmp_path)
    network = {"org_id": LAB, "id": OTHER, "name": "private", "subnet": "172.20.1.0/24"}
    if change == "foreign":
        network["org_id"] = PROD
    elif change == "exhausted":
        network["subnet"] = POOL.pool
    elif change == "unsupported":
        network["hosts"] = "private"
    cloud.networks.append(network)

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Distinguish an empty lab from unavailable inventory."""
        reply = cloud.read(uri, query)
        if uri == LAB_NETWORKS:
            reply.proxy_error = change == "proxy"
            if change == "page":
                reply.headers = {}
            if change == "revoked":
                cloud.grant["role"] = "read"
        return reply

    cloud.session.mist_get.side_effect = read
    reply = exchange(SwitchCommands(cloud.staging), "review", **asdict(REQUEST))
    assert reply == {"ok": False, "reason": "switch_unavailable"}
    cloud.session.mist_post.assert_not_called()


@pytest.mark.parametrize("after", [False, True])
def test_network_change_invalidates_review_or_verification(after: bool, tmp_path: Path) -> None:
    """Even a change outside the proposed pool invalidates a prior inventory snapshot."""
    cloud = Cloud(tmp_path)
    network = {"org_id": LAB, "id": OTHER, "name": "private", "subnet": "192.0.2.0/24"}
    review = cloud.staging.prepare(REQUEST)

    def create(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Introduce a race between submission and the independent read."""
        cloud.networks.append(network)
        return cloud.create(uri, body)

    if after:
        cloud.session.mist_post.side_effect = create
    else:
        cloud.networks.append(network)
    assert cloud.staging.apply(review, "CONFIRM") == ("unknown" if after else "blocked")
    assert cloud.session.mist_post.call_count == int(after)
    assert cloud.paths.count(LAB_NETWORKS) == (3 if after else 2)


def test_ipv6_exclusion_reaches_the_only_post(tmp_path: Path) -> None:
    """Move the subnet and gateway together past two occupied IPv6 blocks."""
    cloud = Cloud(tmp_path)
    pool = Allocation("2001:db8:1::/64", "2001:db8:2::/62", "2001:db8:2::/64")
    original = {"vlan_id": 40, "subnet6": pool.sources, "gateway6": "2001:db8:1::1"}
    cloud.detail["networks"] = {"users": original}
    cloud.networks = [{"id": OTHER, "org_id": LAB, "name": "lab", "subnet6": "2001:db8:2:1::/64"}]
    mapped = {"vlan_id": 40, "subnet6": "2001:db8:2:2::/64", "gateway6": "2001:db8:2:2::1"}
    expected = {"name": REQUEST.name, "networks": {"users": mapped}}

    def create(uri: str, body: dict[str, object]) -> SimpleNamespace:
        """Make the new template available for its independent verification."""
        assert uri == DESTINATION and body == expected
        cloud.target.append({"id": NEW, "org_id": LAB, **body})
        return SimpleNamespace(status_code=200, proxy_error=False, data=cloud.target[0], next=None)

    cloud.session.mist_post.side_effect = create
    review = cloud.staging.prepare(replace(REQUEST, allocation=pool))
    assert review.exclusions == ("2001:db8:2:1::/64",)
    assert cloud.staging.apply(review, "CONFIRM") == "created"
    cloud.session.mist_post.assert_called_once_with(uri=DESTINATION, body=expected)
    assert cloud.paths.count(LAB_NETWORKS) == 3


def test_second_network_page_requires_current_membership(tmp_path: Path) -> None:
    """Do not follow a supplied continuation when the MSP loses the lab after page one."""
    cloud = Cloud(tmp_path)
    cloud.networks = [
        {"id": str(UUID(int=number)), "org_id": LAB, "name": f"lab-{number}"} for number in range(1, 1001)
    ]

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Remove the organization from the MSP before the next network page."""
        reply = cloud.read(uri, query)
        if uri == LAB_NETWORKS:
            assert query == {"limit": "1000", "page": "1"}
            reply.headers["X-Page-Total"] = "1001"
            reply.next = "untrusted"
        if uri == f"/api/v1/msps/{MSP}/orgs" and LAB_NETWORKS in cloud.paths:
            reply.data = reply.data[:1]
            reply.headers["X-Page-Total"] = "1"
        return reply

    cloud.session.mist_get.side_effect = read
    with pytest.raises(ValueError):
        cloud.staging.prepare(REQUEST)
    assert cloud.paths[-1] == f"/api/v1/msps/{MSP}/orgs" and cloud.paths.count(LAB_NETWORKS) == 1
    cloud.session.mist_post.assert_not_called()
