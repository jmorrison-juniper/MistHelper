"""Verify that network previews preserve address relationships without authorizing writes."""

import json
from copy import deepcopy
from dataclasses import replace

import pytest

from src.interfaces.campus_clone.discovery.site.devices.behavior.switch_interfaces import SwitchInterfaces
from src.interfaces.campus_clone.domain.addressing.address_translation import AddressTranslation
from src.interfaces.campus_clone.domain.selection import SiteScope
from src.interfaces.campus_clone.planning.addressing.placement.preview import FabricPool, PreviewError
from src.interfaces.campus_clone.planning.composition import (
    AssignedTemplate,
    GatewayPairComposition,
    NetworkDependencyComposition,
)
from src.interfaces.campus_clone.planning.composition.networks import NetworkReport
from src.interfaces.campus_clone.planning.composition.services import TemplateServers
from src.interfaces.campus_clone.planning.composition.templates import GatewayInterface, TemplatePlanner
from src.interfaces.campus_clone.planning.routing.network import (
    NetworkPreviewError,
    NetworkPreviewPlanner,
    StaticRoutes,
)
from src.interfaces.campus_clone.planning.routing.network_source import AggregateRoutes
from src.interfaces.campus_clone.planning.routing.schema import NetworkDependencyResolver
from tests.support.campus import cloud


@pytest.mark.parametrize("origins", [None, [], ["device", "device"], ["topology", "device"], ["other"], "member"])
def test_invalid_interface_origin(origins: object) -> None:
    """An explicit empty map still requires one or more ordered, unique origins."""
    reply = {"interfaces": {cloud.FLOOR: []}, "interface_sources": {cloud.FLOOR: origins}}
    with pytest.raises(ValueError, match="source"):
        SwitchInterfaces.report(reply, (cloud.FLOOR,))


@pytest.mark.parametrize("mask", [None, "/64"])
@pytest.mark.parametrize("anycast", [None, False, True])
def test_switch_interface_translation(mask: str | None, anycast: bool | None) -> None:
    """Preserve explicit flags, mask presence, and the IPv6 offset without retaining a source host."""
    settings: dict[str, object] = {"type6": "static", "ip6": "fd00::17"}
    if mask is not None:
        settings["netmask6"] = mask
    if anycast is not None:
        settings["evpn_anycast"] = anycast
    row = {"name": "users", "vlan_id": 40, "subnet6": "fd00::/64", "settings": settings}
    interfaces = SwitchInterfaces.parse({cloud.FLOOR: [row]}, (cloud.FLOOR,))
    settings["ip6"] = "fd00::20"
    target = {"name": "users", "vlan_id": 40, "subnet6": "fd10::/64"}
    result = interfaces.translate([target], {"fd00::/64": "fd10::/64"})
    assert result == {cloud.FLOOR: {"users": {**settings, "ip6": "fd10::17"}}}


@pytest.mark.parametrize("case", ["missing", "extra", "mask", "mode", "host", "mapping", "target", "unused"])
def test_switch_dual_stack_refusal(case: str) -> None:
    """Refuse a partial interface even when the IPv4 host and VLAN match."""
    settings = {"type": "static", "ip": "10.0.0.17", "type6": "static", "ip6": "fd00::17"}
    row = {"name": "users", "vlan_id": 40, "subnet": "10.0.0.0/24", "subnet6": "fd00::/64", "settings": settings}
    target = {"name": "users", "vlan_id": 40, "subnet": "172.20.1.0/24", "subnet6": "fd10::/64"}
    mapping = {"10.0.0.0/24": "172.20.1.0/24", "fd00::/64": "fd10::/64"}
    if case == "missing":
        del row["subnet6"]
    if case == "extra":
        row["subnet4"] = "10.0.0.0/24"
    if case == "unused":
        row["settings"] = {"type": "static", "ip": "10.0.0.17"}
    if case == "mapping":
        del mapping["fd00::/64"]
    if case == "target":
        target["subnet6"] = "fd20::/64"
    settings.update({"mask": {"netmask6": "/63"}, "mode": {"type6": "dhcp"}, "host": {"ip6": "fd01::17"}}.get(case, {}))
    with pytest.raises(ValueError, match="switch|interface"):
        interfaces = SwitchInterfaces.parse({cloud.FLOOR: [row]}, (cloud.FLOOR,))
        interfaces.translate([target], mapping)


@pytest.mark.parametrize(
    "change",
    [
        {"netmask": "/25"},
        {"netmask": []},
        {"netmask": None},
        {"type": "dhcp"},
        {"ip": "10.1.0.17"},
        {"ip6": "fd00::1"},
        {"evpn_anycast": 1},
        {"evpn_anycast": None},
        {"secondary_ips": []},
        {"unexpected": "private-marker"},
    ],
)
def test_invalid_switch_interface(change: dict[str, object]) -> None:
    """An incomplete or unsupported interface must not enter the reviewed plan."""
    settings = {"type": "static", "ip": "10.0.0.17", **change}
    row = {"name": "users", "vlan_id": 40, "subnet": "10.0.0.0/24", "settings": settings}
    with pytest.raises(ValueError) as failure:
        SwitchInterfaces.parse({cloud.FLOOR: [row]}, (cloud.FLOOR,))
    assert "private-marker" not in str(failure.value)


@pytest.mark.parametrize("case", ["duplicate", "unknown", "ambiguous", "count", "fields", "not-list"])
def test_switch_interface_boundaries(case: str) -> None:
    """Do not collapse duplicate VLANs, ambiguous networks, or an unverified device into the report."""
    settings = {"type": "static", "ip": "10.0.0.17"}
    row = {"name": "users", "vlan_id": 40, "subnet": "10.0.0.0/24", "settings": settings}
    rows = {
        "duplicate": [row, {**row, "name": "other"}],
        "count": [row] * 257,
        "fields": [{**row, "secret": "private-marker"}],
        "not-list": {},
    }
    targets = [{"name": "users", "vlan_id": 40, "subnet": "172.20.1.0/24"}]
    if case == "ambiguous":
        targets.append({**targets[0], "name": "USERS"})
    identifier = cloud.OTHER if case == "unknown" else cloud.FLOOR
    with pytest.raises(ValueError) as failure:
        interfaces = SwitchInterfaces.parse({identifier: rows.get(case, [row])}, (cloud.FLOOR,))
        interfaces.translate(targets, {"10.0.0.0/24": "172.20.1.0/24"})
    assert "private-marker" not in str(failure.value)


