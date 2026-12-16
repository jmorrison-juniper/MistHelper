"""Validate one SDK device page and convert each entry into a record with only its identifiers and type."""

import logging  # Record each validation step for operators
from collections.abc import Mapping  # Read each entry without trusting its exact type

from src.interfaces.campus_clone.discovery.site.devices.rules.field_rules import FieldRules
from src.interfaces.campus_clone.discovery.site.devices.rules.paging import HeaderRules, expected_records_on_page
from src.interfaces.campus_clone.discovery.site.devices.rules.status import ResponseStatusRules
from src.interfaces.campus_clone.discovery.site.devices.schema.errors import SiteDeviceInventoryError
from src.interfaces.campus_clone.discovery.site.devices.schema.records import DeviceRecord, PageMetadata, PageResult

LOGGER = logging.getLogger(__name__)  # Module logger for validation progress


class DevicePageValidator:
    """Validate status, paging headers, body shape, and each entry. Missing evidence always fails."""

    def validate_page(self, response: object, site_id: str, page_number: int, page_size: int) -> PageResult:
        """Return the validated page. Raise SiteDeviceInventoryError for any missing or inconsistent evidence."""
        LOGGER.info("Validating device page %d of site %s", page_number, site_id)  # Log before the checks run
        ResponseStatusRules.require_success(response)  # Reject every status other than HTTP 200
        metadata = HeaderRules.read_metadata(response)  # Read the paging headers, failing closed when missing
        self._require_requested_paging(metadata, page_number, page_size)  # Reject a page or size that differs
        entries = self._require_entry_list(getattr(response, "data", None))  # Reject a body that is not a list
        self._require_entry_count(metadata, page_number, page_size, len(entries))  # Reject a short or long page
        records = tuple(
            self._parse_entry(entry, site_id, position) for position, entry in enumerate(entries, start=1)
        )  # Convert each entry in order, stopping at the first malformed one
        LOGGER.debug("Validated %d device entries on page %d", len(records), page_number)  # Log the accepted count
        return PageResult(metadata=metadata, records=records)

    @staticmethod
    def _require_requested_paging(metadata: PageMetadata, page_number: int, page_size: int) -> None:
        """Require the page and the page size that the request asked for."""
        if metadata.page != page_number:  # Mist must return the page that the request named
            raise SiteDeviceInventoryError(
                f"paging header names page {metadata.page} but page {page_number} was requested"
            )
        if metadata.limit != page_size:  # Mist must apply the page size that the request named
            raise SiteDeviceInventoryError(
                f"paging header names page size {metadata.limit} but {page_size} was requested"
            )

    @staticmethod
    def _require_entry_list(data: object) -> list[object]:
        """Return the body when it is a JSON array. An empty array is valid only when the headers agree."""
        if not isinstance(data, list):  # The device list schema defines a JSON array
            raise SiteDeviceInventoryError("response body must be a list of devices")
        return data

    @staticmethod
    def _require_entry_count(metadata: PageMetadata, page_number: int, page_size: int, count: int) -> None:
        """Require the exact entry count that the total and the page position imply."""
        expected = expected_records_on_page(metadata.total, page_size, page_number)  # Count implied by the headers
        if count != expected:  # A short page is incomplete, and a long page is inconsistent
            raise SiteDeviceInventoryError(
                f"page {page_number} holds {count} device entries but the paging headers imply {expected}"
            )

    @staticmethod
    def _parse_entry(entry: object, site_id: str, position: int) -> DeviceRecord:
        """Validate one device object and return a record with only its identifiers and type."""
        if not isinstance(entry, Mapping):  # Each entry must be one JSON object
            raise SiteDeviceInventoryError(f"device entry {position} must be an object")
        device_id = FieldRules.require_uuid(f"device entry {position} id", entry.get("id"))  # Identify the device
        entry_site_id = FieldRules.require_uuid(f"device entry {position} site_id", entry.get("site_id"))  # Check site
        if entry_site_id.lower() != site_id.lower():  # A different site means the entry is not ours
            raise SiteDeviceInventoryError(f"device entry {position} names a different site")
        device_type = FieldRules.require_device_type(f"device entry {position} type", entry.get("type"))  # Keep type
        return DeviceRecord(device_id=device_id, site_id=entry_site_id, device_type=device_type)
