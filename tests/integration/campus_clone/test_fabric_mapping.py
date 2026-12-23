"""Check compatible read-only fabric previews against one address mapping."""

import json
import logging
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.interfaces.campus_clone.discovery.evpn.factory import EvpnDiscoveryFactory
from src.interfaces.campus_clone.discovery.evpn.schemas.records.scope import EvpnTopologyScope
from src.interfaces.campus_clone.domain.addressing.address_translation import AddressTranslation
from src.interfaces.campus_clone.planning.addressing.placement.preview import LabPreview, PreviewError
from src.interfaces.campus_clone.planning.composition import NetworkDependencyComposition
from src.interfaces.campus_clone.planning.evpn_options import EvpnOptionsPlanner
from src.interfaces.campus_clone.planning.routing.gateway.planner import GatewayBgpPlanner
from src.interfaces.campus_clone.planning.routing.network import NetworkPreviewPlanner
from src.interfaces.campus_clone.planning.routing.switch_bgp import SwitchBgpError, SwitchBgpPlanner


@pytest.fixture
def template_routing() -> tuple[dict[str, object], dict[str, object]]:
    """Share the same peer and prefix rule across the two template kinds."""
    session = {
        "type": "external",
        "local_as": 64512,
        "networks": ["users"],
        "neighbors": {"10.2.0.1": {"neighbor_as": 64513, "import_policy": "edge"}},
    }
    policy = {"terms": [{"matching": {"prefix": ["10.1.0.128/25"]}, "actions": {"accept": True}}]}
    return session, policy


@pytest.fixture
def campus_templates(template_routing: tuple[dict[str, object], dict[str, object]]) -> dict[str, object]:
    """Use the same network name in separate switch and gateway scopes."""
    session, policy = template_routing
    switch = {
        "bgp_config": {"uplink": session},
        "routing_policies": {"edge": {"terms": [{"name": "edge-in", **policy["terms"][0]}]}},
        "name": "floor",
        "networks": {"users": {"vlan_id": 30, "subnet": "10.1.0.0/24", "gateway": "10.1.0.1"}},
    }
    gateway = {
        "bgp_config": {"transit": {**session, "via": "lan", "bfd_multiplier": 4}},
        "routing_policies": {"edge": policy},
        "name": "branch",
        "type": "spoke",
        "router_id": "10.2.0.2",
        "networks": [{"name": "users", "subnet": "10.2.0.0/24"}],
        "service_policies": [
            {"name": "first", "action": "deny", "services": ["restricted"], "tenants": ["users"]},
            {"name": "second", "action": "allow", "services": ["office"], "tenants": ["users"]},
        ],
    }
    return {
        "network_templates": [switch],
        "gateway_templates": [gateway],
        "services": [
            {"name": "restricted", "type": "custom", "addresses": ["10.2.0.64/26"]},
            {"name": "office", "type": "apps", "apps": ["office365"]},
        ],
    }


def test_gateway_local_tenant_policy(campus_templates: dict[str, object]) -> None:
    """Preserve the rule sequence when one rule names a subset of the network."""
    gateway = campus_templates["gateway_templates"][0]
    gateway["networks"][0]["tenants"] = {"printers": {"addresses": ["10.2.0.14", "10.2.0.128/25"]}}
    gateway["service_policies"][0]["tenants"] = ["printers"]
    preview = LabPreview.build("10.1.0.0/24,10.2.0.0/24", "172.20.0.0/22", "172.20.0.0/24", "")
    result = preview.with_routing(json.dumps({"templates": campus_templates}))
    translated = json.loads(result.routing)["templates"]["gateway_templates"][0]
    assert translated["service_policies"] == gateway["service_policies"]
    assert translated["networks"][0]["tenants"] == {"printers": {"addresses": ["172.20.2.14", "172.20.2.128/25"]}}


