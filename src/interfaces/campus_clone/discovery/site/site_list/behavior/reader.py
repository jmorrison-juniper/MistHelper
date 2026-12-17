"""Run bounded, read-only site list requests for one organization and validate every page."""

import logging

import requests  # Transport error types that the Mist SDK raises when a request fails
from mistapi import APISession

from src.interfaces.campus_clone.discovery.site.site_list.schema.errors import SiteDiscoveryError
from src.interfaces.campus_clone.discovery.site.site_list.schema.inputs import DiscoveryBounds
from src.interfaces.campus_clone.discovery.site.site_list.schema.read_protocols import (
    CollectionCheck,
    FieldCheck,
    PageValidator,
    SiteListFunction,
)
from src.interfaces.campus_clone.discovery.site.site_list.schema.records import PageResult, SiteDiscoveryResult

LOGGER = logging.getLogger(__name__)
DEFAULT_BOUNDS = DiscoveryBounds()  # Shared immutable default so no call sits in an argument default


class SiteDiscovery:
    """Run bounded, read-only site list requests for one organization and validate every page."""

    def __init__(
        self,
        list_function: SiteListFunction,
        page_validator: PageValidator,
        fields: FieldCheck,
        collection: CollectionCheck,
    ) -> None:
        """Store the injected read function and checks. The composition module supplies each one."""
        self._list_function = list_function
        self._validator = page_validator
        self._fields = fields
        self._collection = collection

    def discover(
        self,
        mist_session: APISession,
        org_id: str,
        bounds: DiscoveryBounds = DEFAULT_BOUNDS,
    ) -> SiteDiscoveryResult:
        """Return validated site candidates without asserting a complete snapshot."""
        checked_org_id = self._fields.require_uuid("org_id", org_id)  # Reject a bad organization ID before any request
        LOGGER.info("Discovering sites for organization %s with page size %d", checked_org_id, bounds.page_size)
        first_page = self._fetch_page(mist_session, checked_org_id, 1, bounds.page_size)
        page_count = self._collection.require_within_bounds(first_page.metadata, bounds)  # Reject excess first
        records = list(first_page.records)
        for page_number in range(2, page_count + 1):  # Read each remaining page that the total implies
            page = self._fetch_page(mist_session, checked_org_id, page_number, bounds.page_size)
            self._collection.require_stable_total(first_page.metadata, page.metadata, page_number)  # Detect drift
            records.extend(page.records)
        self._collection.require_unique_ids(records)  # Reject a site ID that appears on more than one page or entry
        self._collection.require_final_count(records, first_page.metadata.total)  # Confirm the sum matches the total
        LOGGER.debug("Discovered %d sites across %d pages", len(records), page_count)  # Log the final count
        return SiteDiscoveryResult(
            org_id=checked_org_id,
            total=first_page.metadata.total,
            page_count=page_count,
            sites=tuple(records),
        )

    def _fetch_page(self, mist_session: APISession, org_id: str, page_number: int, page_size: int) -> PageResult:
        """Request one page and validate it before the caller uses any value from it."""
        LOGGER.info("Requesting site page %d for organization %s", page_number, org_id)
        response = self._call_list_function(mist_session, org_id, page_number, page_size)
        page = self._validator.validate_page(response, org_id, page_number, page_size)  # Check before use
        LOGGER.debug("Site page %d validated with %d entries", page_number, len(page.records))
        return page

    def _call_list_function(
        self,
        mist_session: APISession,
        org_id: str,
        page_number: int,
        page_size: int,
    ) -> object:
        """Call the read function once. Convert only transport failures into a safe error."""
        try:
            response = self._list_function(mist_session, org_id, limit=page_size, page=page_number)  # One GET call
        except (requests.RequestException, OSError) as error:  # Catch only transport failures, not every error
            failure_type = type(error).__name__  # Keep the type name for operators and drop the message text
            LOGGER.error("listOrgSites transport failure on page %d with error type %s", page_number, failure_type)
            # Raise without a cause, so SDK exception text never reaches a traceback.
            raise SiteDiscoveryError("site list request failed before a response") from None
        LOGGER.debug("listOrgSites returned a response object for page %d", page_number)  # Log the arrival
        return response
