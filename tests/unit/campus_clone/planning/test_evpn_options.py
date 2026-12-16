"""Verify that EVPN option previews preserve supported source intent."""

import logging
from copy import deepcopy

import pytest

from src.interfaces.campus_clone.domain.addressing.address_translation import AddressTranslation
from src.interfaces.campus_clone.planning.evpn_options import EvpnOptionsError, EvpnOptionsPlanner, EvpnOptionsPreview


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


@pytest.mark.parametrize(
    "source",
    [
        {"unknown": "sensitive-value"},
        {"vs_instances": {}},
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
