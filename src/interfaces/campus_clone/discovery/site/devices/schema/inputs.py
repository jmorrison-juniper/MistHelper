"""Caller inputs for one inventory read and one selection. Each value is checked when it is built."""

from __future__ import annotations

from dataclasses import dataclass

from src.interfaces.campus_clone.discovery.site.devices.schema.constants import MAX_PAGE_SIZE, MAX_PAGES, MAX_RECORDS
from src.interfaces.campus_clone.discovery.site.devices.schema.errors import SiteDeviceInventoryError


@dataclass(frozen=True)
class DeviceInventoryBounds:
    """Explicit limits for one discovery. Each value must stay inside a fixed ceiling."""

    page_size: int = 100  # Records requested per page, matching the SDK default
    max_pages: int = 20  # Pages that one discovery may read before it rejects the result
    max_records: int = 2000  # Devices that one discovery may accept before it rejects the result

    def __post_init__(self) -> None:
        """Reject a bound that is not an integer or that falls outside its ceiling."""
        self.require_valid()

    def require_valid(self) -> None:
        """Check every bound again. Call this before use, because attributes can change after construction."""
        self._require_range("page_size", self.page_size, MAX_PAGE_SIZE)  # Page size needs 1 to the page ceiling
        self._require_range("max_pages", self.max_pages, MAX_PAGES)  # Page count needs 1 to the page ceiling
        self._require_range("max_records", self.max_records, MAX_RECORDS)  # Record count needs 1 to the ceiling

    @staticmethod
    def checked(value: object) -> DeviceInventoryBounds:
        """Return the value only when it is a valid bounds object. Reject any other object before use."""
        if not isinstance(value, DeviceInventoryBounds):  # Reject a missing or foreign bounds object first
            raise SiteDeviceInventoryError("bounds must be a DeviceInventoryBounds object")
        value.require_valid()  # Re-check the fields, because a frozen object can still be altered
        return value

    @staticmethod
    def _require_range(field_name: str, value: object, ceiling: int) -> None:
        """Require an integer from 1 through the ceiling. Booleans are not integers here."""
        if isinstance(value, bool) or not isinstance(value, int):  # bool is an int subclass, so reject it first
            raise SiteDeviceInventoryError(f"{field_name} must be an integer")
        if value < 1 or value > ceiling:  # Keep the value inside the fixed range
            raise SiteDeviceInventoryError(f"{field_name} must be from 1 through {ceiling}")


@dataclass(frozen=True)
class DeviceSelection:
    """Operator choices made by device ID or by device type. Each tuple must hold unique values."""

    device_ids: tuple[str, ...] = ()  # Device IDs that the operator chose
    device_types: tuple[str, ...] = ()  # Device types that the operator chose
