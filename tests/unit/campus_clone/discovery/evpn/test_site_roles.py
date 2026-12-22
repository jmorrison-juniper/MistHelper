"""Check the private fabric projection before either interface displays its contents."""

import json
from dataclasses import replace
from uuid import UUID

import pytest

from src.interfaces.campus_clone.discovery.inventory_pages.resources.fabric import (
    DeviceRouting,
    FabricReport,
    FabricSettings,
)
from src.interfaces.campus_clone.domain.device_selection import Device
from src.interfaces.campus_clone.domain.selection import SiteScope
from src.interfaces.campus_clone.planning.addressing.placement.preview import FabricPool, PreviewError
from src.interfaces.campus_clone.planning.composition.networks import NetworkReport

SITE, FABRIC, FIRST, SECOND, THIRD = (str(UUID(int=index)) for index in range(1, 6))
DEVICES = (Device(FIRST, "switch", SITE, "EX4400"), Device(SECOND, "switch", SITE), Device(THIRD, "switch", SITE))


@pytest.mark.parametrize("case", ["valid", "model", "owner", "order", "partial", "extra", "empty", "status"])
def test_device_routing_reply(case: str) -> None:
    """Only the complete, ordered source inventory may reach the routing planner."""
    gateways = tuple(Device(key, "gateway", SITE, "SSR120") for key in (FIRST, SECOND))
    session = {"type": "external", "via": "lan", "local_as": 64512, "neighbors": {"10.0.0.1": {"neighbor_as": 64513}}}
    rows = [
        {
            "id": key,
            "model": "SSR120",
            "router_id": f"10.0.0.{index}",
            "bgp_config": {"lan": session},
            "routing_policies": {},
        }
        for index, key in enumerate((FIRST, SECOND), start=2)
    ]
    if case == "model":
        rows[0]["model"] = "SSR130"
    if case == "extra":
        rows[0]["notes"] = "private"
    if case == "empty":
        rows[0]["bgp_config"] = {}
    if case == "order":
        rows.reverse()
    reply = {
        "org_id": THIRD if case == "owner" else FABRIC,
        "site_id": SITE,
        "ok": True,
        "complete": case == "status",
        "routers": rows[:1] if case == "partial" else rows,
    }
    report = DeviceRouting(SiteScope(FABRIC, SITE), gateways)
    if case == "valid":
        assert report.parse(reply).rows() == rows
    else:
        with pytest.raises(ValueError):
            report.parse(reply)


def evidence() -> dict[str, object]:
    """Separate a selected role, a switch without a role, and a switch with no evidence."""
    return {
        "ok": True,
        "site_id": SITE,
        "complete": False,
        "topologies": [FABRIC],
        "unmatched": 0,
        "rows": [
            {"id": FIRST, "model": "EX4400", "topology_id": FABRIC, "role": "core"},
            {"id": SECOND, "model": None, "topology_id": FABRIC, "role": "none"},
            {"id": THIRD, "model": None, "topology_id": None, "role": None},
        ],
    }


def test_inherited_ipv6_intersection_excludes_the_whole_allocation() -> None:
    """A smaller existing switch prefix makes the enclosing lab block unavailable."""
    reply = dict(evidence(), options={FABRIC: {"auto_loopback_subnet6": "2001:db8:1::/64"}})
    source = FabricReport.parse(reply, SITE, DEVICES, planning=True)
    lab = replace(source, options=())
    pair = FabricSettings(source, lab, frozenset({"fd00:0:0:1::/80", "172.20.0.0/16"}))
    empty = NetworkReport((), (), "0" * 64)
    preview, lines = pair.preview(DEVICES[:1], (empty, empty), FabricPool("fd00::/62", "fd00::/64"))
    assert ("2001:db8:1::/64", "fd00:0:0:2::/64") in preview.prefixes
    assert "Prefix: 2001:db8:1::/64 -> fd00:0:0:2::/64" in lines
    assert "Distinct lab switch and gateway template prefixes checked: 2." in lines


