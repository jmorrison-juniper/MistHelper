"""Resolve operator device choices against one validated inventory. It never reads or writes Mist."""

import logging  # Record each resolution step for operators

from src.interfaces.campus_clone.discovery.site.devices.rules.field_rules import FieldRules
from src.interfaces.campus_clone.discovery.site.devices.schema.errors import SiteDeviceInventoryError
from src.interfaces.campus_clone.discovery.site.devices.schema.inputs import DeviceSelection
from src.interfaces.campus_clone.discovery.site.devices.schema.records import DeviceInventoryResult, DeviceRecord

LOGGER = logging.getLogger(__name__)  # Module logger for resolution progress


class DeviceSelectionResolver:
    """Resolve the union of chosen IDs and types. Reject unknown, duplicate, or empty choices."""

    @staticmethod
    def resolve(selection: DeviceSelection, inventory: DeviceInventoryResult) -> tuple[DeviceRecord, ...]:
        """Return the selected devices in inventory order. Reject unknown, duplicate, or empty choices."""
        DeviceSelectionResolver._require_inputs(selection, inventory)  # Reject wrong object types before any access
        selected_ids = DeviceSelectionResolver._unique_ids(selection.device_ids)  # Validate shape, then normalize IDs
        selected_types = DeviceSelectionResolver._unique_types(selection.device_types)  # Validate shape, then types
        LOGGER.info(
            "Resolving %d device IDs and %d device types against the site inventory",
            len(selected_ids),
            len(selected_types),
        )  # Log only after every shape check has passed
        if not selected_ids and not selected_types:  # An empty selection would hide a mistake, so reject it
            raise SiteDeviceInventoryError("Select at least one device ID or device type")
        DeviceSelectionResolver._require_known(selected_ids, selected_types, inventory)  # Fail on any unknown choice
        selected = tuple(
            device
            for device in inventory.devices
            if device.device_id.lower() in selected_ids or device.device_type in selected_types
        )  # Keep each device once, in inventory order
        LOGGER.debug("Resolved %d selected devices", len(selected))  # Log the resolved count
        return selected

    @staticmethod
    def _require_inputs(selection: object, inventory: object) -> None:
        """Require the selection and the inventory to be the expected schema objects."""
        if not isinstance(selection, DeviceSelection):  # Reject any other selection shape
            raise SiteDeviceInventoryError("device selection must be a DeviceSelection object")
        if not isinstance(inventory, DeviceInventoryResult):  # Reject any other inventory shape
            raise SiteDeviceInventoryError("device inventory must be a DeviceInventoryResult object")

    @staticmethod
    def _unique_ids(values: tuple[str, ...]) -> set[str]:
        """Return the normalized device IDs. Reject a malformed or repeated ID."""
        if not isinstance(values, tuple):  # Selections are immutable tuples, not lists
            raise SiteDeviceInventoryError("device_ids must be a tuple")
        checked = [FieldRules.require_uuid("selected device ID", value).lower() for value in values]  # Validate IDs
        if len(set(checked)) != len(checked):  # A repeated ID is an operator mistake, so reject it
            raise SiteDeviceInventoryError("device_ids must not contain a duplicate")
        return set(checked)

    @staticmethod
    def _unique_types(values: tuple[str, ...]) -> set[str]:
        """Return the device types. Reject a malformed or repeated type."""
        if not isinstance(values, tuple):  # Selections are immutable tuples, not lists
            raise SiteDeviceInventoryError("device_types must be a tuple")
        checked = [FieldRules.require_device_type("selected device type", value) for value in values]  # Validate
        if len(set(checked)) != len(checked):  # A repeated type is an operator mistake, so reject it
            raise SiteDeviceInventoryError("device_types must not contain a duplicate")
        return set(checked)

    @staticmethod
    def _require_known(selected_ids: set[str], selected_types: set[str], inventory: DeviceInventoryResult) -> None:
        """Require every selected ID and type to appear in the inventory. Messages give counts, not values."""
        known_ids = {device.device_id.lower() for device in inventory.devices}  # IDs that the inventory holds
        known_types = {device.device_type for device in inventory.devices}  # Types that the inventory holds
        missing_ids = len(selected_ids - known_ids)  # Count the selected IDs that the inventory lacks
        missing_types = len(selected_types - known_types)  # Count the selected types that the inventory lacks
        if missing_ids:  # Any absent ID means that the operator chose a device that this site does not hold
            raise SiteDeviceInventoryError(f"{missing_ids} selected device ID(s) are absent from the site inventory")
        if missing_types:  # Any absent type means that the operator chose a type that this site does not hold
            raise SiteDeviceInventoryError(
                f"{missing_types} selected device type(s) are absent from the site inventory"
            )
