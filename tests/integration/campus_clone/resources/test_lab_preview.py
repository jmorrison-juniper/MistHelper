"""Exercise the shared lab preview without a cloud account or a production inventory."""

import json
import logging

import pytest

from src.interfaces.campus_clone.planning.addressing.placement.preview import LabPreview, PreviewError


@pytest.fixture
def gateway_pair() -> str:
    """Use distinct source prefixes and an ordered import policy on one gateway only."""
    return json.dumps(
        {
            "gateways": {
                "10.1.0.1": {
                    "via": "lan",
                    "type": "external",
                    "local_as": 65001,
                    "bfd_multiplier": 3,
                    "import_policy": "inbound",
                    "neighbors": {"10.2.0.2": {"neighbor_as": 65002}},
                },
                "10.2.0.2": {
                    "via": "lan",
                    "type": "external",
                    "local_as": 65002,
                    "bfd_minimum_interval": 350,
                    "neighbors": {"10.1.0.1": {"neighbor_as": 65001, "disabled": True}},
                },
            },
            "policies": {
                "inbound": {
                    "terms": [
                        {"matching": {"prefix": ["10.2.0.128/25"]}, "actions": {"accept": True}},
                        {"actions": {"accept": False}},
                    ]
                }
            },
        }
    )


def test_gateway_pair_uses_one_allocation(gateway_pair: str, caplog: pytest.LogCaptureFixture) -> None:
    """Translate all peer and policy offsets without normalizing the architecture."""
    caplog.set_level(logging.DEBUG)
    preview = LabPreview.build("10.1.0.0/24,10.2.0.0/24", "172.20.0.0/22", "172.20.0.0/24", "10.2.0.2")
    expected = json.loads(gateway_pair.replace("10.1.0.", "172.20.1.").replace("10.2.0.", "172.20.2."))
    result = preview.with_routing(gateway_pair)
    assert json.loads(result.routing) == expected
    assert result.hosts == (("10.2.0.2", "172.20.2.2"),)
    assert "inbound" not in repr(result) + caplog.text
    assert "172.20." not in repr(result) + caplog.text


def test_design_comparison_never_corrects_source(gateway_pair: str) -> None:
    """Keep the observed AS and timers, even when they differ from the MX example."""
    document = json.loads(gateway_pair)
    first, second = document["gateways"].values()
    first.update(local_as=65000, hold_time=0, bfd_multiplier=5)
    second.update(local_as=64999, bfd_multiplier=None, hold_time=90)
    second["neighbors"]["10.1.0.1"]["neighbor_as"] = 65000
    preview = LabPreview.build("10.1.0.0/24,10.2.0.0/24", "172.20.0.0/22", "172.20.0.0/24", "")
    result = preview.with_routing(json.dumps(document))
    notes = "\n".join(result.advisories)
    assert "172.20.1.1: local AS 65000" in notes
    assert "group hold time 0" in notes and "BFD multiplier 5" in notes
    assert "172.20.2.2: BFD multiplier unavailable" in notes and "64999" not in notes
    assert json.loads(result.routing) == json.loads(
        json.dumps(document).replace("10.1.0.", "172.20.1.").replace("10.2.0.", "172.20.2.")
    )


def test_design_comparison_distinguishes_disabled_and_missing(gateway_pair: str) -> None:
    """Never treat absence as a default or a match as operational evidence."""
    document = json.loads(gateway_pair)
    first, second = document["gateways"].values()
    first.update(local_as=64512, hold_time=90)
    second.update(local_as=64902, disable_bfd=True)
    del second["bfd_minimum_interval"]
    preview = LabPreview.build("10.1.0.0/24,10.2.0.0/24", "172.20.0.0/22", "172.20.0.0/24", "")
    result = preview.with_routing(json.dumps(document))
    notes = "\n".join(result.advisories)
    assert "172.20.1.1: No difference" in notes
    assert "172.20.2.2: BFD is disabled" in notes
    assert "group hold time unavailable" in notes and "BFD multiplier unavailable" not in notes
    assert "peer state" in notes


def test_no_ipv4_design_claim_for_ipv6(gateway_pair: str) -> None:
    """An IPv6 pair cannot establish the IPv4 MX design."""
    pair = gateway_pair.replace("10.1.0.1", "2001:db8:1::1").replace("10.2.0.2", "2001:db8:1::2")
    preview = LabPreview.build("2001:db8:1::/64", "2001:db8:2::/63", "2001:db8:2::/64", "")
    result = preview.with_routing(pair.replace("10.2.0.128/25", "2001:db8:1::80/121"))
    assert "unavailable" in result.advisories[0] and "local AS" not in str(result.advisories)