def test_device_pairs_keep_template_scope_and_order(
    campus_templates: dict[str, object], caplog: pytest.LogCaptureFixture
) -> None:
    """Check both gateway peers and a switch against the correct template family."""
    caplog.set_level(logging.DEBUG)
    switch = {"type": "switch", "model": "EX4400-48P", "role": "access"}
    gateway = {"type": "gateway", "model": "SRX345"}
    pairs = [
        {
            "source": {**device, "name": f"live-{label}"},
            "destination": {**device, "name": f"lab-{label}"},
            "template": name,
        }
        for device, label, name in (
            (gateway, "west", "branch"),
            (switch, "floor", "floor"),
            (gateway, "east", "branch"),
        )
    ]
    campus_templates["device_pairs"] = pairs
    preview = LabPreview.build("10.1.0.0/24,10.2.0.0/24", "172.20.0.0/22", "172.20.0.0/24", "")
    result = preview.with_routing(json.dumps({"templates": campus_templates}))
    translated = json.loads(result.routing)["templates"]
    assert translated["device_pairs"] == pairs
    assert translated["gateway_templates"][0]["router_id"] == "172.20.2.2"
    assert all(value not in caplog.text + repr(result) for value in ("live-west", "lab-east", "EX4400-48P"))


@pytest.mark.parametrize(
    "change",
    [
        {"model": "EX4100-48P"},
        {"role": "border"},
        {"role": "unknown"},
        {"type": "gateway"},
        {"name": "LIVE-ONE"},
        {"name": "10.2.0.1"},
        {"id": "private-marker"},
        {"model": None},
    ],
)
def test_invalid_device_pair_hides_the_whole_preview(
    campus_templates: dict[str, object], change: dict[str, object]
) -> None:
    """Reject an unsafe pair without returning the caller's private fields."""
    source = {"name": "live-one", "model": "EX4400-48P", "type": "switch", "role": "access"}
    destination = {**source, "name": "lab-one", **change}
    campus_templates["device_pairs"] = [{"source": source, "destination": destination, "template": "floor"}]
    preview = LabPreview.build("10.1.0.0/24,10.2.0.0/24", "172.20.0.0/22", "172.20.0.0/24", "")
    with pytest.raises(PreviewError, match="device") as failure:
        preview.with_routing(json.dumps({"templates": campus_templates}))
    assert failure.value.__context__ is None
    assert "private-marker" not in str(failure.value)
    assert preview.routing == ""


@pytest.mark.parametrize("case", ["missing", "wrong-family", "duplicate", "reverse", "empty", "null", "role"])
def test_device_assignment_must_be_unambiguous(campus_templates: dict[str, object], case: str) -> None:
    """Do not borrow switch templates or reuse either endpoint for a second assignment."""
    source = {"name": "live-a", "model": "SRX345", "type": "gateway"}
    if case == "role":
        source["role"] = "access"
    target = {**source, "name": "lab-a"}
    name = {"wrong-family": "floor", "missing": "unsupplied"}.get(case, "branch")
    pair = {"source": source, "destination": target, "template": name}
    pairs = [pair]
    if case == "duplicate":
        pairs.append({**pair, "source": {**source, "name": "live-b"}})
    if case == "reverse":
        pairs.append({**pair, "source": target, "destination": source})
    campus_templates["device_pairs"] = {"empty": [], "null": None}.get(case, pairs)
    preview = LabPreview.build("10.1.0.0/24,10.2.0.0/24", "172.20.0.0/22", "172.20.0.0/24", "")
    with pytest.raises(PreviewError, match="device"):
        preview.with_routing(json.dumps({"templates": campus_templates}))


@pytest.mark.parametrize(
    "occupied",
    [
        {"switch": ["FLOOR"], "gateway": []},
        {"switch": [], "gateway": ["Branch"]},
        {"switch": []},
        {"switch": [], "gateway": [None]},
        {"switch": [], "gateway": [], "other": []},
        {"switch": ["x", "X"], "gateway": []},
        {"switch": "floor", "gateway": []},
        None,
    ],
)
def test_destination_names_must_be_complete_and_free(campus_templates: dict[str, object], occupied: object) -> None:
    """Reject partial family lists, invalid names, and collisions without disclosing the inventory."""
    campus_templates["destination_names"] = occupied
    preview = LabPreview.build("10.1.0.0/24,10.2.0.0/24", "172.20.0.0/22", "172.20.0.0/24", "")
    with pytest.raises(PreviewError, match="template name") as failure:
        preview.with_routing(json.dumps({"templates": campus_templates}))
    assert failure.value.__context__ is None
    assert "FLOOR" not in str(failure.value)
    assert preview.routing == ""