def test_role_counts_ignore_unknown_and_none() -> None:
    """Exclude unselected source IDs and do not count a missing role as a match."""
    source = FabricReport.parse(evidence(), SITE, DEVICES)
    lines = source.compare(source, DEVICES[:2])
    assert "EVPN role core: requested 1, lab 1" in lines
    assert f"Source switch {SECOND}: role none, topology {FABRIC}." in lines
    assert f"Lab switch {THIRD}: role unavailable." in lines
    excluded = (f"Source switch {THIRD}", "EVPN role none", "EVPN role unavailable")
    assert not any(line.startswith(excluded) for line in lines)


@pytest.mark.parametrize(
    "change",
    [
        {"site_id": FIRST},
        {"complete": True},
        {"ok": 1},
        {"unmatched": True},
        {"unmatched": 999},
        {"topologies": [FABRIC, FABRIC]},
        {"topologies": [FABRIC] * 6},
        {"topologies": [SITE]},
        {"rows": []},
    ],
)
def test_reject_inconsistent_fabric_scope(change: dict[str, object]) -> None:
    """Reject a changed site or an unverified membership count."""
    with pytest.raises(ValueError):
        FabricReport.parse({**evidence(), **change}, SITE, DEVICES)


@pytest.mark.parametrize("change", [{"model": "EX4100"}, {"id": SECOND}, {"role": "other"}, {"mac": "private"}])
def test_reject_changed_switch(change: dict[str, str]) -> None:
    """A changed model, identity, unknown role, or private field invalidates the reply."""
    reply = evidence()
    rows = reply["rows"]
    assert isinstance(rows, list)
    rows[0].update(change)
    with pytest.raises(ValueError):
        FabricReport.parse(reply, SITE, DEVICES)


@pytest.mark.parametrize("options", [None, {}, {FIRST: {}}, {FABRIC: {"private": True}}])
def test_planning_requires_matching_validated_options(options: object) -> None:
    """Reject incomplete or unrelated settings without weakening the role-only contract."""
    reply = dict(evidence(), options=options)
    with pytest.raises(ValueError):
        FabricReport.parse(reply, SITE, DEVICES, planning=True)
    with pytest.raises(ValueError, match="Invalid fabric evidence"):
        FabricReport.parse(reply, SITE, DEVICES)


@pytest.mark.parametrize("selected", [(), DEVICES[1:2], DEVICES[2:], DEVICES])
def test_unverified_selection_has_no_address_plan(selected: tuple[Device, ...]) -> None:
    """Do not infer membership from another switch in the same selection."""
    reply = dict(evidence(), options={FABRIC: {}})
    source = FabricReport.parse(reply, SITE, DEVICES, planning=True)
    with pytest.raises(PreviewError, match="verified site EVPN roles"):
        FabricSettings(source, source, frozenset()).selected_topology(selected)


def test_two_assigned_fabrics_cannot_share_a_pool() -> None:
    """A switch in a different topology does not inherit the first switch's address domain."""
    reply = dict(evidence(), topologies=[FABRIC, SECOND], options={FABRIC: {}, SECOND: {}})
    rows = reply["rows"]
    assert isinstance(rows, list)
    rows[1].update(topology_id=SECOND, role="border")
    source = FabricReport.parse(reply, SITE, DEVICES, planning=True)
    settings = FabricSettings(source, source, frozenset())
    assert settings.selected_topology(DEVICES[1:2]) == SECOND
    with pytest.raises(PreviewError, match="one source site topology"):
        settings.selected_topology(DEVICES[:2])


@pytest.mark.parametrize("body", [b"", b'{"underlay":'], ids=["empty", "truncated"])
@pytest.mark.parametrize("side", ["source", "lab"])
def test_empty_body_and_malformed_json_stop_topology_preview(body: bytes, side: str) -> None:
    """A damaged source or lab snapshot must not expose a parser error or imply a free pool."""
    reply = dict(evidence(), options={FABRIC: {"auto_loopback_subnet": "10.0.0.0/24"}})
    valid = FabricReport.parse(reply, SITE, DEVICES, planning=True)
    damaged = replace(valid, options=((FABRIC, body),))
    sides = (damaged, valid) if side == "source" else (valid, damaged)
    pair = FabricSettings(*sides, frozenset())
    empty = NetworkReport((), (), "0" * 64)
    with pytest.raises(PreviewError, match="EVPN settings") as failure:
        pair.preview(DEVICES[:1], (empty, empty), FabricPool("172.20.0.0/22", "172.20.0.0/24"))
    assert not isinstance(failure.value.__context__, json.JSONDecodeError)