def test_shared_fabric_allocation(gateway_pair: str, caplog: pytest.LogCaptureFixture) -> None:
    """Resolve network names across EVPN, BGP, policy terms, and routed networks."""
    caplog.set_level(logging.DEBUG)
    document = json.loads(gateway_pair)
    document["gateways"]["10.1.0.1"]["networks"] = ["users"]
    document["policies"]["inbound"]["terms"][0]["matching"]["network"] = ["transit"]
    document["fabric"] = {
        "options": {
            "underlay": {"subnet": "10.1.0.128/26", "as_base": 64512},
            "auto_loopback_subnet": "10.2.0.64/26",
            "vs_instances": {"blue": {"networks": ["users"]}},
        },
        "networks": [
            {"name": "users", "vlan_id": 40, "subnet": "10.1.0.0/25", "gateway": "10.1.0.1"},
            {"name": "transit", "routed_for_networks": ["users"], "subnet": "10.2.0.0/26"},
        ],
    }
    text = json.dumps(document)
    preview = LabPreview.build("10.1.0.0/24,10.2.0.0/24", "172.20.0.0/22", "172.20.0.0/24", "")
    result = preview.with_routing(text)
    assert json.loads(result.routing) == json.loads(
        text.replace("10.1.0.", "172.20.1.").replace("10.2.0.", "172.20.2.")
    )
    assert "users" not in caplog.text + repr(result)


@pytest.mark.parametrize(
    "change",
    [
        {"networks": [{"name": "users"}, {"name": "users"}]},
        {"networks": [{"name": "users", "routed_for_networks": ["missing"]}]},
        {"options": {"vs_instances": {"blue": {"networks": ["missing"]}}}},
        {"options": {"underlay": {"subnet": "10.0.0.0/8"}}},
        {"options": {"password": "private-value"}},
        {"networks": [{"name": "users", "subnet": "10.3.0.0/24"}]},
        {"networks": None},
        {"options": None},
        {"extra": {}},
    ],
)
def test_invalid_fabric_has_no_partial_result(change: dict[str, object]) -> None:
    """Reject missing records, invalid containers, and unrelated private fields."""
    preview = LabPreview.build("10.1.0.0/24", "192.0.2.0/23", "192.0.2.0/24", "")
    fabric = {"options": {}, "networks": [{"name": "users"}], **change}
    with pytest.raises(PreviewError) as caught:
        preview.with_routing(json.dumps({"fabric": fabric}))
    assert caught.value.__context__ is None
    assert "private-value" not in str(caught.value)
    assert preview.routing == ""


@pytest.mark.parametrize("reference", ["gateway", "policy"])
def test_unresolved_routing_network(gateway_pair: str, reference: str) -> None:
    """Do not assume the lab contains an omitted source network."""
    document = json.loads(gateway_pair)
    if reference == "gateway":
        document["gateways"]["10.1.0.1"]["networks"] = ["missing"]
    else:
        document["policies"]["inbound"]["terms"][0]["matching"]["network"] = ["missing"]
    preview = LabPreview.build("10.1.0.0/24,10.2.0.0/24", "172.20.0.0/22", "172.20.0.0/24", "")
    with pytest.raises(PreviewError, match="network"):
        preview.with_routing(json.dumps(document))


@pytest.mark.parametrize(
    ("source", "replacement"),
    [
        ('"via": "lan"', '"via": "lan", "password": "private-value"'),
        ('"via": "lan"', '"via": "lan", "via": "lan"'),
        ('"import_policy": "inbound"', '"import_policy": "unresolved"'),
        ("10.2.0.128/25", "10.3.0.0/24"),
        ("10.2.0.2", "10.3.0.2"),
        ("10.2.0.2", "10.1.0.1"),
        ('"gateways"', '"unexpected"'),
        ("65002", "true"),
    ],
)
def test_gateway_pair_refuses_incomplete_translations(gateway_pair: str, source: str, replacement: str) -> None:
    """Never produce a partial gateway pair or propagate an input value in an error."""
    preview = LabPreview.build("10.1.0.0/24,10.2.0.0/24", "172.20.0.0/22", "172.20.0.0/24", "")
    with pytest.raises(PreviewError) as caught:
        preview.with_routing(gateway_pair.replace(source, replacement))
    assert "private-value" not in str(caught.value)
    assert caught.value.__context__ is None
    assert preview.routing == ""