@pytest.mark.parametrize(
    "profile",
    [
        None,
        {"mode": "access"},
        {"mode": "access", "port_network": "Users"},
        {"mode": "access", "port_network": "users", "voip_network": "missing"},
        {"mode": "access", "port_network": "users", "networks": ["users"]},
        {"mode": "access", "port_network": "users", "disabled": 1},
        {"mode": "access", "port_network": "users", "port_auth": "dot1x"},
        {"mode": "access", "port_network": "users", "ui_evpntopo_id": cloud.FLOOR},
        {"mode": "dynamic", "rules": []},
        {"mode": "trunk", "networks": []},
        {"mode": "trunk", "networks": ["users", "users"]},
        {"mode": "trunk", "networks": ["users", "missing"]},
        {"mode": "trunk", "networks": ["users"], "all_networks": True},
        {"mode": "trunk", "networks": ["users"], "all_networks": 0},
        {"mode": "trunk", "networks": ["users"], "port_network": "missing"},
    ],
)
def test_invalid_port_profile_blocks_whole_template(profile: object) -> None:
    """Never return a partial profile map to the selected comparison."""
    profiles = {"desk": {"mode": "access", "port_network": "users"}, "floor-link": profile}
    with pytest.raises(ValueError):
        AssignedTemplate.checked(cloud.FLOOR, "network_templates", {**cloud.TRANSLATED, "port_usages": profiles}, [])


@pytest.mark.parametrize("case", ["system", "profile", "network", "vlan", "limit", "empty", "maximum"])
def test_switch_profile_identity(case: str) -> None:
    """Resolve local names exactly and preserve even an explicit empty map."""
    template = deepcopy(cloud.TRANSLATED)
    access = {"mode": "access", "port_network": "users"}
    profiles = {f"desk-{index}": access for index in range(256 if case in ("limit", "maximum") else 1)}
    if case in ("system", "profile", "limit"):
        profiles[{"system": "UPLINK", "profile": "Desk-0", "limit": "extra"}[case]] = access
    if case in ("network", "vlan"):
        template["networks"]["USERS" if case == "network" else "voice"] = {"vlan_id": 41 if case == "network" else 40}
    template["port_usages"] = {} if case == "empty" else profiles
    if case in ("empty", "maximum"):
        plan = AssignedTemplate.checked(cloud.FLOOR, "network_templates", template, [])
        assert plan.record() == template
    else:
        with pytest.raises(ValueError):
            AssignedTemplate.checked(cloud.FLOOR, "network_templates", template, [])


@pytest.mark.parametrize(
    "settings",
    [
        {"vrf_config": {"enabled": 1}},
        {"vrf_config": {"enabled": True, "unknown": 1}},
        {"vrf_instances": None},
        {"vrf_instances": {"users": None}},
        {"vrf_instances": {"users": {"networks": []}}},
        {"vrf_instances": {"foreign": {"networks": ["users"]}}},
        {"vrf_instances": {"users": {"networks": ["users", "unknown"]}}},
        {"vrf_instances": {"users": {"networks": ["users", "users"]}}},
        {"vrf_instances": {"users": {"networks": ["users"], "aggregate_routes": None}}},
        {"aggregate_routes": {}},
        {"evpn_auto_loopback_subnet": "10.2.0.0/24"},
        {"vrf_instances": {"users": {"networks": ["users"], "evpn_auto_loopback_subnet": "10.0.0.1/24"}}},
        {"vrf_instances": {"users": {"networks": ["users"], "evpn_auto_loopback_subnet": "0.0.0.0/0"}}},
        {"vrf_instances": {"users": {"networks": ["users"], "evpn_auto_loopback_subnet6": "10.2.0.0/24"}}},
        {"vrf_instances": {"users": {"networks": ["users"], "evpn_auto_loopback_subnet6": None}}},
        {"vrf_instances": {"users": {"networks": ["users"], "extra_routes6": {"::/0": {"via": "10.0.0.1"}}}}},
    ],
)
def test_invalid_switch_instances(settings: dict[str, object]) -> None:
    """Reject an incomplete routing boundary before the private worker returns a template."""
    with pytest.raises(ValueError):
        AssignedTemplate.checked(cloud.FLOOR, "network_templates", {**cloud.TRANSLATED, **settings}, [])


@pytest.mark.parametrize(
    "routes",
    [
        {"0.0.0.0/0": {}},
        {"172.20.1.1/25": {}},
        {"2001:db8::/64": {}},
        {"172.20.1.0/25": None},
        {"172.20.1.0/25": {"via": "172.20.1.1"}},
        {"172.20.1.0/25": {"discard": 0}},
        {"172.20.1.0/25": {"metric": True}},
        {"172.20.1.0/25": {"metric": 1.0}},
        {"172.20.1.0/25": {"preference": -1}},
        {"172.20.1.0/25": {"metric": 4294967296}},
    ],
)
def test_invalid_aggregate_routes(routes: object) -> None:
    """Refuse ambiguous destinations and settings before the worker releases a projection."""
    instances = {"users": {"networks": ["users"], "aggregate_routes": routes}}
    with pytest.raises(ValueError):
        AssignedTemplate.checked(cloud.FLOOR, "network_templates", {**cloud.TRANSLATED, "vrf_instances": instances}, [])


@pytest.mark.parametrize("other", ["10.2.0.0/24", "10.2.0.0/25", "10.2.0.0/23"])
def test_overlapping_vrf_loopbacks(other: str) -> None:
    """Do not merge conflicting VRF infrastructure claims, even in a single manual source block."""
    networks = {"users": {"vlan_id": 40}, "voice": {"vlan_id": 41}}
    instances = {
        "users": {"networks": ["users"], "evpn_auto_loopback_subnet": "10.2.0.0/24"},
        "voice": {"networks": ["voice"], "evpn_auto_loopback_subnet": other},
    }
    record = {"name": "floor", "networks": networks, "vrf_instances": instances}
    planner = GatewayPairComposition((("10.2.0.0/23", "172.20.2.0/23"),))
    with pytest.raises(ValueError, match="overlaps"):
        planner.preview(json.dumps({"templates": {"network_templates": [record]}}))


@pytest.mark.parametrize(
    "fields",
    [
        {"dns_servers": None},
        {"dns_servers": "10.0.0.53"},
        {"ntp_servers": ["time.example.invalid"]},
        {"ntp_servers": ["{{time}}"]},
        {"dns_servers": ["fe80::1%en0"]},
        {"dns_servers": ["010.0.0.53"]},
        {"dns_servers": [True]},
        {"dns_servers": ["10.0.0.53"] * 257},
        {"dns_suffix": ["domain..invalid"]},
        {"dns_suffix": ["bad-." + "a" * 64]},
        {"dns_suffix": ["{{domain}}"]},
        {"dns_suffix": ["10.0.0.1"]},
        {"dns_suffix": ["lab.invalid\n"]},
        {"dnsOverride": False},
        {"ntpOverride": True},
    ],
)
def test_invalid_switch_servers(fields: dict[str, object]) -> None:
    """Refuse unresolved, misplaced, and malformed settings before the source projection."""
    with pytest.raises(ValueError):
        AssignedTemplate.checked(cloud.FLOOR, "network_templates", {**cloud.TRANSLATED, **fields}, [])


