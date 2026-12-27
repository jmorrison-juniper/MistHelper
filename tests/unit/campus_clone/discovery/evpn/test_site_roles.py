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
from src.interfaces.campus_clone.discovery.inventory_pages.resources.templates import LabPrefixes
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


def dependencies() -> dict[str, list[dict[str, object]]]:
    """Use the same membership as the role evidence, with one directional report."""
    return {
        FABRIC: [
            {"device": FIRST, "role": "core", "pod": 1, "evpn_id": 7, "peers": [None, [2], []]},
            {"device": SECOND, "role": "none", "pod": None, "evpn_id": None, "peers": [None, None, None]},
        ]
    }


@pytest.mark.parametrize(
    "change",
    [
        {"device": THIRD},
        {"device": None},
        {"device": 1},
        {"role": "border"},
        {"pod": 256},
        {"pods": [1, 1]},
        {"pods": [True]},
        {"pods": [None]},
        {"pods": None},
        {"pods": [0, 256]},
        {"placement": {"fingerprint": "0" * 64, "downlinks": [[True, 31]]}},
        {"placement": {"fingerprint": "0" * 64, "router": [9, 32]}},
        {"placement": {"fingerprint": "0" * 64, "downlinks": ["192.0.2.1"]}},
        {"placement": {"fingerprint": "bad", "router": "unmapped"}},
        {"placement": {"fingerprint": "0" * 64, "router": [1, None]}},
        {"placement": {"fingerprint": "0" * 64, "downlinks": [[0, 31]]}},
        {"evpn_id": False},
        {"peers": []},
        {"peers": [None, [True], None]},
        {"peers": [[1], [], None]},
        {"peers": [[3], [], []]},
        {"peers": [None, [2, 2], None]},
        {"mac": "private"},
    ],
)
def test_conflicting_link_evidence(change: dict[str, object]) -> None:
    """Reject inconsistent links even when the separate role inventory is valid."""
    members = dependencies()
    members[FABRIC][0].update(change)
    reply = dict(evidence(), options={FABRIC: {}}, dependencies=members)
    with pytest.raises(ValueError):
        FabricReport.parse(reply, SITE, DEVICES, planning=True)


@pytest.mark.parametrize("groups", [None, {}, {FABRIC: None}, {FABRIC: []}, {SECOND: []}])
def test_incomplete_dependencies(groups: object) -> None:
    """The plan must include every topology and each matched member."""
    reply = dict(evidence(), options={FABRIC: {}}, dependencies=groups)
    with pytest.raises(ValueError):
        FabricReport.parse(reply, SITE, DEVICES, planning=True)


@pytest.mark.parametrize("position", [[5, 127], [1 << 64, None], [0, 63], [None, None]])
def test_member_ipv6_position(position: list[int | None]) -> None:
    """Only positions that fit the explicit underlay may enter a comparison."""
    members = dependencies()
    members[FABRIC][0].update(pods=[], placement={"fingerprint": "1" * 64, "downlinks": [position, "unmapped"]})
    members[FABRIC][1].update(placement={"fingerprint": "2" * 64, "downlinks": []})
    options = {FABRIC: {"underlay": {"subnet": "2001:db8::/64", "use_ipv6": True}}}
    reply = dict(evidence(), options=options, dependencies=members)
    if position != [5, 127]:
        with pytest.raises(ValueError):
            FabricReport.parse(reply, SITE, DEVICES, planning=True)
        return
    source = FabricReport.parse(reply, SITE, DEVICES, planning=True)
    pair = FabricSettings(source, replace(source, options=()), LabPrefixes(frozenset(), frozenset(), frozenset()))
    empty = NetworkReport((), (), "0" * 64)
    _, lines = pair.preview(DEVICES[:1], (empty, empty), FabricPool("fd00::/62", "fd00::/64"))
    assert "Member 1 lab router ID: unavailable. Downlink addresses: fd00:0:0:1::5/127, unmapped." in lines
    assert "Member 2 lab router ID: unavailable. Downlink addresses: none." in lines
    assert sum("pods none" in line for line in lines) == 1


