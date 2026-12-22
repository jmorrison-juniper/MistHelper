"""Check the private fabric projection before either interface displays its contents."""

from uuid import UUID

import pytest

from src.interfaces.campus_clone.discovery.inventory_pages.resources.fabric import FabricReport
from src.interfaces.campus_clone.domain.device_selection import Device

SITE, FABRIC, FIRST, SECOND, THIRD = (str(UUID(int=index)) for index in range(1, 6))
DEVICES = (Device(FIRST, "switch", SITE, "EX4400"), Device(SECOND, "switch", SITE), Device(THIRD, "switch", SITE))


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
