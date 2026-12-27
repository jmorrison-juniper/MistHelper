"""Verify that EVPN option previews preserve supported source intent."""

import logging
from copy import deepcopy

import pytest

from src.interfaces.campus_clone.domain.addressing.address_translation import AddressTranslation
from src.interfaces.campus_clone.planning.evpn_options import EvpnOptionsError, EvpnOptionsPlanner, EvpnOptionsPreview
from src.mist.access.auth.operator.worker.campus.staging.inventory.generation import PortRoles


@pytest.mark.parametrize(
    "other,status",
    [
        ({}, "unavailable"),
        ({"port_config": {}}, "none reported"),
        ({"port_config": {"ge-0/0/0": {"usage": "default"}}}, "none reported"),
        ({"port_config": {"xe-0/0/0": {"usage": "evpn_downlink"}}}, "different"),
        ({"port_config": {"ge-0/0/0-2": {"usage": "evpn_uplink"}}}, "unsupported"),
        ({"port_config": None}, "unsupported"),
        ({"port_config": {f"et-0/0/{index}": {"usage": "default"} for index in range(257)}}, "unsupported"),
    ],
)
def test_direct_port_evidence(other: dict[str, object], status: str) -> None:
    """An empty map must not prove that an absent or unsupported map also lacks roles."""
    empty = PortRoles.read({"port_config": {}})
    assert empty.compare(PortRoles.read(other)) == status


@pytest.mark.parametrize(
    "change,status",
    [
        ({"description": "private"}, "matching"),
        ({"ae_idx": 1}, "different"),
        ({"esilag": False}, "different"),
        ({"usage": "another-trunk"}, "different"),
        ({"usage": "{{trunk}}"}, "unsupported"),
        ({"ae_idx": False}, "unsupported"),
        ({"ae_idx": None}, "unsupported"),
        ({"aggregated": 1}, "unsupported"),
        ({"esilag": "true"}, "unsupported"),
        ({"usage": "evpn_downlink"}, "unsupported"),
        ({"dynamic_usage": "dynamic"}, "unsupported"),
    ],
)
def test_aggregate_port_roles(change: dict[str, object], status: str) -> None:
    """Compare aggregate identity without disclosing private usage names or descriptions."""
    row = {"usage": "private-trunk", "aggregated": True, "ae_idx": 0, "esilag": True}
    source = PortRoles.read({"port_config": {"xe-0/0/0": row}})
    row.update(change)
    lab = PortRoles.read({"port_config": {"xe-0/0/0": row}})
    assert source.compare(lab) == status
    assert "private" not in repr(source)


def test_direct_port_order() -> None:
    """A port move changes the role map, but a different response order does not."""
    ports = {"xe-0/0/1": {"usage": "evpn_uplink"}, "xe-0/0/2": {"usage": "evpn_downlink"}}
    source = PortRoles.read({"port_config": ports})
    assert source.compare(PortRoles.read({"port_config": dict(reversed(ports.items()))})) == "matching"
    ports["xe-0/0/3"] = ports.pop("xe-0/0/1")
    assert source.compare(PortRoles.read({"port_config": ports})) == "different"


def test_preview_preserves_bgp_and_translates_prefixes() -> None:
    source = {
        "auto_loopback_subnet": "10.1.0.0/24",
        "core_as_border": True,
        "routed_at": "edge",
        "overlay": {"as": 65001},
        "underlay": {"as_base": 65002, "subnet": "10.1.0.0/24", "use_ipv6": False},
    }
    original = deepcopy(source)
    mapping = AddressTranslation("10.1.0.0/24", "192.0.2.0/24")
    result = EvpnOptionsPlanner().preview(source, mapping.translate_subnet)
    assert result.options == {
        "auto_loopback_subnet": "192.0.2.0/24",
        "core_as_border": True,
        "routed_at": "edge",
        "overlay": {"as": 65001},
        "underlay": {"as_base": 65002, "subnet": "192.0.2.0/24", "use_ipv6": False},
    }
    assert source == original
    assert result.complete is False


