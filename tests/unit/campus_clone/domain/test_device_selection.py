"""Test device selection against a simulated source site inventory."""

import pytest

from src.interfaces.campus_clone.domain.device_selection import (
    Device,
    DeviceRequest,
    DeviceSelectionError,
    DeviceSelector,
)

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
