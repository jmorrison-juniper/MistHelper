"""Check the campus worker's scope chain with real SDK functions and synthetic GET responses."""

import logging
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import pytest
import requests
from mistapi import APISession

from src.mist.access.auth.operator.identity.identity import OperatorIdentity
from src.mist.access.auth.operator.worker.campus.composition import CampusReads
from tests.support.campus import cloud

USER, MSP, OTHER, ORG, SITE, DEVICE = (str(UUID(int=index)) for index in range(1, 7))
IDENTITY = OperatorIdentity(USER, "operator@example.invalid", {ORG: "admin"}, True)
PROFILE = {"id": USER, "email": IDENTITY.email, "privileges": [{"scope": "msp", "msp_id": MSP, "role": "read"}]}
SCOPE = {"msp_id": MSP, "org_id": ORG, "site_id": SITE}


@pytest.fixture
def inherited_lab() -> cloud.CampusTransport:
    """Model a read-only operator with an inherited dual-stack switch network."""
    lab = cloud.CampusTransport()
    lab.grant["role"] = "read"
    lab.lab_derived.append({"id": cloud.OTHER, "org_id": cloud.LAB})
    networks = {"private-vlan": {"vlan_id": 20, "subnet": "172.20.1.128/25", "subnet6": "fd00:0:0:1::/64"}}
    lab.target.append({"id": cloud.OTHER, "org_id": cloud.LAB, "name": "hidden-lab", "networks": networks})
    return lab


@pytest.mark.parametrize(
    "matches",
    [
        [],
        None,
        [["a"]],
        [["a", "0" * 63]],
        [["a", "Z" * 64]],
        [[None, "0" * 64]],
        [["tools", "0" * 64], ["TOOLS", "1" * 64]],
        [[str(index), "0" * 64] for index in range(257)],
        [[f"service-{index}-" + "x" * 190, "0" * 64] for index in range(256)],
    ],
)
def test_invalid_service_proposal_stops_before_get(inherited_lab: cloud.CampusTransport, matches: object) -> None:
    """No malformed comparison may trigger even an identity lookup."""
    worker = CampusReads(inherited_lab.session, inherited_lab.identity)
    args = {"msp_id": cloud.MSP, "org_id": cloud.LAB, "site_id": cloud.EAST, "matches": matches}
    reply = worker.run({"op": "campus", "name": "service_check", "args": args})
    assert reply == {"ok": False, "reason": "invalid_campus_request"}
    inherited_lab.session.mist_get.assert_not_called()
    inherited_lab.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["revoked", "assignment", "proxy", "foreign", "truncated", "403", "500", "spelling"])
def test_lab_service_evidence(
    inherited_lab: cloud.CampusTransport, case: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Never report a missing service on incomplete evidence or expose the lab definition."""
    lab = inherited_lab
    owner = cloud.PROD if case == "foreign" else cloud.LAB
    lab.lab_services.append({"id": cloud.NEW, "org_id": owner, "name": "TOOLS", "description": "PRIVATE-LAB"})

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Simulate lost permissions and partial service pages after the initial authorization."""
        reply = lab.read(uri, query)
        if uri.endswith("/services"):
            assert uri == f"/api/v1/orgs/{cloud.LAB}/services"
            if case == "revoked":
                lab.grant["msp_id"] = cloud.OTHER
            if case == "assignment":
                lab.lab_site["gatewaytemplate_id"] = cloud.OTHER
            if case == "truncated":
                reply.headers["X-Page-Total"] = "2"
            reply.proxy_error = case == "proxy"
            reply.status_code = int(case) if case.isdecimal() else 200
        return reply

    lab.session.mist_get.side_effect = read
    pair = ["tools", "0" * 64]
    args = {"msp_id": cloud.MSP, "org_id": cloud.LAB, "site_id": cloud.EAST, "matches": [pair]}
    with caplog.at_level(logging.DEBUG):
        result = CampusReads(lab.session, lab.identity).run({"op": "campus", "name": "service_check", "args": args})
    if case == "spelling":
        assert result["results"] == [[*pair, "ambiguous"]]
    else:
        assert result["ok"] is False and "results" not in result
    assert "PRIVATE-LAB" not in str(result) and "PRIVATE-LAB" not in caplog.text
    lab.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["valid", "malformed", "foreign-family", "unknown", "wrong-type"])