@pytest.mark.parametrize("key", ["ntpOverride", "dnsOverride"])
@pytest.mark.parametrize("value", [None, 0, 1, "false"])
def test_invalid_gateway_server_flag(key: str, value: object) -> None:
    """Never promote an integer or string to a gateway override."""
    template = {"name": "edge", "type": "standalone", "ntp_servers": [], key: value}
    with pytest.raises(ValueError):
        AssignedTemplate.checked(cloud.FLOOR, "gateway_templates", template, [])


@pytest.mark.parametrize("bad", ["10.0.0.53", "2001:db8::53", "time.invalid"])
def test_server_mapping_requires_new_host_in_same_family(bad: str) -> None:
    """Do not accept an unchanged server, a different address family, or a resolver dependency."""
    servers = TemplateServers.read({"dns_servers": ["10.0.0.53"]})
    with pytest.raises(ValueError):
        servers.translate(lambda _: bad)


@pytest.mark.parametrize(
    "change",
    [
        {"type": "local"},
        {"type6": None},
        {"type6": "relay", "servers6": ["2001:db8::1"]},
        {"serversv6": []},
        {"servers": []},
        {"servers": ["10.0.0.1", "10.0.0.1"]},
        {"servers": [f"10.0.0.{index}" for index in range(1, 34)]},
        {"servers": ["2001:db8::1"]},
        {"servers": ["relay.invalid"]},
        {"servers": ["{{address}}"]},
        {"server_id_override": 0},
        {"fixed_bindings": {}},
        {"options": {}},
    ],
)
def test_invalid_gateway_relay(change: dict[str, object]) -> None:
    """Never accept local service or unverified settings even under a disabled map."""
    subnet = {"name": "users", "subnet": "10.0.0.0/24"}
    relay = {"type": "relay", "type6": "none", "servers": ["10.0.0.7"], **change}
    template = {"name": "edge", "networks": [subnet], "dhcpd_config": {"enabled": False, "users": relay}}
    with pytest.raises(ValueError):
        AssignedTemplate.checked(cloud.FLOOR, "gateway_templates", template, [])


@pytest.mark.parametrize("case", ["valid", "missing", "alias", "mode", "override", "subnet", "unmapped", "flag"])
def test_ipv6_only_gateway_relay(case: str) -> None:
    """Keep explicit IPv4 disablement and never infer the local server default."""
    network = {"name": "users", "subnet6": "2001:db8:1::/64"}
    networks = [network, {**network, "name": "Users"}] if case == "alias" else [network]
    relay = {"type": "none", "type6": "relay", "serversv6": ["2001:db8:1::7"]}
    if case == "mode":
        del relay["type"]
    if case == "override":
        relay["server_id_override"] = False
    if case == "subnet":
        del network["subnet6"]
    if case == "unmapped":
        relay["serversv6"] = ["2001:db8:2::7"]
    config = {"enabled": 0 if case == "flag" else False, "other" if case == "missing" else "users": relay}
    template = {"name": "edge", "networks": networks, "dhcpd_config": config}
    document = json.dumps({"templates": {"gateway_templates": [template]}})
    planner = GatewayPairComposition((("2001:db8:1::/64", "fd00::/64"),))
    if case != "valid":
        with pytest.raises(ValueError):
            planner.preview(document)
        return
    result = json.loads(planner.preview(document))["templates"]["gateway_templates"][0]
    assert result["dhcpd_config"] == {"enabled": False, "users": {**relay, "serversv6": ["fd00::7"]}}


@pytest.mark.parametrize("name", ["*", "users?", "users[01]", "＊", "ENABLED"])
def test_gateway_relay_requires_literal_network(name: str) -> None:
    """A matching record cannot turn a selector or a reserved flag into a local network."""
    local = {"name": name, "subnet": "10.0.0.0/24"}
    relay = {"type": "relay", "type6": "none", "servers": ["10.0.0.8"]}
    with pytest.raises(TemplateServers.RelayError):
        TemplateServers.read({"networks": [local], "dhcpd_config": {"enabled": True, name: relay}})


def test_gateway_relay_snapshot() -> None:
    """Neither a source edit nor a destination edit can change the reviewed server sequence."""
    local = {"name": "Users", "subnet": "10.0.0.0/24"}
    hosts = ["10.0.0.8", "10.0.0.7"]
    relay = {"type": "relay", "type6": "none", "servers": hosts}
    servers = TemplateServers.read({"networks": [local], "dhcpd_config": {"enabled": False, "Users": relay}})
    hosts.clear()
    translate = AddressTranslation("10.0.0.0/24", "172.20.1.0/24").translate_address
    first = servers.translate(translate)
    first["dhcpd_config"]["Users"]["servers"].reverse()
    translated = servers.translate(translate)
    expected = {"type": "relay", "type6": "none", "servers": ["172.20.1.8", "172.20.1.7"]}
    assert translated == {"dhcpd_config": {"enabled": False, "Users": expected}}
    assert servers.exclusions() == {"10.0.0.8/32", "10.0.0.7/32"}


def test_template_server_snapshot() -> None:
    """Keep IPv6 exclusions and an explicit empty suffix list independent of both mutable documents."""
    values = ["2001:db8:1::53"]
    servers = TemplateServers.read({"dns_servers": values, "dns_suffix": []})
    values.clear()
    route = AddressTranslation("2001:db8:1::/64", "fd00:1::/64")
    result = servers.translate(route.translate_address)
    assert result == {"dns_servers": ["fd00:1::53"], "dns_suffix": []}
    assert servers.exclusions() == {"2001:db8:1::53/128"}


def test_manual_loopback_fabric_overlap() -> None:
    """Do not accept a shared fabric endpoint as a switch infrastructure allocation."""
    instance = {"networks": ["users"], "evpn_auto_loopback_subnet": "10.2.0.0/24"}
    record = {"name": "floor", "networks": {"users": {"vlan_id": 40}}, "vrf_instances": {"users": instance}}
    fabric = {"options": {}, "networks": [{"name": "voice", "subnet": "10.2.0.128/25"}]}
    planner = GatewayPairComposition((("10.2.0.0/24", "172.20.2.0/24"),))
    with pytest.raises(ValueError, match="overlaps"):
        planner.preview(json.dumps({"fabric": fabric, "templates": {"network_templates": [record]}}))


def test_aggregate_route_snapshot() -> None:
    """Preserve nullable attributes and an explicit empty family without sharing a response object."""
    attributes = {"discard": True, "metric": 4294967295, "preference": None}
    record = {"aggregate_routes": {"10.0.0.0/25": attributes}, "aggregate_routes6": {}}
    routes = AggregateRoutes.read(record)
    attributes.clear()
    translated = routes.translate(lambda _: "172.20.1.0/25")
    expected = {"discard": True, "metric": 4294967295, "preference": None}
    assert translated == {"aggregate_routes": {"172.20.1.0/25": expected}, "aggregate_routes6": {}}