def test_destination_names_do_not_enter_the_translated_body(campus_templates: dict[str, object]) -> None:
    """Keep switch and gateway namespaces independent and remove supplied inventory from proposals."""
    names = {"switch": ["branch"], "gateway": ["floor", "private-target"]}
    preview = LabPreview.build("10.1.0.0/24,10.2.0.0/24", "172.20.0.0/22", "172.20.0.0/24", "")
    expected = preview.with_routing(json.dumps({"templates": campus_templates}))
    campus_templates["destination_names"] = names
    checked = preview.with_routing(json.dumps({"templates": campus_templates}))
    assert checked.routing == expected.routing
    assert "private-target" not in checked.routing


def test_template_relationships(campus_templates: dict[str, object], caplog: pytest.LogCaptureFixture) -> None:
    """Keep template boundaries, policy order, BFD, VLANs, and subnet offsets in one preview."""
    caplog.set_level(logging.DEBUG)
    text = json.dumps(
        {"templates": campus_templates, "fabric": {"options": {"underlay": {"subnet": "10.2.0.0/26"}}, "networks": []}}
    )
    preview = LabPreview.build("10.1.0.0/24,10.2.0.0/24", "172.20.0.0/22", "172.20.0.0/24", "")
    result = preview.with_routing(text)
    expected = text.replace("10.1.0.", "172.20.1.").replace("10.2.0.", "172.20.2.")
    assert json.loads(result.routing) == json.loads(expected)
    assert all(value not in caplog.text + repr(result) for value in ("office365", "restricted", "172.20.", "10.2."))


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ('"name": "users"', '"name": "other"'),
        ('"edge": {', '"other": {'),
        ('"action": "deny"', '"action": "accept"'),
        ('"tenants": ["users"]', '"tenants": ["missing"]'),
        ('"services": ["office"]', '"services": ["missing"]'),
        ('"name": "office"', '"name": "restricted"'),
        ('"apps": ["office365"]', '"apps": ["office365", "office365"]'),
        ('"apps": ["office365"]', '"apps": []'),
        ('"type": "apps"', '"type": "urls"'),
        ('"addresses": ["10.2.0.64/26"]', '"addresses": [null]'),
        ('"addresses": ["10.2.0.64/26"]', '"addresses": ["10.2.0.64/26", "10.2.0.64/26"]'),
        ('"name": "second"', '"name": "first"'),
        ('"type": "spoke"', '"type": "other"'),
        ('"type": "apps"', '"type": "custom"'),
        ('"vlan_id": 30', '"vlan_id": true'),
        ('"vlan_id": 30', '"vlan_id": 30, "name": "override"'),
        ('"accept": true', '"next_term": true'),
        ('"router_id": "10.2.0.2"', '"router_id": null'),
        ("10.2.0.64/26", "10.3.0.64/26"),
        ('"via": "lan"', '"via": "lan", "auth_key": "private-value"'),
    ],
)
def test_block_invalid_template(campus_templates: dict[str, object], before: str, after: str) -> None:
    """Do not resolve a missing local reference against a different template or expose partial results."""
    text = json.dumps({"templates": campus_templates})
    preview = LabPreview.build("10.1.0.0/24,10.2.0.0/24", "172.20.0.0/22", "172.20.0.0/24", "")
    with pytest.raises(PreviewError, match="template") as caught:
        preview.with_routing(text.replace(before, after, 1))
    assert caught.value.__context__ is None
    assert "private-value" not in str(caught.value)
    assert preview.routing == ""