def test_lab_device_route_projection(
    inherited_lab: cloud.CampusTransport, case: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Release only complete device route and loopback exclusions, never private instance names."""
    lab = inherited_lab
    device = lab.devices[cloud.EAST][0]
    device["aggregate_routes"] = {"172.20.2.0/24": {"preference": None}}
    instance = {"aggregate_routes6": {"fd00::/64": {}}, "evpn_auto_loopback_subnet": "172.20.3.0/24"}
    device["vrf_instances"] = {"PRIVATE-LAB": instance}
    if case == "malformed":
        device["vrf_instances"] = None
    if case == "foreign-family":
        instance["evpn_auto_loopback_subnet"] = "fd00::/64"
    if case == "unknown":
        instance["unverified"] = True
    if case == "wrong-type":
        device["type"] = "gateway"
    args = {"msp_id": cloud.MSP, "org_id": cloud.LAB, "site_id": cloud.EAST}
    message = {"op": "campus", "name": "management_prefixes", "args": args}
    with caplog.at_level(logging.DEBUG):
        reply = CampusReads(lab.session, lab.identity).run(message)
    if case == "valid":
        assert reply["prefixes"] == ["172.20.2.0/24", "172.20.3.0/24", "fd00::/64"]
    else:
        assert reply["ok"] is False and "prefixes" not in reply
    assert "PRIVATE-LAB" not in str(reply) and "PRIVATE-LAB" not in caplog.text
    lab.session.mist_post.assert_not_called()


@pytest.mark.parametrize(
    "case", ["valid", "site", "org", "missing", "invalid", "proxy", "next", "403", "503", "revoked"]
)
def test_lab_site_servers(inherited_lab: cloud.CampusTransport, case: str, caplog: pytest.LogCaptureFixture) -> None:
    """Never release a partial device set if the site settings or final access check fails."""
    lab = inherited_lab
    lab.devices[cloud.EAST][0]["ntp_servers"] = ["192.0.2.123"]
    lab.lab_settings.update(dns_servers=["172.20.1.53"], ntp_servers=["fd00::123"], notes="PRIVATE-LAB")
    args = {"msp_id": cloud.MSP, "org_id": cloud.LAB, "site_id": cloud.EAST}

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Change only the site settings response or the grant immediately after the read."""
        result = lab.read(uri, query)
        if uri.endswith("/setting"):
            change_site_settings(result, lab, case)
        return result

    lab.session.mist_get.side_effect = read
    with caplog.at_level(logging.DEBUG):
        reply = CampusReads(lab.session, lab.identity).run(
            {"op": "campus", "name": "management_prefixes", "args": args}
        )
    if case == "valid":
        assert reply["prefixes"] == ["172.20.1.53/32", "192.0.2.123/32", "fd00::123/128"]
    else:
        assert reply["ok"] is False and "prefixes" not in reply
    assert "PRIVATE-LAB" not in str(reply) and "PRIVATE-LAB" not in caplog.text
    assert "172.20.1.53" not in caplog.text
    lab.session.mist_post.assert_not_called()


def change_site_settings(result: SimpleNamespace, lab: cloud.CampusTransport, case: str) -> None:
    """Distinguish a failed read from an empty list or a change of owner."""
    if case in ("site", "org"):
        result.data[case + "_id"] = cloud.OTHER
    if case == "missing":
        del result.data["site_id"]
    if case == "invalid":
        result.data["ntp_servers"] = ["PRIVATE-LAB"]
    if case == "revoked":
        lab.grant["msp_id"] = cloud.OTHER
    result.status_code = int(case) if case in ("403", "503") else 200
    result.proxy_error = case == "proxy"
    result.next = "next" if case == "next" else None


@pytest.mark.parametrize("case", ["valid", "foreign", "revoked", "proxy", "paging", "malformed"])
def test_lab_management_projection(
    inherited_lab: cloud.CampusTransport, case: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Read every device type with a read grant and disclose only validated management ranges."""
    lab = inherited_lab
    args = {"msp_id": cloud.MSP, "org_id": cloud.LAB, "site_id": cloud.EAST}
    device = lab.devices[cloud.EAST][0]
    device["org_id"] = cloud.PROD if case == "foreign" else cloud.LAB
    device["ip_config"] = {"ip": "172.20.1.92", "netmask": "24" if case != "malformed" else "PRIVATE"}

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Revoke the selected grant or break the final page before the worker uses it."""
        response = lab.read(uri, query)
        if uri.endswith("/devices"):
            assert query["type"] == "all"
            if case == "revoked":
                lab.grant["msp_id"] = cloud.OTHER
            if case == "paging":
                response.headers = {}
            response.proxy_error = case == "proxy"
        return response

    lab.session.mist_get.side_effect = read
    with caplog.at_level(logging.DEBUG):
        reply = CampusReads(lab.session, lab.identity).run(
            {"op": "campus", "name": "management_prefixes", "args": args}
        )
    if case == "valid":
        assert reply == {
            "ok": True,
            "complete": False,
            "org_id": cloud.LAB,
            "site_id": cloud.EAST,
            "prefixes": ["172.20.1.0/24"],
        }
    else:
        assert reply["ok"] is False and "prefixes" not in reply
    assert "172.20.1.92" not in caplog.text and "PRIVATE" not in caplog.text
    lab.session.mist_post.assert_not_called()


@pytest.mark.parametrize(
    "case", ["valid", "missing", "duplicate", "foreign", "type", "revoked", "proxy", "truncated", "400", "503"]
)
def test_gateway_pair_scope(inherited_lab: cloud.CampusTransport, case: str, caplog: pytest.LogCaptureFixture) -> None:
    """Return only the two selected routers, in selection order, after final authorization."""
    lab = inherited_lab
    lab.dual_routers()
    devices = lab.devices[cloud.WEST]
    devices.append({"id": cloud.NEW, "site_id": cloud.WEST, "type": "gateway", "router_id": "PRIVATE-UNSELECTED"})
    if case == "foreign":
        devices[1]["org_id"] = cloud.LAB
    if case == "type":
        devices[1]["type"] = "switch"
    if case == "missing":
        devices.pop(1)

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Simulate a failed source GET or a lost grant during a successful GET."""
        response = lab.read(uri, query)
        if uri.endswith("/devices"):
            assert uri == f"/api/v1/sites/{cloud.WEST}/devices"
            if case == "revoked":
                lab.grant["msp_id"] = cloud.OTHER
            response.proxy_error = case == "proxy"
            response.next = "unused" if case == "truncated" else None
            response.status_code = int(case) if case.isdecimal() else 200
        return response

    lab.session.mist_get.side_effect = read
    args = {"msp_id": cloud.MSP, "org_id": cloud.PROD, "site_id": cloud.WEST, "first": cloud.USER}
    args["second"] = cloud.USER if case == "duplicate" else cloud.OTHER
    with caplog.at_level(logging.DEBUG):
        result = CampusReads(lab.session, lab.identity).run({"op": "campus", "name": "router_plan", "args": args})
    if case == "valid":
        assert [row["router_id"] for row in result["routers"]] == ["10.0.0.3", "10.0.0.2"]
    else:
        assert result["ok"] is False and "routers" not in result
    if case == "duplicate":
        lab.session.mist_get.assert_not_called()
    assert "PRIVATE-" not in str(result) and "PRIVATE-" not in caplog.text
    assert "10.0.0.12" not in caplog.text
    lab.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["valid", "missing", "extra", "empty", "tenant", "family", "outside"])
def test_gateway_interface_projection(inherited_lab: cloud.CampusTransport, case: str) -> None:
    """Do not send arbitrary device networks or private details to the client."""
    lab = inherited_lab
    lab.dual_routers()
    device = lab.devices[cloud.WEST][1]
    settings = {"ip": "10.0.0.61", "netmask": "/24", "type": "static"}
    device["ip_configs"] = {} if case == "empty" else {"users": settings}
    if case != "missing":
        device["networks"] = [{"name": "users", "subnet": "10.0.0.0/24", "notes": "PRIVATE"}, {"name": "PRIVATE"}]
    if case == "extra":
        settings["notes"] = "PRIVATE"
    if case in ("tenant", "family", "outside"):
        address = {"tenant": "10.0.0.77", "family": "2001:db8::1", "outside": "10.0.1.77"}[case]
        device["networks"][0]["tenants"] = {"tools": {"addresses": [address]}}
        device["networks"][1]["tenants"] = {"PRIVATE": {"addresses": ["10.1.0.1"]}}
    args = {
        "msp_id": cloud.MSP,
        "org_id": cloud.PROD,
        "site_id": cloud.WEST,
        "first": cloud.OTHER,
        "second": cloud.USER,
    }
    result = CampusReads(lab.session, lab.identity).run({"op": "campus", "name": "router_plan", "args": args})
    assert "PRIVATE" not in str(result)
    if case == "tenant":
        assert result["routers"][0]["networks"][0]["tenants"] == {"tools": {"addresses": ["10.0.0.77"]}}
    elif case in ("valid", "empty"):
        first, second = result["routers"]
        assert first["ip_configs"] == device["ip_configs"] and "ip_configs" not in second
        assert first["networks"] == ([] if case == "empty" else [{"name": "users", "subnet": "10.0.0.0/24"}])
    else:
        assert result["ok"] is False and "routers" not in result
    lab.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["complete", "revoked", "total", "continuation", "site"])
def test_management_pages(inherited_lab: cloud.CampusTransport, case: str) -> None:
    """Withhold earlier ranges if access, ownership, or the final device count changes."""
    lab = inherited_lab
    pages: list[int] = []

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Return one repeated range on page one and a distinct range on page two."""
        response = lab.read(uri, query)
        if not uri.endswith("/devices"):
            return response
        page = int(query["page"])
        pages.append(page)
        site = cloud.WEST if case == "site" and page == 2 else cloud.EAST
        total = 102 if case == "total" and page == 2 else 101
        response.headers.update({"X-Page-Page": str(page), "X-Page-Total": str(total)})
        response.next = "unused" if page == 1 or case == "continuation" else None
        settings = {"ip": f"172.20.{page}.92", "netmask": "24"}
        response.data = [
            {"id": str(UUID(int=index)), "site_id": site, "type": "ap", "ip_config": settings}
            for index in range(100 * page, min(100 * page + 100, 100 + total))
        ]
        if case == "revoked":
            lab.grant["msp_id"] = cloud.OTHER
        return response

    lab.session.mist_get.side_effect = read
    args = {"msp_id": cloud.MSP, "org_id": cloud.LAB, "site_id": cloud.EAST}
    result = CampusReads(lab.session, lab.identity).run({"op": "campus", "name": "management_prefixes", "args": args})
    assert pages == ([1] if case == "revoked" else [1, 2])
    if case == "complete":
        assert result["prefixes"] == ["172.20.1.0/24", "172.20.2.0/24"]
    else:
        assert result["ok"] is False and "prefixes" not in result
    lab.session.mist_post.assert_not_called()


def test_read_only_lab_prefixes(inherited_lab: cloud.CampusTransport, caplog: pytest.LogCaptureFixture) -> None:
    """Do not release template identities, network names, VLANs, or settings with the prefixes."""
    args = {"msp_id": cloud.MSP, "org_id": cloud.LAB, "site_id": cloud.EAST}
    reads = CampusReads(inherited_lab.session, inherited_lab.identity)
    inherited_lab.lab_gateways.append({"id": cloud.FLOOR, "org_id": cloud.LAB})
    inherited_lab.gateways.append(
        {
            "id": cloud.FLOOR,
            "org_id": cloud.LAB,
            "name": "hidden-gateway",
            "router_id": "172.20.2.12",
            "networks": [{"name": "private", "subnet": "172.20.1.128/25", "subnet6": "fd00:0:0:2::/64"}],
        }
    )
    with caplog.at_level(logging.DEBUG):
        reply = reads.run({"op": "campus", "name": "template_prefixes", "args": args})
    assert reply == {
        "ok": True,
        "complete": False,
        "org_id": cloud.LAB,
        "site_id": cloud.EAST,
        "prefixes": ["172.20.1.128/25", "172.20.2.12/32", "fd00:0:0:1::/64", "fd00:0:0:2::/64"],
    }
    assert all(text not in caplog.text for text in ("hidden-lab", "private-vlan", "172.20.1.128", cloud.OTHER))
    assert "hidden-gateway" not in caplog.text and "172.20.2.12" not in caplog.text
    assert inherited_lab.paths[-1] == f"/api/v1/sites/{cloud.EAST}"
    inherited_lab.session.mist_post.assert_not_called()


@pytest.mark.parametrize(
    "case",
    [
        "valid",
        "revoked",
        "foreign",
        "ambiguous",
        "duplicate",
        "page",
        "continuation",
        "truncated",
        "assignment",
        "derived",
        "detail",
        "proxy",
        "400",
        "401",
        "403",
        "404",
        "429",
        "503",
    ],
)
def test_assigned_service_scope(
    inherited_lab: cloud.CampusTransport, case: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Read only required matches in policy order and withhold data after a failed GET or grant change."""
    lab = inherited_lab
    lab.application_policy()
    if case == "foreign":
        lab.services[0]["org_id"] = cloud.LAB
    if case == "ambiguous":
        lab.services[-1]["name"] = "TOOLS"
    if case == "duplicate":
        lab.services[-1]["id"] = lab.services[0]["id"]

    service_path = f"/api/v1/orgs/{cloud.PROD}/services"

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Damage only the fenced service request."""
        response = lab.read(uri, query)
        if service_path in lab.paths and case == "assignment" and uri == f"/api/v1/sites/{cloud.WEST}":
            response.data["gatewaytemplate_id"] = cloud.NEW
        if service_path in lab.paths and case == "derived" and uri.endswith("/gatewaytemplates/derived"):
            response.data[0]["id"] = cloud.NEW
        if service_path in lab.paths and case == "detail" and uri.endswith(f"/gatewaytemplates/{cloud.OTHER}"):
            response.data["service_policies"][0]["action"] = "allow"
        if uri.endswith("/services"):
            assert uri == service_path
            assert int(query["limit"]) == 1000 and int(query["page"]) == 1
            if case == "revoked":
                lab.grant["msp_id"] = cloud.OTHER
            if case == "page":
                response.headers = {}
            if case == "continuation":
                response.next = "another-page"
            if case == "truncated":
                response.headers["X-Page-Total"] = "5"
            if case == "proxy":
                response.proxy_error = True
            if case.isdecimal():
                response.status_code = int(case)
        return response

    lab.session.mist_get.side_effect = read
    args = {"msp_id": cloud.MSP, "org_id": cloud.PROD, "site_id": cloud.WEST}
    with caplog.at_level(logging.DEBUG):
        reply = CampusReads(lab.session, lab.identity).run({"op": "campus", "name": "gateway_plan", "args": args})
    assert lab.paths.count(service_path) == 1
    if case == "valid":
        assert reply["services"] == [
            {"name": "tools", "type": "custom", "addresses": ["10.0.0.64/26"]},
            {"name": "office", "type": "apps", "apps": ["office365"]},
            {"name": "voice", "type": "app_categories", "app_categories": ["Media"]},
        ]
        assert reply["settings"]["service_policies"] == lab.gateway["service_policies"]
    else:
        assert reply["ok"] is False and "services" not in reply and "settings" not in reply
    assert "PRIVATE-MARKER" not in str(reply) and "PRIVATE-MARKER" not in caplog.text
    assert "office365" not in caplog.text and "10.0.0.64" not in caplog.text
    lab.session.mist_post.assert_not_called()


@pytest.mark.parametrize(
    "case,reason",
    [("group", "source_policy_services"), ("tenant", "source_policy_tenants"), ("override", "source_policy_override")],
)
def test_unverified_policy_plan(inherited_lab: cloud.CampusTransport, case: str, reason: str) -> None:
    """Name each rule dependency that the Mist contract cannot define before a lab comparison starts."""
    lab = inherited_lab
    lab.application_policy()
    if case == "group":
        lab.gateway["service_policies"][1]["services"] = ["voice", "branch-apps"]
    elif case == "tenant":
        lab.gateway["service_policies"][1]["tenants"] = ["users", "contractors"]
    else:
        lab.link_policy()
        lab.gateway["service_policies"][0]["action"] = "allow"
    args = {"msp_id": cloud.MSP, "org_id": cloud.PROD, "site_id": cloud.WEST}
    reply = CampusReads(lab.session, lab.identity).run({"op": "campus", "name": "gateway_plan", "args": args})
    assert reply == {"ok": False, "reason": reason}
    assert not any(name in str(reply) for name in ("branch-apps", "contractors", "voice", "allow"))
    lab.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["valid", "removed", "replaced", "partial"])
def test_derived_only_plan(inherited_lab: cloud.CampusTransport, case: str) -> None:
    """Discard a read-only projection when the derived source changes during the detail request."""
    lab = inherited_lab
    lab.source_site["networktemplate_id"] = lab.source_sites[0]["networktemplate_id"] = None
    lab.derived = [lab.detail.copy()]

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Keep the organization template and the explicit null reference stable."""
        response = lab.read(uri, query)
        if uri.endswith(f"/networktemplates/{cloud.FLOOR}"):
            if case == "removed":
                lab.derived = []
            elif case == "replaced":
                lab.derived = [{**lab.detail, "id": cloud.NEW}]
            elif case == "partial":
                lab.derived = [{"id": cloud.FLOOR, "org_id": cloud.PROD}]
        return response

    lab.session.mist_get.side_effect = read
    args = {"msp_id": cloud.MSP, "org_id": cloud.PROD, "site_id": cloud.WEST}
    reply = CampusReads(lab.session, lab.identity).run({"op": "campus", "name": "switch_plan", "args": args})
    if case == "valid":
        assert reply["derived_only"] is True and reply["settings"]["networks"] == lab.detail["networks"]
    else:
        assert reply["ok"] is False and "settings" not in reply
    lab.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["success", "revoked", "unsupported", "foreign", "contradiction"])
def test_source_template_plan(
    inherited_lab: cloud.CampusTransport, case: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Allow a read grant but release no settings after revocation or unsupported private fields."""
    lab = inherited_lab
    args = {"msp_id": cloud.MSP, "org_id": cloud.PROD, "site_id": cloud.WEST}

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Revoke the original grant after the detail GET."""
        response = lab.read(uri, query)
        if case == "revoked" and uri.endswith(f"/networktemplates/{cloud.FLOOR}"):
            lab.grant["msp_id"] = cloud.OTHER
        return response

    lab.session.mist_get.side_effect = read
    if case == "unsupported":
        lab.detail["networks"]["users"]["unsupported"] = "PRIVATE-MARKER"
    if case == "foreign":
        lab.detail["org_id"] = cloud.LAB
    if case == "contradiction":
        lab.derived[0]["networks"] = {}
    with caplog.at_level(logging.DEBUG):
        reply = CampusReads(lab.session, lab.identity).run({"op": "campus", "name": "switch_plan", "args": args})
    if case == "success":
        assert reply["ok"] is True and reply["complete"] is False and reply["id"] == cloud.FLOOR
        assert reply["settings"] == {"name": "floor", "networks": lab.detail["networks"]}
    else:
        assert reply["ok"] is False and "settings" not in reply
    assert "PRIVATE-MARKER" not in caplog.text and "10.0.0.0" not in caplog.text
    lab.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["revoked", "late", "assignment", "contradiction", "unsupported", "foreign", "cross"])
def test_discard_lab_prefixes_on_change(inherited_lab: cloud.CampusTransport, case: str) -> None:
    """No partial protection may survive a changed owner, grant, assignment, or derived record."""
    lab = inherited_lab
    detail = f"{cloud.DESTINATION}/{cloud.OTHER}"

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Change the synthetic cloud between the verified reads."""
        response = lab.read(uri, query)
        if (case == "revoked" and uri == cloud.LAB_DERIVED) or (case == "late" and uri == detail):
            lab.grant["msp_id"] = cloud.OTHER
        if case == "assignment" and uri == detail:
            lab.lab_site["networktemplate_id"] = cloud.OTHER
        if case == "cross" and uri == f"/api/v1/sites/{cloud.EAST}/gatewaytemplates/derived":
            lab.lab_site["networktemplate_id"] = None
        return response

    if case == "contradiction":
        lab.lab_derived[0]["networks"] = {}
    if case == "unsupported":
        lab.target[0]["switch_mgmt"] = {}
    if case == "foreign":
        lab.target[0]["org_id"] = cloud.PROD
    lab.session.mist_get.side_effect = read
    args = {"msp_id": cloud.MSP, "org_id": cloud.LAB, "site_id": cloud.EAST}
    reply = CampusReads(lab.session, lab.identity).run({"op": "campus", "name": "template_prefixes", "args": args})
    denied = case not in {"contradiction", "unsupported"}
    assert reply == {"ok": False, "reason": "campus_access_denied" if denied else "campus_read_failed"}
    assert (detail in lab.paths) == (case != "revoked")
    lab.session.mist_post.assert_not_called()


def test_network_projection_releases_only_comparison_fields(caplog: pytest.LogCaptureFixture) -> None:
    """Keep unrelated settings private and explain why a record cannot enter the comparison."""
    source = cloud.CampusTransport()
    source.grant["role"] = "read"
    source.source_networks[0].update(gateway="10.0.0.1", internal_access={"enabled": True})
    source.source_networks[1]["unknown_setting"] = "private-value"
    args = {"msp_id": cloud.MSP, "org_id": cloud.PROD, "site_id": cloud.WEST}
    with caplog.at_level(logging.DEBUG):
        reply = CampusReads(source.session, source.identity).run({"op": "campus", "name": "networks", "args": args})
    assert reply["rows"] == [
        {"id": cloud.OTHER, "name": "users", "vlan_id": 40, "subnet": "10.0.0.0/24", "gateway": "10.0.0.1"}
    ]
    assert reply["blocked"] == [cloud.FLOOR] and reply["complete"] is False
    assert "private-value" not in str(reply) + caplog.text
    assert source.paths[-1] == f"/api/v1/sites/{cloud.WEST}"
    source.session.mist_post.assert_not_called()


@pytest.mark.parametrize("damage", ["proxy", "foreign", "revoked", "total", "denied", "server"])
def test_network_comparison_requires_current_access_and_complete_pages(damage: str) -> None:
    """Drop the inventory on an incomplete page or an access change after the last network GET."""
    source = cloud.CampusTransport()
    args = {"msp_id": cloud.MSP, "org_id": cloud.PROD, "site_id": cloud.WEST}

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Alter the synthetic network response without changing site discovery."""
        response = source.read(uri, query)
        if uri.endswith("/networks"):
            response.proxy_error = damage == "proxy"
            response.status_code = {"denied": 403, "server": 500}.get(damage, 200)
            if damage == "foreign":
                response.data[0]["org_id"] = cloud.LAB
            if damage == "revoked":
                source.grant["msp_id"] = cloud.OTHER
            if damage == "total":
                response.headers["X-Page-Total"] = "201"
        return response

    source.session.mist_get.side_effect = read
    result = CampusReads(source.session, source.identity).run({"op": "campus", "name": "networks", "args": args})
    reason = "campus_access_denied" if damage == "revoked" else "campus_read_failed"
    assert result == {"ok": False, "reason": reason}
    source.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["complete", "revoked", "excess"])
def test_network_page_boundary(case: str) -> None:
    """Check membership again before page two. Never follow the supplied link or truncate a third page."""
    source = cloud.CampusTransport()
    args = {"msp_id": cloud.MSP, "org_id": cloud.PROD, "site_id": cloud.WEST}
    pages = []

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Use the actual SDK page number to serve distinct records."""
        response = source.read(uri, query)
        if not uri.endswith("/networks"):
            return response
        assert query is not None and int(query["limit"]) == 100
        page = int(query["page"])
        pages.append(page)
        response.headers.update({"X-Page-Page": str(page), "X-Page-Total": "201" if case == "excess" else "200"})
        response.next = "unused" if page == 1 else None
        response.data = [
            {"id": str(UUID(int=index)), "org_id": cloud.PROD, "name": f"net-{index}"}
            for index in range(100 * page, 100 * page + 100)
        ]
        if case == "revoked":
            source.grant["msp_id"] = cloud.OTHER
        return response

    source.session.mist_get.side_effect = read
    result = CampusReads(source.session, source.identity).run({"op": "campus", "name": "networks", "args": args})
    if case == "complete":
        assert pages == [1, 2] and result["blocked"] == []
        assert [item["name"] for item in result["rows"]] == [f"net-{index}" for index in range(100, 300)]
    else:
        reason = "campus_access_denied" if case == "revoked" else "campus_read_failed"
        assert pages == [1] and result == {"ok": False, "reason": reason}
    source.session.mist_post.assert_not_called()


@pytest.mark.parametrize("damage", ["foreign", "duplicate", "ambiguous", "role", "bad_mac", "long_mac"])
def test_fabric_withholds_unverified_roles(damage: str) -> None:
    """Reject the full comparison if a page, switch identity, or site becomes ambiguous."""
    source = cloud.CampusTransport()
    if damage == "foreign":
        source.fabric["site_id"] = cloud.EAST
    elif damage == "duplicate":
        source.members.append(dict(source.members[0]))
    elif damage == "ambiguous":
        source.devices[cloud.WEST].append(dict(source.devices[cloud.WEST][0], id=cloud.NEW))
    elif damage == "role":
        source.members[0]["role"] = "invented"
    else:
        source.devices[cloud.WEST][0]["mac"] = "bad" if damage == "bad_mac" else "0" * 100
    assert read_fabric(source) == {"ok": False, "reason": "campus_read_failed"}


def read_fabric(source: cloud.CampusTransport) -> dict[str, object]:
    """Exercise the scoped worker command and forbid any mutation."""
    scope = {"msp_id": cloud.MSP, "org_id": cloud.PROD, "site_id": cloud.WEST}
    reply = CampusReads(source.session, source.identity).run({"op": "campus", "name": "fabric", "args": scope})
    source.session.mist_post.assert_not_called()
    return reply


@pytest.mark.parametrize("stage", ["list", "detail"])
@pytest.mark.parametrize("damage", ["continuation", "denied", "server", "proxy", "total", "revoked"])
def test_incomplete_or_revoked_fabric_read(stage: str, damage: str) -> None:
    """Require current access and one verified response at each site endpoint."""
    source = cloud.CampusTransport()
    path = f"/api/v1/sites/{cloud.WEST}/evpn_topologies"
    target = path if stage == "list" else f"{path}/{cloud.OTHER}"

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Apply simulated transport failures only at the topology boundary."""
        response = source.read(uri, query)
        if uri == target:
            response.next = "unexpected" if damage == "continuation" else None
            response.status_code = {"denied": 403, "server": 500}.get(damage, 200)
            response.proxy_error = damage == "proxy"
            if damage == "total":
                response.headers["X-Page-Total"] = "2"
            if damage == "revoked":
                source.grant["msp_id"] = cloud.NEW
        return response

    source.session.mist_get.side_effect = read
    reason = "campus_access_denied" if damage == "revoked" else "campus_read_failed"
    assert read_fabric(source) == {"ok": False, "reason": reason}
    assert source.paths[-1] == ("/api/v1/self" if damage == "revoked" else target)


@pytest.mark.parametrize(
    "case", ["valid", "foreign", "duplicate", "gateway", "unknown", "secret", "missing", "unmatched", "empty", "null"]
)
def test_private_switch_interfaces(case: str, caplog: pytest.LogCaptureFixture) -> None:
    """Release only selected addresses and their verified network fields."""
    source = cloud.CampusTransport()
    config = {"type": "static", "ip": "10.0.0.17", "netmask": "255.255.255.0", "evpn_anycast": False}
    if case == "secret":
        config["private-marker"] = "hidden"
    network = {"vlan_id": 40, "subnet": "10.0.0.0/24", "notes": "private-marker"}
    switch = source.devices[cloud.WEST][0]
    switch.update(networks={"users": network}, other_ip_configs={"users": config})
    if case == "unmatched":
        switch.pop("mac")
    if case == "null":
        switch["other_ip_configs"] = None
    if case != "missing":
        switch["org_id"] = cloud.LAB if case == "foreign" else cloud.PROD
    choices = {"duplicate": [cloud.FLOOR] * 2, "unknown": [cloud.NEW], "gateway": [cloud.OTHER], "empty": []}
    scope = {
        "msp_id": cloud.MSP,
        "org_id": cloud.PROD,
        "site_id": cloud.WEST,
        "switches": choices.get(case, [cloud.FLOOR]),
    }
    reply = CampusReads(source.session, source.identity).run(
        {"op": "campus", "name": "fabric_interfaces", "args": scope}
    )
    if case == "valid":
        row = {"name": "users", "vlan_id": 40, "subnet": "10.0.0.0/24", "settings": config}
        assert reply["interfaces"] == {cloud.FLOOR: [row]}
    else:
        assert reply["ok"] is False and "interfaces" not in reply
    assert "private-marker" not in str(reply) + caplog.text and "10.0.0.17" not in caplog.text
    source.session.mist_post.assert_not_called()


@pytest.mark.parametrize("case", ["member", "topology", "both", "conflict", "orphan", "duplicate", "null", "vlan"])
def test_private_member_interfaces(case: str, caplog: pytest.LogCaptureFixture) -> None:
    """Require exact membership and agreement before revealing a selected static interface."""
    source = cloud.CampusTransport()
    device = source.devices[cloud.WEST][0]
    device["org_id"] = cloud.PROD
    address = {"type": "static", "ip": "10.0.0.17", "netmask": "/24", "evpn_anycast": True}
    networks = {"users": {"vlan_id": 40, "subnet": "10.0.0.0/24"}}
    settings = {"networks": networks, "other_ip_configs": {"users": address}, "port_config": {"private": {}}}
    configure_overrides(source, settings, case)
    args = {"msp_id": cloud.MSP, "org_id": cloud.PROD, "site_id": cloud.WEST, "switches": [cloud.FLOOR]}
    reply = CampusReads(source.session, source.identity).run(
        {"op": "campus", "name": "fabric_interfaces", "args": args}
    )
    if case in {"member", "topology", "both"}:
        expected = ["device", "member", "topology"] if case == "both" else [case]
        assert reply["interface_sources"] == {cloud.FLOOR: expected}
        assert reply["interfaces"][cloud.FLOOR] == [{"name": "users", **networks["users"], "settings": address}]
    else:
        assert reply["ok"] is False and "interfaces" not in reply
    assert "private" not in str(reply) and "0200000000ab" not in str(reply) + caplog.text
    source.session.mist_post.assert_not_called()


def configure_overrides(source: cloud.CampusTransport, settings: dict[str, object], case: str) -> None:
    """Vary the location of the same interface and introduce one disagreement at a time."""
    if case in {"member", "both", "conflict", "vlan"}:
        source.members[0]["config"] = settings
    if case == "member":
        return
    if case == "both":
        source.devices[cloud.WEST][0].update(settings)
    if case == "vlan":
        source.devices[cloud.WEST][0]["networks"] = {"users": {"vlan_id": 41, "subnet": "10.0.0.0/24"}}
    key = "020000000099" if case == "orphan" else "02:00:00:00:00:AB"
    overrides = {key: None if case == "null" else settings}
    if case == "duplicate":
        overrides["0200000000ab"] = settings
    if case == "conflict":
        overrides[key] = dict(settings, other_ip_configs={})
    source.fabric["switch_configs"] = overrides


@pytest.mark.parametrize("duplicate", [False, True])
def test_private_fabric_links(caplog: pytest.LogCaptureFixture, duplicate: bool) -> None:
    """Accept only reported local peers and never release raw or suggested addresses."""
    caplog.set_level(logging.DEBUG)
    source = cloud.CampusTransport()
    source.members.append({"mac": "0200000000dd", "role": "distribution"})
    peers = ["0200000000cc", "02:00:00:00:00:CC" if duplicate else "0200000000dd"]
    source.members[0].update(esilaglinks=peers, suggested_uplinks=["0200000000dd"])
    scope = {"msp_id": cloud.MSP, "org_id": cloud.PROD, "site_id": cloud.WEST}
    reply = CampusReads(source.session, source.identity).run({"op": "campus", "name": "fabric_plan", "args": scope})
    if duplicate:
        assert reply == {"ok": False, "reason": "campus_read_failed"}
    else:
        assert reply["dependencies"][cloud.OTHER][0] == {
            "device": cloud.FLOOR,
            "role": "border",
            "pod": None,
            "evpn_id": None,
            "peers": [None, None, [2, 3]],
        }
    assert not any(address in str(reply) + caplog.text for address in ("0200000000", "02:00:00:00"))
    source.session.mist_post.assert_not_called()


def test_private_placement_offsets(caplog: pytest.LogCaptureFixture) -> None:
    """Do not release a raw member host even when its subnet extends outside the pool."""
    caplog.set_level(logging.DEBUG)
    source = cloud.CampusTransport()
    source.members[0].update(pods=[3, 1], router_id="192.0.2.9", downlink_ips=["10.1.0.5/31", "10.1.0.7/23"])
    scope = {"msp_id": cloud.MSP, "org_id": cloud.PROD, "site_id": cloud.WEST}
    reply = CampusReads(source.session, source.identity).run({"op": "campus", "name": "fabric_plan", "args": scope})
    member = reply["dependencies"][cloud.OTHER][0]
    assert member["pods"] == [3, 1]
    assert member["placement"]["router"] == "unmapped"
    assert member["placement"]["downlinks"] == [[5, 31], "unmapped"]
    assert not any(host in str(reply) + caplog.text for host in ("192.0.2.9", "10.1.0.5", "10.1.0.7", "0200000000ab"))
    source.session.mist_post.assert_not_called()


def test_private_switch_matches_use_only_reported_addresses(caplog: pytest.LogCaptureFixture) -> None:
    """The normalized address never leaves the worker, including on a successful read."""
    caplog.set_level(logging.DEBUG)
    source = cloud.CampusTransport()
    source.devices[cloud.WEST][0].pop("model")
    source.members[0]["role"] = "none"
    source.devices[cloud.WEST].append({"id": cloud.NEW, "site_id": cloud.WEST, "type": "switch"})
    assert read_fabric(source) == {
        "ok": True,
        "complete": False,
        "site_id": cloud.WEST,
        "topologies": [cloud.OTHER],
        "unmatched": 1,
        "rows": [
            {"id": cloud.FLOOR, "model": None, "topology_id": cloud.OTHER, "role": "none"},
            {"id": cloud.NEW, "model": None, "topology_id": None, "role": None},
        ],
    }
    assert not any(value in caplog.text for value in (cloud.OTHER, cloud.WEST, "0200000000ab", "02:00:00:00:00:AB"))


class Responses:
    """Supply a separate response per read so a test can revoke a grant between pages."""

    def __init__(self) -> None:
        """Record only request paths and synthetic data."""
        self.paths: list[str] = []
        self.profile = PROFILE.copy()
        self.org = {"id": ORG, "msp_id": MSP, "name": "Lab"}
        self.site = {"id": SITE, "org_id": ORG, "name": "West"}
        self.detail = self.site.copy()
        self.devices = [{"id": DEVICE, "site_id": SITE, "type": "gateway", "notes": "private-marker"}]
        self.templates: dict[str, object] = {"gateway": [], "network": [], "site": []}

    def read(self, uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Reject any read that does not belong to this exact MSP."""
        self.paths.append(uri)
        rows = {
            "/api/v1/self": self.profile,
            f"/api/v1/msps/{MSP}/orgs": [self.org],
            f"/api/v1/orgs/{ORG}/sites": [self.site],
            f"/api/v1/sites/{SITE}": self.detail,
            f"/api/v1/sites/{SITE}/devices": self.devices[:100],
            **{f"/api/v1/sites/{SITE}/{kind}templates/derived": value for kind, value in self.templates.items()},
        }
        data = rows[uri]
        if uri.endswith("templates/derived"):
            return SimpleNamespace(status_code=200, proxy_error=False, headers={}, data=data, next=None)
        total = len(data) if isinstance(data, list) else 1
        if uri.endswith("/devices"):
            assert query and query["type"] == "all"
            total = len(self.devices)
            self.profile["privileges"] = []  # A subsequent page must recheck access.
        headers = {"X-Page-Page": "1", "X-Page-Limit": "100", "X-Page-Total": str(total)}
        return SimpleNamespace(status_code=200, proxy_error=False, headers=headers, data=data, next=None)

    def run(self, name: str, args: dict[str, object]) -> dict[str, object]:
        """Send only the command and scope, not an operator identity from the caller."""
        session = Mock(spec=APISession)
        session.mist_get.side_effect = self.read
        result = CampusReads(session, IDENTITY).run({"op": "campus", "name": name, "args": args})
        assert [call[0] for call in session.method_calls] == ["mist_get"] * len(self.paths)
        return result


@pytest.mark.parametrize(
    ("name", "args", "row"),
    [
        ("msps", {}, {"id": MSP, "name": None}),
        ("organizations", {"msp_id": MSP}, {"id": ORG, "name": "Lab"}),
        ("sites", {"msp_id": MSP, "org_id": ORG}, {"id": SITE, "name": "West"}),
        ("devices", SCOPE, {"id": DEVICE, "type": "gateway", "model": None}),
    ],
)
def test_only_projected_rows_cross_the_boundary(
    name: str, args: dict[str, object], row: dict[str, object], caplog: pytest.LogCaptureFixture
) -> None:
    """Keep unrelated settings, identifiers, and account details out of the logs."""
    caplog.set_level(logging.DEBUG)
    source = Responses()
    assert source.run(name, args) == {"ok": True, "rows": [row]}
    assert not any(text in caplog.text for text in (MSP, USER, ORG, SITE, IDENTITY.email, "private-marker"))


@pytest.mark.parametrize("model", [True, 1, "EX4400\n", " EX4400", "private-marker<script>", "A" * 65])
def test_malformed_device_model_withholds_the_page(model: object, caplog: pytest.LogCaptureFixture) -> None:
    """Reject unsafe model labels without exposing other device fields."""
    source = Responses()
    source.devices[0].update(model=model)
    assert source.run("devices", SCOPE) == {"ok": False, "reason": "campus_read_failed"}
    assert "private-marker" not in caplog.text


@pytest.mark.parametrize(
    ("name", "args"),
    [("create", {}), ("msps", SCOPE), ("sites", {}), ("devices", {**SCOPE, "site_id": "../private"})],
)
def test_invalid_scope_stops_before_identity_read(name: str, args: dict[str, object]) -> None:
    """Reject extra, absent, and malformed scope keys before the first GET."""
    source = Responses()
    assert source.run(name, args) == {"ok": False, "reason": "invalid_campus_request"}
    assert source.paths == []


@pytest.mark.parametrize(
    "changes",
    [
        {"id": OTHER},
        {"id": None, "admin_id": USER},
        {"admin_id": OTHER},
        {"two_factor_required": True},
        {"two_factor_required": 1, "two_factor_passed": True},
        {"two_factor_required": True, "two_factor_passed": "true"},
        {"error": "private-marker"},
        {"privileges": [{"scope": "msp", "msp_id": OTHER, "role": "admin"}]},
    ],
)
def test_changed_identity_or_msp_stops_before_organization_read(changes: dict[str, object]) -> None:
    """A direct role or another MSP must not satisfy the selected MSP check."""
    source = Responses()
    source.profile.update(changes)
    assert source.run("devices", SCOPE) == {"ok": False, "reason": "campus_access_denied"}
    assert source.paths == ["/api/v1/self"]


@pytest.mark.parametrize("level", ["org", "site", "detail"])
def test_foreign_scope_stops_before_the_next_get(level: str) -> None:
    """Require both site list membership and current detail ownership."""
    source = Responses()
    getattr(source, level)["id"] = OTHER
    result = source.run("devices", SCOPE)
    assert result["ok"] is False
    assert "rows" not in result
    expected = {"org": f"/msps/{MSP}/orgs", "site": f"/orgs/{ORG}/sites", "detail": f"/sites/{SITE}"}
    assert source.paths[-1] == "/api/v1" + expected[level]


def test_revoked_access_discards_page_one() -> None:
    """Do not read page two after the selected MSP grant disappears."""
    source = Responses()
    source.devices = [{**source.devices[0], "id": str(UUID(int=index))} for index in range(100, 201)]
    assert source.run("devices", SCOPE) == {"ok": False, "reason": "campus_access_denied"}
    assert source.paths[-2:] == [f"/api/v1/sites/{SITE}/devices", "/api/v1/self"]


def test_template_evidence_keeps_explicit_and_derived_ids_separate(caplog: pytest.LogCaptureFixture) -> None:
    """Do not infer inheritance from a missing assignment or an additional derived template."""
    caplog.set_level(logging.DEBUG)
    source = Responses()
    source.detail.update({"gatewaytemplate_id": DEVICE, "sitetemplate_id": None})
    record = {"id": OTHER, "org_id": ORG, "notes": "private-marker"}
    source.templates.update(gateway=[record, {**record, "id": DEVICE}], network=[record])
    assert source.run("templates", SCOPE) == {
        "ok": True,
        "complete": False,
        "rows": [
            {"field": "gatewaytemplate_id", "state": "present", "id": DEVICE, "derived_ids": [OTHER, DEVICE]},
            {"field": "networktemplate_id", "state": "missing", "id": None, "derived_ids": [OTHER]},
            {"field": "routertemplate_id", "state": "missing", "id": None, "derived_ids": None},
            {"field": "sitetemplate_id", "state": "null", "id": None, "derived_ids": []},
        ],
    }
    chain = ["/api/v1/self", f"/api/v1/msps/{MSP}/orgs", f"/api/v1/orgs/{ORG}/sites", f"/api/v1/sites/{SITE}"]
    expected = [
        path for kind in ("gateway", "network", "site") for path in [*chain, f"{chain[-1]}/{kind}templates/derived"]
    ]
    assert source.paths == expected + chain
    assert not any(text in caplog.text for text in (OTHER, DEVICE, SITE, ORG, "private-marker"))


@pytest.mark.parametrize("change", ["grant", "reference", "owner", "proxy"])
def test_template_evidence_discards_changed_scope(change: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Discard the earlier lookups even if the last read changes the available evidence."""
    source = Responses()
    original = source.read

    def changing_read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Change one field after the last derived read and before the final site check."""
        response = original(uri, query)
        if uri.endswith("/sitetemplates/derived"):
            if change == "grant":
                source.profile["privileges"] = []
            elif change == "reference":
                source.detail["networktemplate_id"] = OTHER
            elif change == "owner":
                source.detail["org_id"] = OTHER
            else:
                response.proxy_error = True
        return response

    monkeypatch.setattr(source, "read", changing_read)
    result = source.run("templates", SCOPE)
    assert result["ok"] is False and "rows" not in result
    assert f"/api/v1/sites/{SITE}/sitetemplates/derived" in source.paths


@pytest.mark.parametrize(
    "records",
    [
        {"id": DEVICE, "org_id": ORG},
        [{"id": DEVICE, "org_id": OTHER}],
        [{"id": DEVICE, "org_id": ORG, "site_id": OTHER}],
        [{"id": DEVICE, "org_id": ORG, "error": "private-marker"}],
        [{"id": str(UUID(int=index)), "org_id": ORG} for index in range(1600)],
    ],
)
def test_template_read_rejects_ambiguous_or_oversized_results(records: object) -> None:
    """Never truncate a template list or unwrap an unproven singleton response."""
    source = Responses()
    source.templates["network"] = records
    assert source.run("templates", SCOPE) == {"ok": False, "reason": "campus_read_failed"}


def test_completed_challenge_and_matching_administrator_allow_selection() -> None:
    """Check both identifiers when the profile supplies them, even after MFA."""
    source = Responses()
    source.profile.update({"admin_id": USER, "two_factor_required": True, "two_factor_passed": True})
    assert source.run("msps", {}) == {"ok": True, "rows": [{"id": MSP, "name": None}]}


@pytest.mark.parametrize("count, length", [(1, 257), (250, 256), (2001, 1)])
def test_excess_profile_returns_no_partial_list(count: int, length: int) -> None:
    """Enforce name, serialized byte, and total row limits separately."""
    source = Responses()
    source.profile["privileges"] = [
        {"scope": "msp", "msp_id": str(UUID(int=index)), "role": "read", "msp_name": "A" * length}
        for index in range(1, count + 1)
    ]
    assert source.run("msps", {}) == {"ok": False, "reason": "campus_read_failed"}


@pytest.mark.parametrize("failure", [403, 500, requests.Timeout("private-marker")])
def test_failed_profile_never_returns_raw_data(
    failure: int | requests.Timeout, caplog: pytest.LogCaptureFixture
) -> None:
    """Reject unsuccessful HTTP responses and timeouts without exposing their details."""
    session = Mock(spec=APISession)
    if isinstance(failure, int):
        session.mist_get.return_value = SimpleNamespace(status_code=failure, data=PROFILE, proxy_error=False)
    else:
        session.mist_get.side_effect = failure
    reply = CampusReads(session, IDENTITY).run({"op": "campus", "name": "devices", "args": SCOPE})
    assert reply == {"ok": False, "reason": "campus_read_failed"}
    assert session.mist_get.call_count == 1
    assert "private-marker" not in caplog.text