def test_aggregate_route_collision() -> None:
    """A translator must not collapse distinct aggregates into one lab route."""
    routes = AggregateRoutes.read({"aggregate_routes": {"10.0.0.0/25": {}, "10.0.0.128/25": {}}})
    with pytest.raises(ValueError, match="same lab destination"):
        routes.translate(lambda _: "172.20.1.0/25")
    with pytest.raises(ValueError, match="aggregate route destination"):
        routes.translate(lambda _: "172.20.1.0/24")
    with pytest.raises(ValueError, match="aggregate route map"):
        AggregateRoutes.read({"aggregate_routes6": None})


@pytest.mark.parametrize("size", [0, 256, 257])
def test_aggregate_route_bound(size: int) -> None:
    """Preserve an explicit empty table and every allowed route without truncation."""
    routes = {f"10.0.{index // 256}.{index % 256}/32": {} for index in range(size)}
    instances = {"users": {"networks": ["users"], "aggregate_routes": routes}}
    template = {**cloud.TRANSLATED, "vrf_instances": instances}
    if size <= 256:
        plan = AssignedTemplate.checked(cloud.FLOOR, "network_templates", template, [])
        assert plan.record()["vrf_instances"] == instances
    else:
        with pytest.raises(ValueError):
            AssignedTemplate.checked(cloud.FLOOR, "network_templates", template, [])


@pytest.mark.parametrize(
    "name,second",
    [
        ("red", {"networks": ["voice"]}),
        ("BLUE", {"networks": ["users"]}),
        ("red", {"networks": ["users"], "extra_routes": {}}),
        ("red", {"networks": ["users"], "aggregate_routes6": {}}),
        ("red", {"networks": ["users"], "evpn_auto_loopback_subnet": "10.2.0.0/24"}),
        ("{{vrf}}", {"networks": ["users"]}),
    ],
)
def test_invalid_gateway_instance_membership(name: str, second: dict[str, object]) -> None:
    """Reject cross-instance membership, ambiguous names, variables, and switch-only fields."""
    instances = {"blue": {"networks": ["voice"]}, name: second}
    networks = [{"name": "users", "subnet": "10.0.0.0/24"}, {"name": "voice", "vlan_id": 60}]
    record = {"name": "edge", "networks": networks, "vrf_instances": instances}
    with pytest.raises(ValueError):
        AssignedTemplate.checked(cloud.FLOOR, "gateway_templates", record, [])


@pytest.mark.parametrize("empty", [False, True])
def test_gateway_instance_membership(empty: bool) -> None:
    """Keep ordered member lists and explicit false independent of later source edits."""
    members = ["voice", "users"]
    settings = {"enabled": False}
    instances = {} if empty else {"blue": {"networks": members}}
    networks = [{"name": "users", "subnet": "10.0.0.0/24"}, {"name": "voice", "vlan_id": 60}]
    record = {"name": "edge", "networks": networks, "vrf_config": settings, "vrf_instances": instances}
    planner = TemplatePlanner(str, lambda _: "192.0.2.0/24", NetworkDependencyComposition.require_all)
    result = planner.preview({"gateway_templates": [record]})["gateway_templates"][0]
    members.reverse()
    settings["enabled"] = True
    assert result["vrf_config"]["enabled"] is False
    assert result["vrf_instances"] == ({} if empty else {"blue": {"networks": ["voice", "users"]}})


@pytest.mark.parametrize("case", ["network", "maximum", "excess"])
def test_switch_instance_membership_limit(case: str) -> None:
    """Do not accept an ambiguous network or truncate an excess member list."""
    networks = {f"lan-{index}": {"vlan_id": index + 1} for index in range(257 if case == "excess" else 256)}
    networks["lan-0"]["subnet"] = "10.0.0.0/24"
    if case == "network":
        networks["LAN-1"] = networks.pop("lan-2")
    instances = {name: {"networks": [name]} for name in networks}
    record = {"name": "floor", "networks": networks, "vrf_instances": instances}
    if case == "maximum":
        assert AssignedTemplate.checked(cloud.FLOOR, "network_templates", record, []).record() == record
    else:
        with pytest.raises(ValueError):
            AssignedTemplate.checked(cloud.FLOOR, "network_templates", record, [])


@pytest.mark.parametrize(
    "change",
    [
        {"enabled": 1},
        {"enabled": None},
        {"all_networks": 0},
        {"all_networks": True},
        {"enable_ip_source_guard": "false"},
        {"enable_arp_spoof_check": 0},
        {"unknown": False},
        {"networks": []},
        {"networks": "users"},
        {"networks": ["users", "users"]},
        {"networks": ["Users"]},
        {"networks": ["{{vlan}}"]},
        {"networks": ["users", "missing"]},
    ],
)
def test_invalid_snooping(change: dict[str, object]) -> None:
    """Keep disabled settings subject to the same scope and type checks."""
    controls = {"enabled": False, "all_networks": False, "networks": ["users"], **change}
    with pytest.raises(ValueError):
        AssignedTemplate.checked(cloud.FLOOR, "network_templates", {**cloud.TRANSLATED, "dhcp_snooping": controls}, [])


@pytest.mark.parametrize("case", ["enabled", "all_networks", "networks", "null", "vlan", "name", "gateway"])
def test_snooping_scope(case: str) -> None:
    """Do not infer local scope from missing flags, duplicate VLANs, or the wrong template family."""
    template = deepcopy(cloud.TRANSLATED)
    controls = {"enabled": True, "all_networks": False, "networks": ["users"]}
    controls.pop(case, None)
    if case in ("name", "vlan"):
        template["networks"]["USERS" if case == "name" else "voice"] = {"vlan_id": 41 if case == "name" else 40}
    if case == "gateway":
        template = {"name": "edge", "networks": [{"name": "users", "subnet": "10.0.0.0/24"}]}
    template["dhcp_snooping"] = None if case == "null" else controls
    with pytest.raises(ValueError):
        AssignedTemplate.checked(
            cloud.FLOOR, "gateway_templates" if case == "gateway" else "network_templates", template, []
        )


@pytest.mark.parametrize(
    "settings", [{"isolation": True}, {"isolation": True, "isolation_vlan_id": "3070"}, {"isolation": 0}]
)
def test_switch_isolation_requires_verified_uplink(settings: dict[str, object]) -> None:
    """An isolation flag cannot establish the extra VLAN and uplink dependencies."""
    template = deepcopy(cloud.TRANSLATED)
    template["networks"]["users"].update(settings)
    with pytest.raises(ValueError):
        AssignedTemplate.checked(cloud.FLOOR, "network_templates", template, [])


