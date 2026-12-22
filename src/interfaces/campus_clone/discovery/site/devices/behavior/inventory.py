"""Read every page of one site device list with bounded GET requests and fail closed on any gap.

The reader receives its SDK read function and its page validator by injection. It never imports
another behavior module. A successful result is candidate evidence, not a proven consistent snapshot.
"""

import logging  # Record each discovery step for operators
from abc import abstractmethod
from dataclasses import dataclass
from typing import Protocol, TypedDict, Unpack

import requests  # Transport error types that the Mist SDK raises when a request fails
from mistapi import APISession  # Session type that the read function accepts

from src.interfaces.campus_clone.discovery.site.devices.rules.field_rules import FieldRules
from src.interfaces.campus_clone.discovery.site.devices.rules.inventory import InventoryRules
from src.interfaces.campus_clone.discovery.site.devices.schema.constants import ALL_DEVICE_TYPES
from src.interfaces.campus_clone.discovery.site.devices.schema.errors import SiteDeviceInventoryError
from src.interfaces.campus_clone.discovery.site.devices.schema.inputs import DeviceInventoryBounds
from src.interfaces.campus_clone.discovery.site.devices.schema.records import (
    DeviceInventoryResult,
    DeviceRecord,
    PageResult,
)

LOGGER = logging.getLogger(__name__)  # Module logger for discovery progress


class DeviceQuery(TypedDict):
    """Require all three SDK keywords so the default AP filter never applies."""

    type: str
    limit: int
    page: int


class DeviceListFunction(Protocol):
    """Read function with the arguments that this reader passes to the Mist SDK listSiteDevices call."""

    @abstractmethod
    def __call__(
        self,
        mist_session: APISession,
        site_id: str,
        **query: Unpack[DeviceQuery],
    ) -> object:
        """Return the raw SDK response for one page of the site device list."""


class PageValidating(Protocol):
    """Validator that turns one raw response into a checked page or raises SiteDeviceInventoryError."""

    @abstractmethod
    def validate_page(self, response: object, site_id: str, page_number: int, page_size: int) -> PageResult:
        """Return the validated page for the requested position."""


@dataclass(frozen=True, slots=True, repr=False)
class SiteDeviceInventory:
    """Run bounded, read-only device list requests for one site and validate every page."""

    list_function: DeviceListFunction
    page_validator: PageValidating

    def discover(
        self,
        mist_session: APISession,
        site_id: str,
        bounds: DeviceInventoryBounds,
    ) -> DeviceInventoryResult:
        """Return validated device candidates. The result is not a proven consistent snapshot."""
        checked_site_id = FieldRules.require_uuid("site_id", site_id)  # Reject a bad site ID before any request
        checked_bounds = DeviceInventoryBounds.checked(bounds)  # Reject a bad bounds object before any request
        LOGGER.info("Discovering all device types with page size %d.", checked_bounds.page_size)
        first_page = self._fetch_page(mist_session, checked_site_id, 1, checked_bounds.page_size)  # Read page 1 first
        return self._inventory(mist_session, checked_site_id, first_page, checked_bounds)

    def _inventory(
        self, session: APISession, site_id: str, first_page: PageResult, bounds: DeviceInventoryBounds
    ) -> DeviceInventoryResult:
        """Reject an excessive total before retrieving the remaining pages."""
        page_count = InventoryRules.require_within_bounds(first_page.metadata, bounds)
        records = self._records(session, site_id, first_page, page_count)
        LOGGER.warning("Device inventory is not a proven consistent snapshot.")
        LOGGER.debug("Discovered %d devices across %d pages", len(records), page_count)  # Log the final count
        return DeviceInventoryResult(
            site_id=site_id,
            total=first_page.metadata.total,
            page_count=page_count,
            devices=records,
        )

    def _records(
        self, session: APISession, site_id: str, first: PageResult, page_count: int
    ) -> tuple[DeviceRecord, ...]:
        """Check every page against the first page before returning any devices."""
        records = list(first.records)
        for number in range(2, page_count + 1):
            page = self._fetch_page(session, site_id, number, first.metadata.limit)
            InventoryRules.require_stable_total(first.metadata, page.metadata, number)
            records.extend(page.records)
        InventoryRules.require_unique_ids(records)
        InventoryRules.require_final_count(records, first.metadata.total)
        return tuple(records)

    def _fetch_page(self, mist_session: APISession, site_id: str, page_number: int, page_size: int) -> PageResult:
        """Request one page and validate it before the caller uses any value from it."""
        LOGGER.info("Requesting device page %d.", page_number)
        response = self._call_list_function(mist_session, site_id, page_number, page_size)  # Send one read request
        page = self.page_validator.validate_page(response, site_id, page_number, page_size)  # Check before use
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
            response = self.list_function(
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