def test_preview_translates_ipv6_prefix() -> None:
    mapping = AddressTranslation("2001:db8:1::/64", "2001:db8:2::/64")
    result = EvpnOptionsPlanner().preview({"auto_loopback_subnet6": "2001:db8:1::/64"}, mapping.translate_subnet)
    assert result.options == {"auto_loopback_subnet6": "2001:db8:2::/64"}
    assert result.complete is False


def test_preview_preserves_virtual_switch_network_references_without_aliasing() -> None:
    source = {"vs_instances": {"guest": {"networks": ["guest", "iot"]}, "empty": {}}}
    original = deepcopy(source)
    result = EvpnOptionsPlanner().preview(source, lambda _: "192.0.2.0/24")
    assert result.options == original
    source["vs_instances"]["guest"]["networks"].append("new")
    assert result.options == original
    assert result.complete is False


def test_preview_rejects_an_oversized_virtual_switch_list() -> None:
    source = {"vs_instances": {f"switch-{number}": {} for number in range(10001)}}
    with pytest.raises(EvpnOptionsError):
        EvpnOptionsPlanner().preview(source, lambda _: "192.0.2.0/24")


@pytest.mark.parametrize(
    "source",
    [
        {"unknown": "sensitive-value"},
        {"vs_instances": {"guest": {"networks": ["guest", "guest"]}}},
        {"vs_instances": {"guest": {"networks": ["192.0.2.1"]}}},
        {"vs_instances": {"guest": {"networks": ["{{network}}"]}}},
        {"vs_instances": {"guest": {"unexpected": True}}},
        {"vs_instances": {"192.0.2.0/24": {}}},
        {"vs_instances": {"guest": {"networks": "guest"}}},
        {"vs_instances": []},
        {"underlay": {"unknown": "sensitive-value"}},
        {"overlay": {"unknown": "sensitive-value"}},
        {"overlay": {"as": True}},
        {"underlay": {"as_base": 65536}},
        {"underlay": {"use_ipv6": 1}},
        {"underlay": {"subnet": "2001:db8:1::/64", "use_ipv6": False}},
        {"core_as_border": 1},
        {"routed_at": "unknown"},
    ],
)
def test_unsupported_options_fail_before_translation(source: dict[str, object]) -> None:
    calls: list[str] = []

    def translate(prefix: str) -> str:
        calls.append(prefix)
        return "192.0.2.0/24"

    with pytest.raises(EvpnOptionsError):
        EvpnOptionsPlanner().preview(source, translate)
    assert calls == []


@pytest.mark.parametrize(
    ("source", "translated"),
    [
        ("10.1.0.0/24", "10.1.0.0/24"),
        ("10.1.0.0/24", "192.0.2.0/25"),
        ("10.1.0.0/24", "2001:db8::/64"),
        ("10.1.0.0/24", "192.0.2.1/24"),
    ],
)
def test_invalid_prefix_mapping_fails(source: str, translated: str) -> None:
    with pytest.raises(EvpnOptionsError):
        EvpnOptionsPlanner().preview({"auto_loopback_subnet": source}, lambda _: translated)


def test_missing_mapping_does_not_expose_sensitive_error(caplog: pytest.LogCaptureFixture) -> None:
    secret = "sensitive-configuration"

    def translate(_: str) -> str:
        raise ValueError(secret)

    caplog.set_level(logging.DEBUG)
    with pytest.raises(EvpnOptionsError) as raised:
        EvpnOptionsPlanner().preview({"auto_loopback_subnet": "10.1.0.0/24"}, translate)
    assert secret not in str(raised.value)
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None
    assert secret not in caplog.text


def test_invalid_prefix_does_not_keep_private_exception_context() -> None:
    secret = "private-configuration"
    with pytest.raises(EvpnOptionsError) as raised:
        EvpnOptionsPlanner().preview({"auto_loopback_subnet": secret}, lambda _: "192.0.2.0/24")
    assert secret not in str(raised.value)
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None


def test_preview_does_not_add_defaults_or_expose_options_in_repr() -> None:
    result = EvpnOptionsPlanner().preview({}, lambda _: "192.0.2.0/24")
    assert result.options == {}
    assert result.complete is False
    assert "192.0.2.0/24" not in repr(EvpnOptionsPreview({"subnet": "192.0.2.0/24"}))
    with pytest.raises(TypeError):
        EvpnOptionsPreview({}, True)