@pytest.mark.parametrize("enabled", [False, True])
def test_snooping_snapshot(enabled: bool) -> None:
    """The proposal must retain ordered membership and distinguish false from an absent flag."""
    template = deepcopy(cloud.TRANSLATED)
    template["networks"]["voice"] = {"vlan_id": 60, "isolation": False}
    controls = {
        "enabled": enabled,
        "all_networks": False,
        "networks": ["voice", "users"],
        "enable_ip_source_guard": False,
    }
    template["dhcp_snooping"] = controls
    expected = deepcopy(controls)
    planner = TemplatePlanner(str, lambda _: "192.0.2.0/24", NetworkDependencyComposition.require_all)
    result = planner.preview({"network_templates": [template]})["network_templates"][0]
    controls["networks"].reverse()
    controls["enabled"] = not enabled
    assert result["dhcp_snooping"] == expected
    assert result["networks"]["voice"]["isolation"] is False
    assert "isolation" not in result["networks"]["users"]
    assert result["networks"]["users"]["subnet"] == "192.0.2.0/24"


def test_supplied_profile_snapshot() -> None:
    """A later change to the supplied trunk must not change the translated proposal."""
    trunk = {"mode": "trunk", "networks": ["users", "voice"]}
    template = deepcopy(cloud.TRANSLATED)
    template["networks"]["voice"] = {"vlan_id": 60}
    template["port_usages"] = {"floor-link": trunk}
    planner = TemplatePlanner(str, lambda _: "192.0.2.0/24", NetworkDependencyComposition.require_all)
    result = planner.preview({"network_templates": [template]})["network_templates"][0]
    trunk["networks"].reverse()
    assert result["port_usages"]["floor-link"]["networks"] == ["users", "voice"]
    assert result["networks"]["users"]["subnet"] == "192.0.2.0/24"


@pytest.mark.parametrize(
    "settings",
    [
        None,
        {},
        {"type": "dhcp", "ip": "192.0.2.5", "netmask": "/24"},
        {"type": "static", "ip": "192.0.2.5", "netmask": "/25"},
        {"type": "static", "ip": "198.51.100.5", "netmask": "/24"},
        {"type": "static", "ip": "192.0.2.5", "netmask": "/24", "notes": "private"},
        {"type": "static", "ip": "192.0.2.5", "netmask": "/24", "ip6": "fd00::5"},
    ],
)
def test_gateway_interface_requires_local_static_network(settings: object) -> None:
    """An address in another mapped network is not valid for the requested interface."""
    networks = [{"name": "lan", "subnet": "192.0.2.0/24"}, {"name": "wan", "subnet": "198.51.100.0/24"}]
    with pytest.raises(ValueError):
        GatewayInterface.read({"networks": networks, "ip_configs": {"lan": settings}})


@pytest.mark.parametrize(
    "secondary",
    [
        None,
        [1],
        ["192.0.2.5/24"],
        ["192.0.2.6/25"],
        ["192.0.2.7/24"] * 2,
        ["198.51.100.7"],
        ["198.51.100.7/026"],
        ["198.51.100.7/26", "198.51.100.9/25"],
        ["198.51.100.7/26", "198.51.100.7/26"],
        ["2001:db8::1/64"],
    ],
)
def test_gateway_interface_rejects_invalid_secondary(secondary: object) -> None:
    """Reject duplicate hosts, ambiguous boundaries and noncanonical secondary addresses."""
    settings = {"type": "static", "ip": "192.0.2.5", "netmask": "/24", "secondary_ips": secondary}
    with pytest.raises(ValueError):
        GatewayInterface.read(
            {"networks": [{"name": "lan", "subnet": "192.0.2.0/24"}], "ip_configs": {"lan": settings}}
        )


def test_gateway_secondary_rejects_other_network() -> None:
    """A secondary subnet cannot take a different interface's named address range."""
    networks = [{"name": "lan", "subnet": "192.0.2.0/24"}, {"name": "wan", "subnet": "198.51.100.0/24"}]
    settings = {"type": "static", "ip": "192.0.2.5", "netmask": "24", "secondary_ips": ["198.51.100.9/24"]}
    with pytest.raises(ValueError):
        GatewayInterface.read({"networks": networks, "ip_configs": {"lan": settings}})


@pytest.mark.parametrize("names", [[], ["LAN"], ["lan", "LAN"]])
def test_gateway_interface_requires_unambiguous_name(names: list[str]) -> None:
    """Do not infer the local assignment from the only available prefix."""
    networks = [{"name": name, "subnet": "192.0.2.0/24"} for name in names]
    settings = {"type": "static", "ip": "192.0.2.5", "netmask": "24"}
    with pytest.raises(ValueError):
        GatewayInterface.read({"networks": networks, "ip_configs": {"lan": settings}})


@pytest.mark.parametrize("case", ["mode", "mask", "subnet", "host", "extra", "secondary", "mapping"])
def test_gateway_dual_stack_refusal(case: str) -> None:
    """Reject an incomplete family without releasing the other host or borrowing a subnet."""
    settings = {
        "type": "static",
        "ip": "192.0.2.5",
        "netmask": "24",
        "type6": "static",
        "ip6": "fd00::5",
        "netmask6": "64",
    }
    network = {"name": "lan", "subnet": "192.0.2.0/24", "subnet6": "fd00::/64"}
    if case == "subnet":
        del network["subnet6"]
    if case == "secondary":
        settings = {"type6": "static", "ip6": "fd00::5", "netmask6": "64", "secondary_ips": []}
    settings.update(
        {
            "mode": {"type6": "dhcp"},
            "mask": {"netmask6": "/60"},
            "host": {"ip6": "fd01::5"},
            "extra": {"ip4": "192.0.2.6"},
        }.get(case, {})
    )
    target = {"name": "lan", "subnet": "198.51.100.0/24", "subnet6": "fd10::/64"}
    if case == "mapping":
        (interface,) = GatewayInterface.read({"networks": [network], "ip_configs": {"lan": settings}})
        with pytest.raises(ValueError, match="translated gateway"):
            interface.translate(target, {"192.0.2.0/24": "198.51.100.0/24", "fd00::/64": "fd20::/64"}.__getitem__)
        return
    with pytest.raises(ValueError):
        GatewayInterface.read({"networks": [network], "ip_configs": {"lan": settings}})


def test_gateway_interface_translation_preserves_order() -> None:
    """The translated secondary list must not sort by address or change the source."""
    settings = {"type": "static", "ip": "192.0.2.5", "netmask": "24", "secondary_ips": ["192.0.2.9/24", "192.0.2.6/24"]}
    network = {"name": "lan", "subnet": "192.0.2.0/24"}
    (interface,) = GatewayInterface.read({"networks": [network], "ip_configs": {"lan": settings}})
    subnet = AddressTranslation("192.0.2.0/24", "198.51.100.0/24").translate_subnet
    result = interface.translate({"name": "lan", "subnet": "198.51.100.0/24"}, subnet)
    assert result == {**settings, "ip": "198.51.100.5", "secondary_ips": ["198.51.100.9/24", "198.51.100.6/24"]}
    assert settings["secondary_ips"] == ["192.0.2.9/24", "192.0.2.6/24"]
    with pytest.raises(ValueError):
        interface.translate(network, subnet)
    with pytest.raises(ValueError):
        interface.translate({"name": "wan", "subnet": "198.51.100.0/24"}, subnet)