@pytest.mark.parametrize(
    "section",
    [
        None,
        {},
        {"services": []},
        {"switches": []},
        {"network_templates": {"name": "wrong shape"}},
        {"network_templates": [{"name": "floor", "networks": []}]},
        {"network_templates": [{"name": "floor", "networks": {"users": {"subnet": "10.1.0.0/24"}}}]},
        {"gateway_templates": [{"name": "edge", "additional_config_cmds": ["private-value"]}]},
        {"gateway_templates": [{"name": "{{branch}}", "router_id": "10.1.0.1"}]},
    ],
)
def test_bad_template_section_blocks_fabric(section: object) -> None:
    """A valid EVPN section must not hide an invalid or unsupported template."""
    fabric = {"options": {"underlay": {"subnet": "10.1.0.0/25"}}, "networks": []}
    preview = LabPreview.build("10.1.0.0/24", "192.0.2.0/23", "192.0.2.0/24", "")
    with pytest.raises(PreviewError, match="template") as caught:
        preview.with_routing(json.dumps({"fabric": fabric, "templates": section}))
    assert "private-value" not in str(caught.value)
    assert preview.routing == ""


def test_discovered_topology_options_feed_the_incomplete_preview() -> None:
    """Translate supported options from the validated topology response without writes."""
    org_id = "11111111-2222-4333-8444-555555555555"
    topology_id = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
    source = {"underlay": {"subnet": "10.10.0.0/24"}, "vs_instances": {"guest": {"networks": ["guest"]}}}
    response = SimpleNamespace(
        status_code=200,
        data={"id": topology_id, "org_id": org_id, "switches": [], "evpn_options": source},
    )
    read = Mock(return_value=response)
    discovery = EvpnDiscoveryFactory.build(Mock(), read, Mock())
    detail = discovery.read_detail(object(), EvpnTopologyScope(org_id, topology_id, False, None))
    assert detail.options.status == "available"
    assert detail.options.configuration == (
        b'{"underlay":{"subnet":"10.10.0.0/24"},"vs_instances":{"guest":{"networks":["guest"]}}}'
    )
    mapping = AddressTranslation("10.10.0.0/24", "192.0.2.0/24")
    preview = EvpnOptionsPlanner().preview(json.loads(detail.options.configuration), mapping.translate_subnet)
    assert preview.options == {
        "underlay": {"subnet": "192.0.2.0/24"},
        "vs_instances": {"guest": {"networks": ["guest"]}},
    }
    assert preview.complete is False
    assert read.call_count == 1

    dependencies = NetworkDependencyComposition.preview(
        json.loads(detail.options.configuration),
        (
            {"name": "guest", "routed_for_networks": ["campus"]},
            {"name": "campus", "routed_for_networks": ["guest", "services"]},
        ),
    )
    assert dependencies.networks == ("guest", "campus")
    assert dependencies.missing == ("services",)
    assert dependencies.edges == (("guest", "campus"), ("campus", "guest"), ("campus", "services"))
    assert dependencies.complete is False
    assert dependencies.write_authorized is False


