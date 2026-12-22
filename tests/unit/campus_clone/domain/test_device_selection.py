"""Test device selection against a simulated source site inventory."""

from uuid import UUID

import pytest

from src.interfaces.campus_clone.discovery.inventory_pages.resources.selection import (
    CampusScope,
    DeviceChoices,
    DeviceSurvey,
)
from src.interfaces.campus_clone.domain.device_selection import (
    Device,
    DeviceRequest,
    DeviceSelectionError,
    DeviceSelector,
)
from src.interfaces.campus_clone.domain.selection import SiteScope
from src.interfaces.campus_clone.planning.addressing.placement.preview import PreviewError

INVENTORY = (
    Device("aa", "switch", "source"),
    Device("bb", "gateway", "source"),
    Device("cc", "switch", "source"),
)


def test_combines_explicit_ids_and_device_types_without_duplicates() -> None:
    """An ID and a type select their union in inventory order."""
    request = DeviceRequest("SOURCE", ("AA", "bb"), ("SWITCH",))
    result = DeviceSelector().resolve(request, INVENTORY)
    assert tuple(device.identifier for device in result) == ("aa", "bb", "cc")


@pytest.mark.parametrize(
    "selection_request",
    [
        DeviceRequest("source", (), ()),
        DeviceRequest("source", ("missing",), ()),
        DeviceRequest("source", (), ("missing",)),
        DeviceRequest("source", ("aa", "AA"), ()),
        DeviceRequest("source", (), ("switch", "SWITCH")),
    ],
)
def test_rejects_empty_missing_or_duplicate_choices(selection_request: DeviceRequest) -> None:
    """Unresolved or ambiguous choices cannot form a selection."""
    with pytest.raises(DeviceSelectionError):
        DeviceSelector().resolve(selection_request, INVENTORY)


@pytest.mark.parametrize(
    "devices",
    [
        (Device("aa", "switch", "other"),),
        (Device("aa", "switch", "source"), Device("AA", "gateway", "source")),
        (Device("aa", "", "source"),),
    ],
)
def test_rejects_invalid_or_cross_site_inventory(devices: tuple[Device, ...]) -> None:
    """A wrong site, duplicate ID, or missing type invalidates the inventory."""
    with pytest.raises(DeviceSelectionError):
        DeviceSelector().resolve(DeviceRequest("source", ("aa",), ()), devices)


def test_empty_lab_counts_the_union_only_once() -> None:
    """A lab with no devices has a shortage, not a failed inventory read."""
    msp, prod, west, lab, east, first, second = (str(UUID(int=index)) for index in range(1, 8))
    scope = CampusScope(msp, SiteScope(prod, west), SiteScope(lab, east))
    devices = (Device(first, "switch", west), Device(second, "switch", west))
    survey = DeviceSurvey(scope, devices, ())
    choices = DeviceChoices(DeviceRequest(west, (first,), ("switch",)), ("networks",), None)
    lines = survey.report(choices.resolve(devices), {"networks": "Networks"})
    assert "switch: requested 2, lab 0, shortage 2" in lines
    assert lines.count(f"Selected: {first} (switch)") == 1
    assert f"Selected: {second} (switch)" in lines
    with pytest.raises(PreviewError, match="more than once"):
        DeviceSurvey(scope, devices, (Device(first, "switch", east),))
    with pytest.raises(PreviewError, match="no devices"):
        DeviceSurvey(scope, (), ())


def test_model_counts_do_not_substitute_a_different_type_or_an_unknown_model() -> None:
    """Do not count an unselected source, a different type, or missing evidence as an exact match."""
    msp, prod, west, lab, east = (str(UUID(int=index)) for index in range(1, 6))
    scope = CampusScope(msp, SiteScope(prod, west), SiteScope(lab, east))
    source = (
        Device("one", "switch", west, "EX4400"),
        Device("two", "switch", west, "EX4400"),
        Device("three", "switch", west),
        Device("four", "gateway", west, "SRX345"),
    )
    targets = (
        Device("five", "switch", east, "EX4400"),
        Device("six", "gateway", east, "EX4400"),
        Device("seven", "switch", east),
        Device("eight", "switch", east, "ex4400"),
    )
    request = DeviceRequest(west, ("one",), ("switch",))
    selection = DeviceChoices(request, ("routing",), None).resolve(source)
    lines = DeviceSurvey(scope, source, targets).report(selection, {"routing": "Routing"})
    assert "switch model EX4400: requested 2, lab 1" in lines
    assert "switch model ex4400: requested 0, lab 1" in lines
    assert "switch model unavailable: requested 1, lab 1. No match inferred." in lines
    assert not any("SRX345" in line or "gateway model" in line for line in lines)