def test_two_router_offsets_and_protected_routes(caplog: pytest.LogCaptureFixture) -> None:
    """Keep both router offsets and exclude management, source, and earlier allocations."""
    caplog.set_level(logging.DEBUG)
    preview = LabPreview.build(
        "10.0.1.0/24,10.0.2.0/24", "10.0.0.0/21", "10.0.0.0/25,10.0.4.128/25", "10.0.2.7,10.0.1.9"
    )
    assert preview.prefixes == (("10.0.1.0/24", "10.0.3.0/24"), ("10.0.2.0/24", "10.0.5.0/24"))
    assert preview.hosts == (("10.0.2.7", "10.0.5.7"), ("10.0.1.9", "10.0.3.9"))
    assert "10.0." not in repr(preview) + caplog.text


def test_dual_stack_order_and_reservations() -> None:
    """Reserve later sources in each family before mapping interleaved requests."""
    preview = LabPreview.build(
        "2001:db8:1::/64,10.1.0.0/24,fd00:0:0:1::/64,172.20.1.0/24",
        "172.20.0.0/22, fd00::/62",
        "fd00::/64,172.20.0.0/24",
        "10.1.0.7,2001:db8:1::a",
    )
    assert preview.prefixes == (
        ("2001:db8:1::/64", "fd00:0:0:2::/64"),
        ("10.1.0.0/24", "172.20.2.0/24"),
        ("fd00:0:0:1::/64", "fd00:0:0:3::/64"),
        ("172.20.1.0/24", "172.20.3.0/24"),
    )
    assert preview.hosts == (("10.1.0.7", "172.20.2.7"), ("2001:db8:1::a", "fd00:0:0:2::a"))


@pytest.mark.parametrize(
    "sources,pools,protected",
    [
        ("10.0.0.0/24", "172.20.0.0/22,fd00::/62", "172.20.0.0/24,fd00::/64"),
        ("10.0.0.0/24", "172.20.0.0/22,172.21.0.0/22", "172.20.0.0/24"),
        ("10.0.0.0/24,2001:db8::/64", "172.20.0.0/22", "172.20.0.0/24"),
        ("10.0.0.0/24,2001:db8::/64", "172.20.0.0/22,fd00::/62", "172.20.0.0/24"),
        ("10.0.0.0/24,2001:db8::/64", "172.20.0.0/22,fd00::/62", "172.20.0.0/24,fd00::/62"),
        ("10.0.0.0/24,2001:db8::/64", "172.20.0.0/22,fd00::/62", "172.20.0.0/24," * 128 + "fd00::/64"),
    ],
)
def test_dual_stack_requires_both_complete_batches(sources: str, pools: str, protected: str) -> None:
    """Reject unused, repeated, unprotected, missing, or exhausted families without a partial map."""
    with pytest.raises(PreviewError):
        LabPreview.build(sources, pools, protected, "")


def test_ipv6_keeps_the_router_offset() -> None:
    """Protect a full IPv6 allocation before choosing the next prefix."""
    preview = LabPreview.build("2001:db8:1::/64", "2001:db8:2::/63", "2001:db8:2::/64", "2001:db8:1::a")
    assert preview.hosts == (("2001:db8:1::a", "2001:db8:2:1::a"),)


@pytest.mark.parametrize(
    ("sources", "protected", "hosts"),
    [
        ("10.1.0.0/24", "", ""),
        ("10.1.0.0/24", "192.0.2.0/24,", ""),
        ("10.1.0.0/24", "2001:db8::/64", ""),
        ("10.1.0.0/24,10.1.0.0/25", "192.0.2.0/24", ""),
        ("10.1.0.0/24,10.2.0.0/24", "192.0.2.0/24", ""),
        ("10.1.0.0/24", "192.0.2.0/24", "10.1.0.1,10.3.0.1"),
        ("10.1.0.0/24", "192.0.2.0/24", "10.1.0.1," * 128 + "10.1.0.2"),
        ("10.1.0.0/24", "192.0.2.0/24", "private-value"),
    ],
)
def test_no_partial_result_or_private_error(sources: str, protected: str, hosts: str) -> None:
    """Reject invalid inventory, exhausted pools, and untranslatable hosts as one request."""
    with pytest.raises(PreviewError) as caught:
        LabPreview.build(sources, "192.0.2.0/23", protected, hosts)
    assert "private-value" not in str(caught.value)
    assert caught.value.__context__ is None