@pytest.mark.parametrize(
    "routes",
    [
        None,
        [],
        {"users": {"via": "10.0.0.1"}},
        {"{{prefix}}": {"via": "10.0.0.1"}},
        {"10.0.0.1/24": {"via": "10.0.0.1"}},
        {"::/0": {"via": "2001:db8::1"}},
        {"0.0.0.0/0": {"via": "2001:db8::1"}},
        {"0.0.0.0/0": {"via": "10.0.0.1", "discard": False}},
        {"0.0.0.0/0": {"via": "{{hop}}"}},
        {"0.0.0.0/0": {}},
        {f"10.{index // 256}.{index % 256}.0/24": {"via": "10.0.0.1"} for index in range(257)},
    ],
)
def test_static_routes_require_exact_settings(routes: object) -> None:
    """Reject ambiguous, incompatible, or unbounded settings before a worker releases them."""
    with pytest.raises(ValueError, match="static route|network subnet|network gateway"):
        StaticRoutes.read({"extra_routes": routes})


@pytest.mark.parametrize("target", ["10.0.0.0/25", "172.20.1.0/24", "172.20.1.0/25"])
def test_static_route_translation_keeps_both_destinations(target: str) -> None:
    """Reject source reuse, resizing, and the collapse of two prefixes into one."""
    table = {prefix: {"via": "10.0.0.2"} for prefix in ("10.0.0.0/25", "10.0.0.128/25")}
    routes = StaticRoutes.read({"extra_routes": table})
    with pytest.raises(ValueError, match="static route"):
        routes.translate(lambda _: target, lambda _: "172.20.1.2")


def test_static_routes_preserve_empty_family_and_default_selector() -> None:
    """A default route protects the next hop without excluding all lab addresses."""
    records = {"extra_routes": {}, "extra_routes6": {"::/0": {"via": "2001:db8::2"}}}
    routes = StaticRoutes.read(records)
    assert routes.exclusions() == {"2001:db8::2/128"}
    assert routes.translate(str, lambda _: "fd00::2") == {
        "extra_routes": {},
        "extra_routes6": {"::/0": {"via": "fd00::2"}},
    }
    with pytest.raises(ValueError, match="next hop"):
        routes.translate(str, str)


def network_reply() -> dict[str, object]:
    """Return only the fields that may cross the private worker boundary."""
    return {
        "ok": True,
        "complete": False,
        "org_id": cloud.PROD,
        "site_id": cloud.WEST,
        "rows": [{"id": cloud.FLOOR, "name": "users", "subnet6": "2001:db8:1::/64"}],
        "blocked": [cloud.OTHER],
    }


def test_inventory_dependencies_include_disconnected_cycles() -> None:
    """A complete report must include isolated components in the original order."""
    records = (("guest", ("missing",)), ("voice", ("servers",)), ("servers", ("voice",)))
    preview = NetworkDependencyResolver.resolve_all(records)
    assert preview.networks == ("guest", "voice", "servers")
    assert preview.edges == (("guest", "missing"), ("voice", "servers"), ("servers", "voice"))
    assert preview.missing == ("missing",)
    with pytest.raises(ValueError, match="Invalid network dependency input"):
        NetworkDependencyResolver.resolve_all((*records, records[0]))


def test_network_comparison_distinguishes_families_and_missing_vlans() -> None:
    """Report an IPv6 conflict and an unsupported ID without claiming site use or a VLAN match."""
    scope = SiteScope(cloud.PROD, cloud.WEST)
    source = NetworkReport.parse(network_reply(), scope)
    lab = {"id": cloud.NEW, "name": "Users", "subnet": "10.0.0.0/8", "subnet6": "2001:db8::/32"}
    reply = dict(network_reply(), org_id=cloud.LAB, site_id=cloud.EAST, rows=[lab], blocked=[])
    lines = source.compare(NetworkReport.parse(reply, SiteScope(cloud.LAB, cloud.EAST)))
    assert "Source network users conflicts with the lab: name, IPv6." in lines
    assert f"Source blocked network {cloud.OTHER}: unsupported or invalid settings." in lines
    assert "users" not in repr(source)


@pytest.mark.parametrize(
    "change",
    [
        {"site_id": cloud.EAST},
        {"org_id": cloud.LAB},
        {"complete": 0},
        {"ok": 1},
        {"blocked": [cloud.FLOOR]},
        {"rows": [{"id": cloud.NEW, "name": "guest", "gateway": "10.0.0.1"}]},
        {"rows": [{"id": cloud.NEW, "name": "guest"}, {"id": cloud.FLOOR, "name": "GUEST"}]},
        {"rows": [{"name": "voice"}]},
        {"blocked": ["invalid"]},
        {"private": "unexpected"},
    ],
)
def test_network_report_rejects_changed_evidence(change: dict[str, object]) -> None:
    """Do not show a partial or mismatched worker reply."""
    with pytest.raises(ValueError):
        NetworkReport.parse(network_reply() | change, SiteScope(cloud.PROD, cloud.WEST))


@pytest.mark.parametrize("virtual", [True, False])
def test_discovered_ipv6_exclusions_and_transitive_routes(virtual: bool) -> None:
    """Reserve a lab network, a topology range, and operator protection before translating a cyclic pair."""
    first = {"id": cloud.NEW, "name": "edge", "routed_for_networks": ["users"]}
    second = {
        "id": cloud.FLOOR,
        "name": "users",
        "subnet6": "2001:db8:1::/64",
        "gateway6": "2001:db8:1::9",
        "routed_for_networks": ["edge"],
    }
    unrelated = {"id": cloud.OTHER, "name": "unselected", "subnet6": "2001:db8:2::/64"}
    source = NetworkReport.parse(
        dict(network_reply(), rows=[first, second, unrelated], blocked=[]), SiteScope(cloud.PROD, cloud.WEST)
    )
    lab = {"id": cloud.NEW, "name": "lab", "subnet6": "fd00:0:0:1::/64"}
    reply = dict(network_reply(), org_id=cloud.LAB, site_id=cloud.EAST, rows=[lab], blocked=[])
    target = NetworkReport.parse(reply, SiteScope(cloud.LAB, cloud.EAST))
    settings = {"vs_instances": {"blue": {"networks": ["edge"]}}} if virtual else {}
    pool = FabricPool("fd00::/62", "fd00::/64")
    devices = FabricPool.DeviceInputs(("edge",), ())
    result = pool.translate(settings, (source, target), {"fd00:0:0:2::/64", "192.0.2.0/24"}, devices=devices)
    assert result.prefixes == (("2001:db8:1::/64", "fd00:0:0:3::/64"),)
    assert json.loads(result.routing)["fabric"]["options"] == settings
    records = json.loads(result.routing)["fabric"]["networks"]
    assert [item["name"] for item in records] == ["edge", "users"]
    assert records[1]["gateway6"] == "fd00:0:0:3::9" and records[1]["routed_for_networks"] == ["edge"]
    with pytest.raises(PreviewError, match="missing network"):
        pool.translate({}, (source, target), set(), devices=FabricPool.DeviceInputs(("missing",), ()))