def test_fabric_previews_keep_two_switch_peers_and_policy_names() -> None:
    """Translate a shared underlay and retain both peer relationships without authorizing writes."""
    fabric = {
        "underlay": {"subnet": "10.10.0.0/24", "as_base": 65000},
        "vs_instances": {"guest": {"networks": ["guest"]}},
    }
    switches = (
        {
            "type": "external",
            "local_as": 65001,
            "bfd_minimum_interval": 350,
            "import_policy": "campus_in",
            "neighbors": {"10.10.0.2": {"neighbor_as": 65002, "export_policy": "campus_out"}},
        },
        {
            "type": "external",
            "local_as": 65002,
            "bfd_minimum_interval": 350,
            "import_policy": "campus_in",
            "neighbors": {"10.10.0.1": {"neighbor_as": 65001, "export_policy": "campus_out"}},
        },
    )
    original = deepcopy((fabric, switches))
    mapping = AddressTranslation("10.10.0.0/24", "192.0.2.0/24")
    fabric_preview = EvpnOptionsPlanner().preview(fabric, mapping.translate_subnet)
    switch_previews = tuple(SwitchBgpPlanner().preview(item, mapping.translate_address) for item in switches)

    assert fabric_preview.options == {
        "underlay": {"subnet": "192.0.2.0/24", "as_base": 65000},
        "vs_instances": {"guest": {"networks": ["guest"]}},
    }
    assert switch_previews[0].configuration == {
        **switches[0],
        "neighbors": {"192.0.2.2": {"neighbor_as": 65002, "export_policy": "campus_out"}},
    }
    assert switch_previews[1].configuration == {
        **switches[1],
        "neighbors": {"192.0.2.1": {"neighbor_as": 65001, "export_policy": "campus_out"}},
    }
    assert (fabric, switches) == original
    assert fabric_preview.complete is False
    assert all(not preview.complete and not preview.write_authorized for preview in switch_previews)


def test_network_gateway_and_bgp_neighbor_use_the_same_mapping() -> None:
    """Keep the gateway and BGP peer relationship in the read-only previews."""
    mapping = AddressTranslation("10.10.0.0/24", "192.0.2.0/24")
    network = {"name": "handoff", "subnet": "10.10.0.0/24", "gateway": "10.10.0.1"}
    bgp = {"type": "external", "local_as": 65001, "neighbors": {"10.10.0.1": {"neighbor_as": 65002}}}
    network_preview = NetworkPreviewPlanner().preview(network, mapping.translate_subnet, mapping.translate_address)
    bgp_preview = SwitchBgpPlanner().preview(bgp, mapping.translate_address)
    assert network_preview.network["subnet"] == "192.0.2.0/24"
    assert network_preview.network["gateway"] == "192.0.2.1"
    assert bgp_preview.configuration["neighbors"] == {"192.0.2.1": {"neighbor_as": 65002}}
    assert network_preview.complete is False
    assert network_preview.write_authorized is False
    assert bgp_preview.complete is False
    assert bgp_preview.write_authorized is False


def test_dual_gateway_previews_keep_peer_and_policy_relationships() -> None:
    """Translate both gateway peers and preserve their BFD and policy settings."""
    mapping = AddressTranslation("10.10.0.0/24", "192.0.2.0/24")
    gateways = (
        {
            "via": "lan",
            "type": "external",
            "local_as": 65001,
            "bfd_minimum_interval": 350,
            "import_policy": "campus_in",
            "neighbors": {"10.10.0.2": {"neighbor_as": 65002, "export_policy": "campus_out"}},
        },
        {
            "via": "lan",
            "type": "external",
            "local_as": 65002,
            "bfd_minimum_interval": 350,
            "import_policy": "campus_in",
            "neighbors": {"10.10.0.1": {"neighbor_as": 65001, "export_policy": "campus_out"}},
        },
    )
    original = deepcopy(gateways)
    previews = tuple(GatewayBgpPlanner().preview(gateway, mapping.translate_address) for gateway in gateways)
    assert previews[0].configuration == {
        **gateways[0],
        "neighbors": {"192.0.2.2": {"neighbor_as": 65002, "export_policy": "campus_out"}},
    }
    assert previews[1].configuration == {
        **gateways[1],
        "neighbors": {"192.0.2.1": {"neighbor_as": 65001, "export_policy": "campus_out"}},
    }
    assert gateways == original
    assert all(not preview.complete and not preview.write_authorized for preview in previews)


def test_unmapped_bgp_peer_stops_the_switch_preview() -> None:
    """Reject an incomplete mapping rather than retain the production peer."""
    mapping = AddressTranslation("10.10.0.0/24", "192.0.2.0/24")
    source = {"type": "external", "local_as": 65001, "neighbors": {"10.11.0.1": {"neighbor_as": 65002}}}
    with pytest.raises(SwitchBgpError):
        SwitchBgpPlanner().preview(source, mapping.translate_address)