def test_inherited_ipv6_intersection_excludes_the_whole_allocation() -> None:
    """A smaller existing switch prefix makes the enclosing lab block unavailable."""
    reply = dict(
        evidence(), options={FABRIC: {"auto_loopback_subnet6": "2001:db8:1::/64"}}, dependencies=dependencies()
    )
    source = FabricReport.parse(reply, SITE, DEVICES, planning=True)
    lab = replace(source, options=())
    exclusions = LabPrefixes(frozenset({"fd00:0:0:1::/80", "172.20.0.0/16"}), frozenset(), frozenset())
    pair = FabricSettings(source, lab, exclusions)
    empty = NetworkReport((), (), "0" * 64)
    preview, lines = pair.preview(DEVICES[:1], (empty, empty), FabricPool("fd00::/62", "fd00::/64"))
    assert ("2001:db8:1::/64", "fd00:0:0:2::/64") in preview.prefixes
    assert "Prefix: 2001:db8:1::/64 -> fd00:0:0:2::/64" in lines
    assert "Distinct lab switch and gateway template prefixes checked: 2." in lines
    assert any(f"Member 2: not selected {SECOND}" in line and "uplinks unavailable" in line for line in lines)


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
    reply = dict(evidence(), options=options, dependencies=dependencies())
    with pytest.raises(ValueError):
        FabricReport.parse(reply, SITE, DEVICES, planning=True)
    with pytest.raises(ValueError, match="Invalid fabric evidence"):
        FabricReport.parse(reply, SITE, DEVICES)


@pytest.mark.parametrize("selected", [(), DEVICES[1:2], DEVICES[2:], DEVICES])
def test_unverified_selection_has_no_address_plan(selected: tuple[Device, ...]) -> None:
    """Do not infer membership from another switch in the same selection."""
    reply = dict(evidence(), options={FABRIC: {}}, dependencies=dependencies())
    source = FabricReport.parse(reply, SITE, DEVICES, planning=True)
    with pytest.raises(PreviewError, match="verified site EVPN roles"):
        FabricSettings(source, source, LabPrefixes(frozenset(), frozenset(), frozenset())).selected_topology(selected)


def test_two_assigned_fabrics_cannot_share_a_pool() -> None:
    """A switch in a different topology does not inherit the first switch's address domain."""
    members = dependencies()
    members[SECOND] = [dict(members[FABRIC].pop(), role="border")]
    members[FABRIC][0]["peers"] = [None, [], None]
    reply = dict(evidence(), topologies=[FABRIC, SECOND], options={FABRIC: {}, SECOND: {}}, dependencies=members)
    rows = reply["rows"]
    assert isinstance(rows, list)
    rows[1].update(topology_id=SECOND, role="border")
    source = FabricReport.parse(reply, SITE, DEVICES, planning=True)
    settings = FabricSettings(source, source, LabPrefixes(frozenset(), frozenset(), frozenset()))
    assert settings.selected_topology(DEVICES[1:2]) == SECOND
    with pytest.raises(PreviewError, match="one source site topology"):
        settings.selected_topology(DEVICES[:2])


@pytest.mark.parametrize("body", [b"", b'{"underlay":'], ids=["empty", "truncated"])
@pytest.mark.parametrize("side", ["source", "lab"])
def test_empty_body_and_malformed_json_stop_topology_preview(body: bytes, side: str) -> None:
    """A damaged source or lab snapshot must not expose a parser error or imply a free pool."""
    reply = dict(evidence(), options={FABRIC: {"auto_loopback_subnet": "10.0.0.0/24"}}, dependencies=dependencies())
    valid = FabricReport.parse(reply, SITE, DEVICES, planning=True)
    damaged = replace(valid, options=((FABRIC, body),))
    sides = (damaged, valid) if side == "source" else (valid, damaged)
    pair = FabricSettings(*sides, LabPrefixes(frozenset(), frozenset(), frozenset()))
    empty = NetworkReport((), (), "0" * 64)
    with pytest.raises(PreviewError, match="EVPN settings") as failure:
        pair.preview(DEVICES[:1], (empty, empty), FabricPool("172.20.0.0/22", "172.20.0.0/24"))
    assert not isinstance(failure.value.__context__, json.JSONDecodeError)