@pytest.mark.parametrize("component", ["fabric_topology", "networks"])
def test_comparison_alone_does_not_authorize_a_pool(component: str) -> None:
    """Optional fields must not silently enable a different inventory read."""
    assert FabricPool.optional((component,), "", "") is None
    with pytest.raises(PreviewError, match="Fabric topology and Networks"):
        FabricPool.optional((component,), "172.20.0.0/22", "172.20.0.0/24")


@pytest.mark.parametrize("body", [b"", b'{"name":"users",'], ids=["empty", "truncated"])
def test_empty_body_and_malformed_json_stop_network_report(body: bytes) -> None:
    """Neither comparison nor allocation can treat a damaged record as a network without references."""
    scope = SiteScope(cloud.PROD, cloud.WEST)
    source = NetworkReport.parse(dict(network_reply(), blocked=[]), scope)
    damaged = replace(source, rows=(replace(source.rows[0], settings=body),))
    lab = NetworkReport((), (), "0" * 64)
    with pytest.raises(json.JSONDecodeError) as error:
        damaged.compare(lab)
    assert error.value.pos == len(body)
    pool = FabricPool("fd00::/62", "fd00::/64")
    with pytest.raises(json.JSONDecodeError) as failed:
        pool.translate({"vs_instances": {"blue": {"networks": ["users"]}}}, (damaged, lab), set())
    assert failed.value.pos == len(body)


def test_dependency_preview_traverses_references_without_authorizing_writes() -> None:
    """Keep transitive, missing, and cyclic references in the partial preview."""
    records = (
        ("guest", ("campus",)),
        ("campus", ("guest", "services")),
        ("unrelated", ()),
    )
    preview = NetworkDependencyResolver.resolve(("guest",), records)
    assert preview.networks == ("guest", "campus")
    assert preview.missing == ("services",)
    assert preview.edges == (("guest", "campus"), ("campus", "guest"), ("campus", "services"))
    assert preview.complete is False
    assert preview.write_authorized is False
    assert "guest" not in repr(preview)


def test_dependency_preview_reports_a_missing_root() -> None:
    """Do not treat an absent root as an empty dependency graph."""
    preview = NetworkDependencyResolver.resolve(("missing",), ())
    assert preview.networks == ()
    assert preview.missing == ("missing",)
    assert preview.edges == ()


@pytest.mark.parametrize("family", ["bgp", "policy"])
def test_device_network_rejects_invalid_container(family: str) -> None:
    """Reject a missing definition instead of accepting it as an empty reference list."""
    gateways = {"inside": None} if family == "bgp" else {}
    policies = {"edge": None} if family == "policy" else {}
    with pytest.raises(ValueError, match="Invalid gateway BGP settings|Invalid routing policy"):
        NetworkDependencyComposition.routing_names(gateways, policies)


def test_dependency_composition_keeps_one_root_across_virtual_switches() -> None:
    """Keep shared network references once without treating the result as complete."""
    options = {"vs_instances": {"one": {"networks": ["guest"]}, "two": {"networks": ["guest"]}}}
    preview = NetworkDependencyComposition.preview(options, ({"name": "guest"},))
    assert preview.networks == ("guest",)
    assert preview.missing == ()
    assert preview.complete is False
    assert preview.write_authorized is False


def test_dependency_composition_enforces_the_total_root_reference_limit() -> None:
    """Count repeated references across switches before the root limit is applied."""
    names = [f"network-{number}" for number in range(5000)]
    options = {"vs_instances": {"one": {"networks": names}, "two": {"networks": names}}}
    preview = NetworkDependencyComposition.preview(options, ())
    assert len(preview.missing) == 5000
    names.append("extra")
    with pytest.raises(ValueError, match="Invalid EVPN virtual-switch networks"):
        NetworkDependencyComposition.preview(options, ())


def test_dependency_composition_enforces_the_total_link_limit() -> None:
    """Reject the combined reference count when individually valid records exceed the limit."""
    names = [f"network-{number}" for number in range(5001)]
    records = ({"name": "one", "routed_for_networks": names}, {"name": "two", "routed_for_networks": names})
    with pytest.raises(ValueError, match="Invalid network dependency records"):
        NetworkDependencyComposition.preview({}, records)


@pytest.mark.parametrize(
    ("options", "records"),
    [
        ({"vs_instances": {"one": {"networks": ["{{name}}"]}}}, ()),
        ({"unknown": "private-value"}, ()),
        ({"vs_instances": {}}, [{"name": "guest"}]),
        ({"vs_instances": {}}, ({"name": "guest", "unknown": 1},)),
    ],
)
def test_dependency_composition_rejects_unverified_input(options: object, records: object) -> None:
    """Reject unsupported options and network records before a dependency report."""
    with pytest.raises(ValueError):
        NetworkDependencyComposition.preview(options, records)


@pytest.mark.parametrize(
    ("roots", "records"),
    [
        (("guest", "guest"), ()),
        (("{{name}}",), ()),
        (("guest",), (("guest", ()), ("guest", ()))),
        (("guest",), (("guest", ("other", "other")),)),
        (("guest",), (("guest", ("192.0.2.0/24",)),)),
        (("guest",), (("guest", ["other"]),)),
        (("guest",), (("guest", ("other",) * 10001),)),
    ],
)
def test_dependency_preview_rejects_ambiguous_or_unbounded_input(roots: object, records: object) -> None:
    """Refuse invalid references without exposing their values."""
    with pytest.raises(ValueError, match="Invalid network dependency input"):
        NetworkDependencyResolver.resolve(roots, records)


