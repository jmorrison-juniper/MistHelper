"""Resolve device selections against a supplied, read-only site inventory.

The caller must establish the inventory's origin and completeness separately.
This module does not authorize changes to any device.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass


class DeviceSelectionError(ValueError):
    """Report a malformed or unresolved device selection."""


@dataclass(frozen=True)
class Device:
    """Keep each optional model code with its original device and site."""

    identifier: str
    device_type: str
    site_id: str
    model: str | None = None

    @property
    def label(self) -> str:
        """Show the reported model before the operator chooses a device."""
        model = f" / {self.model}" if self.model else ""
        return f"{self.identifier} ({self.device_type}{model})"


@dataclass(frozen=True)
class DeviceRequest:
    """Identify one source site and the operator's explicit device choices."""

    site_id: str
    device_ids: tuple[str, ...]
    device_types: tuple[str, ...]


class DeviceSelector:
    """Resolve the union of selected IDs and types without reading or writing Mist."""

    LOGGER = logging.getLogger(__name__)

    @staticmethod
    def _token(value: object, field: str) -> str:
        """Require one printable identifier without whitespace."""
        if not isinstance(value, str) or not value or not value.isprintable():
            raise DeviceSelectionError(f"{field} must be nonempty printable text")
        if any(character.isspace() for character in value):
            raise DeviceSelectionError(f"{field} must not contain whitespace")
        return value.casefold()

    @classmethod
    def _keys(cls, values: object, field: str) -> set[str]:
        """Validate one immutable selection and reject repeated identifiers."""
        if not isinstance(values, tuple):
            raise DeviceSelectionError(f"{field} must be a tuple")
        keys = [cls._token(value, field) for value in values]
        if len(set(keys)) != len(keys):
            raise DeviceSelectionError(f"{field} contains a duplicate")
        return set(keys)

    @classmethod
    def _inventory(cls, site_id: str, devices: object) -> dict[str, Device]:
        """Validate all supplied devices and bind each one to the selected site."""
        if not isinstance(devices, tuple):
            raise DeviceSelectionError("Device inventory must be a tuple")
        inventory: dict[str, Device] = {}
        for device in devices:
            if not isinstance(device, Device):
                raise DeviceSelectionError("Device inventory contains an invalid entry")
            identifier = cls._token(device.identifier, "Device ID")
            cls._token(device.device_type, "Device type")
            if cls._token(device.site_id, "Device site ID") != site_id:
                raise DeviceSelectionError("A device belongs to a different site")
            if identifier in inventory:
                raise DeviceSelectionError("Device inventory contains a duplicate ID")
            inventory[identifier] = device
        return inventory

    def resolve(self, request: DeviceRequest, devices: tuple[Device, ...]) -> tuple[Device, ...]:
        """Return the selected devices in inventory order or reject unresolved choices."""
        self.LOGGER.info("Resolving the selected devices against the site inventory")
        if not isinstance(request, DeviceRequest):
            raise DeviceSelectionError("Device request is invalid")
        site_id = self._token(request.site_id, "Site ID")
        selected_ids = self._keys(request.device_ids, "Device IDs")
        selected_types = self._keys(request.device_types, "Device types")
        if not selected_ids and not selected_types:
            raise DeviceSelectionError("Select at least one device ID or device type")
        inventory = self._inventory(site_id, devices)
        if selected_ids.difference(inventory):
            raise DeviceSelectionError("A selected device ID is absent from the site inventory")
        found_types = {device.device_type.casefold() for device in inventory.values()}
        if selected_types.difference(found_types):
            raise DeviceSelectionError("A selected device type is absent from the site inventory")
        selected = tuple(
            device
            for key, device in inventory.items()
            if key in selected_ids or device.device_type.casefold() in selected_types
        )
        self.LOGGER.debug("Resolved %d selected devices", len(selected))
        return selected
