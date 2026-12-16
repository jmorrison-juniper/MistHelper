"""Read every page of one site device list with bounded GET requests and fail closed on any gap.

The reader receives its SDK read function and its page validator by injection. It never imports
another behavior module. A successful result is candidate evidence, not a proven consistent snapshot.
"""

import logging  # Record each discovery step for operators
from typing import Protocol  # Describe the injected read function and validator

import requests  # Transport error types that the Mist SDK raises when a request fails
from mistapi import APISession  # Session type that the read function accepts

from src.interfaces.campus_clone.discovery.site.devices.rules.field_rules import FieldRules
from src.interfaces.campus_clone.discovery.site.devices.rules.inventory import InventoryRules
from src.interfaces.campus_clone.discovery.site.devices.schema.constants import ALL_DEVICE_TYPES
from src.interfaces.campus_clone.discovery.site.devices.schema.errors import SiteDeviceInventoryError
from src.interfaces.campus_clone.discovery.site.devices.schema.inputs import DeviceInventoryBounds
from src.interfaces.campus_clone.discovery.site.devices.schema.records import (
    DeviceInventoryResult,
    PageResult,
)

LOGGER = logging.getLogger(__name__)  # Module logger for discovery progress


class DeviceListFunction(Protocol):
    """Read function with the arguments that this reader passes to the Mist SDK listSiteDevices call."""

    def __call__(
        self,
        mist_session: APISession,
        site_id: str,
        type: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> object:
        """Return the raw SDK response for one page of the site device list."""


class PageValidating(Protocol):
    """Validator that turns one raw response into a checked page or raises SiteDeviceInventoryError."""

    def validate_page(self, response: object, site_id: str, page_number: int, page_size: int) -> PageResult:
        """Return the validated page for the requested position."""


class SiteDeviceInventory:
    """Run bounded, read-only device list requests for one site and validate every page."""

    def __init__(self, list_function: DeviceListFunction, page_validator: PageValidating) -> None:
        """Store the injected read function and validator. The reader never builds its own."""
        self._list_function = list_function  # Read-only function that performs one page request
        self._page_validator = page_validator  # Validator for status, paging headers, and entries

    def discover(
        self,
        mist_session: APISession,
        site_id: str,
        bounds: DeviceInventoryBounds,
    ) -> DeviceInventoryResult:
        """Return validated device candidates. The result is not a proven consistent snapshot."""
        checked_site_id = FieldRules.require_uuid("site_id", site_id)  # Reject a bad site ID before any request
        checked_bounds = DeviceInventoryBounds.checked(bounds)  # Reject a bad bounds object before any request
        LOGGER.info(
            "Discovering devices for site %s with type all and page size %d",
            checked_site_id,
            checked_bounds.page_size,
        )  # Log only after the inputs pass their checks
        first_page = self._fetch_page(mist_session, checked_site_id, 1, checked_bounds.page_size)  # Read page 1 first
        page_count = InventoryRules.require_within_bounds(first_page.metadata, checked_bounds)  # Reject excess first

        records = list(first_page.records)  # Collect the devices in page order, starting with page 1
        for page_number in range(2, page_count + 1):  # Read each remaining page that the total implies
            page = self._fetch_page(mist_session, checked_site_id, page_number, checked_bounds.page_size)
            InventoryRules.require_stable_total(first_page.metadata, page.metadata, page_number)  # Detect count drift
            records.extend(page.records)  # Keep the devices from this page in order
        InventoryRules.require_unique_ids(records)  # Reject a device ID that appears on more than one entry
        InventoryRules.require_final_count(records, first_page.metadata.total)  # Confirm the sum matches the total
        LOGGER.warning("Device inventory for site %s is not a proven consistent snapshot", checked_site_id)
        LOGGER.debug("Discovered %d devices across %d pages", len(records), page_count)  # Log the final count
        return DeviceInventoryResult(
            site_id=checked_site_id,
            total=first_page.metadata.total,
            page_count=page_count,
            devices=tuple(records),
        )

    def _fetch_page(self, mist_session: APISession, site_id: str, page_number: int, page_size: int) -> PageResult:
        """Request one page and validate it before the caller uses any value from it."""
        LOGGER.info("Requesting device page %d for site %s", page_number, site_id)  # Log before the request
        response = self._call_list_function(mist_session, site_id, page_number, page_size)  # Send one read request
        page = self._page_validator.validate_page(response, site_id, page_number, page_size)  # Check before use
        LOGGER.debug("Device page %d validated with %d entries", page_number, len(page.records))  # Log the result
        return page

    def _call_list_function(
        self,
        mist_session: APISession,
        site_id: str,
        page_number: int,
        page_size: int,
    ) -> object:
        """Call the read function once with type all and no name filter. Convert transport failures only."""
        try:
            response = self._list_function(
                mist_session,
                site_id,
                type=ALL_DEVICE_TYPES,  # Explicit type, because the SDK default returns access points only
                limit=page_size,  # Bounded page size for this request
                page=page_number,  # One-based page number that the paging headers imply
            )  # One GET call
        except (requests.RequestException, OSError) as error:  # Catch only transport failures, not every error
            failure_type = type(error).__name__  # Keep the type name and drop the message text
        else:
            LOGGER.debug("listSiteDevices returned a response object for page %d", page_number)  # Log the arrival
            return response
        # Raise after the handler ends, so no exception is active and __context__ stays None.
        LOGGER.error("listSiteDevices transport failure on page %d with error type %s", page_number, failure_type)
        raise SiteDeviceInventoryError("device list request failed before a response")