@pytest.mark.parametrize(
    ("source", "expected", "source_pool", "destination_pool"),
    [
        (
            {"name": "users", "vlan_id": 25, "subnet": "10.1.0.0/24", "gateway": "10.1.0.1"},
            {"name": "users", "vlan_id": 25, "subnet": "192.0.2.0/24", "gateway": "192.0.2.1"},
            "10.1.0.0/24",
            "192.0.2.0/24",
        ),
        (
            {"name": "users", "subnet6": "2001:db8:1::/64", "gateway6": "2001:db8:1::1"},
            {"name": "users", "subnet6": "2001:db8:2::/64", "gateway6": "2001:db8:2::1"},
            "2001:db8:1::/64",
            "2001:db8:2::/64",
        ),
        (
            {"name": "users", "isolation": True, "disallow_mist_services": False},
            {"name": "users", "isolation": True, "disallow_mist_services": False},
            "10.1.0.0/24",
            "192.0.2.0/24",
        ),
        (
            {"name": "users", "routed_for_networks": ["campus", "services"]},
            {"name": "users", "routed_for_networks": ["campus", "services"]},
            "10.1.0.0/24",
            "192.0.2.0/24",
        ),
        (
            {"name": "users", "routed_for_networks": []},
            {"name": "users", "routed_for_networks": []},
            "10.1.0.0/24",
            "192.0.2.0/24",
        ),
        (
            {
                "name": "users",
                "internal_access": {"enabled": False},
                "internet_access": {"enabled": True, "restricted": False, "create_simple_service_policy": True},
            },
            {
                "name": "users",
                "internal_access": {"enabled": False},
                "internet_access": {"enabled": True, "restricted": False, "create_simple_service_policy": True},
            },
            "10.1.0.0/24",
            "192.0.2.0/24",
        ),
        (
            {"name": "users", "internal_access": {}, "internet_access": {}},
            {"name": "users", "internal_access": {}, "internet_access": {}},
            "10.1.0.0/24",
            "192.0.2.0/24",
        ),
    ],
)
def test_preview_preserves_network_relationships(
    source: dict[str, object], expected: dict[str, object], source_pool: str, destination_pool: str
) -> None:
    """Keep the original input and map the subnet and gateway to the same offsets."""
    original = deepcopy(source)
    mapping = AddressTranslation(source_pool, destination_pool)
    preview = NetworkPreviewPlanner().preview(source, mapping.translate_subnet, mapping.translate_address)
    assert preview.network == expected
    assert source == original
    assert preview.complete is False
    assert preview.write_authorized is False
    assert source_pool not in repr(preview)


@pytest.mark.parametrize(
    "source",
    [
        {"name": "users", "gateway": "10.1.0.1"},
        {"name": "users", "subnet": "10.1.0.0/24", "gateway": "10.2.0.1"},
        {"name": "users", "subnet": "10.1.0.1/24"},
        {"name": "users", "subnet6": "10.1.0.0/24"},
        {"name": "users", "vlan_id": True},
        {"name": "users", "vlan_id": "{{ vlan }}"},
        {"name": "users", "isolation": 1},
        {"name": "users", "disallow_mist_services": "false"},
        {"name": "users", "internal_access": None},
        {"name": "users", "internal_access": {"enabled": 1}},
        {"name": "users", "internal_access": {"unknown": True}},
        {"name": "users", "internet_access": {"enabled": "true"}},
        {"name": "users", "internet_access": {"nat": {}}},
        {"name": "users", "internet_access": {"destination_nat": {}}},
        {"name": "users", "internet_access": {"static_nat": {}}},
        {"name": "users", "internet_access": {"create_simple_service_policy": 0}},
        {"name": "users", "routed_for_networks": "campus"},
        {"name": "users", "routed_for_networks": [""]},
        {"name": "users", "routed_for_networks": ["{{ network }}"]},
        {"name": "users", "routed_for_networks": ["192.0.2.1"]},
        {"name": "users", "routed_for_networks": ["192.0.2.0/24"]},
        {"name": "users", "routed_for_networks": [1]},
        {"name": "users", "routed_for_networks": ["campus"] * 10001},
        {"name": "users", "unknown": "private-value"},
        {"name": "{{ site }}"},
        {"name": ""},
        {},
    ],
)
def test_invalid_or_unsupported_input_fails_before_translation(source: dict[str, object]) -> None:
    """Reject incomplete, ambiguous, or unsupported source fields before translation."""
    calls: list[str] = []

    def translate(value: str) -> str:
        calls.append(value)
        return value

    with pytest.raises(NetworkPreviewError):
        NetworkPreviewPlanner().preview(source, translate, translate)
    assert calls == []


def test_preview_does_not_share_routing_references_with_the_source() -> None:
    """Keep the original reference list separate from the preview."""
    source = {"name": "users", "routed_for_networks": ["campus"]}
    preview = NetworkPreviewPlanner().preview(source, lambda value: value, lambda value: value)
    references = preview.network["routed_for_networks"]
    assert isinstance(references, list)
    references.append("services")
    assert source["routed_for_networks"] == ["campus"]
    assert preview.complete is False
    assert preview.write_authorized is False


def test_preview_does_not_share_access_settings_with_the_source() -> None:
    """Keep nested policy flags separate from the source record."""
    source = {"name": "users", "internal_access": {"enabled": True}}
    preview = NetworkPreviewPlanner().preview(source, lambda value: value, lambda value: value)
    access = preview.network["internal_access"]
    assert isinstance(access, dict)
    access["enabled"] = False
    assert source["internal_access"] == {"enabled": True}
    assert preview.write_authorized is False


def test_dual_stack_preview_translates_both_families() -> None:
    """Translate both families without changing either gateway offset."""
    ipv4 = AddressTranslation("10.1.0.0/24", "192.0.2.0/24")
    ipv6 = AddressTranslation("2001:db8:1::/64", "2001:db8:2::/64")

    def subnet(value: str) -> str:
        return (ipv6 if ":" in value else ipv4).translate_subnet(value)

    def address(value: str) -> str:
        return (ipv6 if ":" in value else ipv4).translate_address(value)

    source = {
        "name": "users",
        "subnet": "10.1.0.0/24",
        "gateway": "10.1.0.1",
        "subnet6": "2001:db8:1::/64",
        "gateway6": "2001:db8:1::1",
    }
    preview = NetworkPreviewPlanner().preview(source, subnet, address)
    assert preview.network == {
        "name": "users",
        "subnet": "192.0.2.0/24",
        "gateway": "192.0.2.1",
        "subnet6": "2001:db8:2::/64",
        "gateway6": "2001:db8:2::1",
    }
    assert preview.write_authorized is False


@pytest.mark.parametrize(
    ("translated_subnet", "translated_gateway"),
    [
        ("10.1.0.0/24", "10.1.0.1"),
        ("192.0.2.0/25", "192.0.2.1"),
        ("2001:db8:2::/64", "2001:db8:2::1"),
        ("192.0.2.0/24", "192.0.2.2"),
        ("192.0.2.0/24", "192.0.3.1"),
    ],
)
def test_invalid_translation_fails(translated_subnet: str, translated_gateway: str) -> None:
    """Reject overlapping, resized, cross-family, and offset-changing translations."""
    source = {"name": "users", "subnet": "10.1.0.0/24", "gateway": "10.1.0.1"}
    with pytest.raises(NetworkPreviewError):
        NetworkPreviewPlanner().preview(source, lambda _: translated_subnet, lambda _: translated_gateway)


def test_translation_error_does_not_expose_private_details(caplog: pytest.LogCaptureFixture) -> None:
    """Discard exception details from the injected address translator."""

    def fail(_: str) -> str:
        raise ValueError("private-configuration")

    with pytest.raises(NetworkPreviewError) as raised:
        NetworkPreviewPlanner().preview({"name": "users", "subnet": "10.1.0.0/24"}, fail, fail)
    assert "private-configuration" not in str(raised.value)
    assert raised.value.__context__ is None
    assert "private-configuration" not in caplog.text
