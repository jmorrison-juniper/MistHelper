"""Protocols for the collaborators that the site reader and the composition module wire together."""

from typing import Protocol

from mistapi import APISession

from src.interfaces.campus_clone.discovery.site.site_list.schema.inputs import DiscoveryBounds
from src.interfaces.campus_clone.discovery.site.site_list.schema.records import (
    PageMetadata,
    PageResult,
    SiteRecord,
)


class SiteListFunction(Protocol):
    """Read function with the same arguments as the Mist SDK listOrgSites call."""

    def __call__(
        self,
        mist_session: APISession,
        org_id: str,
        limit: int | None = None,
        page: int | None = None,
    ) -> object:
        """Return the raw SDK response for one page of the organization site list."""


class PageValidator(Protocol):
    """Turn one raw SDK response into a validated page, or raise SiteDiscoveryError."""

    def validate_page(self, response: object, org_id: str, page_number: int, page_size: int) -> PageResult:
        """Return the validated page. Raise SiteDiscoveryError for any missing or inconsistent evidence."""


class FieldCheck(Protocol):
    """Check one request or response value and raise SiteDiscoveryError when it is invalid."""

    def require_uuid(self, field_name: str, value: object) -> str:
        """Return the value when it is a UUID string."""

    def optional_text(self, field_name: str, value: object) -> str | None:
        """Return None for a missing value, or the value when it is printable text."""


class CollectionCheck(Protocol):
    """Check the cross-page properties of a complete site list."""

    def require_within_bounds(self, metadata: PageMetadata, bounds: DiscoveryBounds) -> int:
        """Return the page count when the total fits the bounds."""

    def require_stable_total(self, first: PageMetadata, current: PageMetadata, page_number: int) -> None:
        """Reject a total that changes between pages."""

    def require_unique_ids(self, records: list[SiteRecord]) -> None:
        """Reject a site ID that appears more than once."""

    def require_final_count(self, records: list[SiteRecord], total: int) -> None:
        """Reject a collected count that differs from the reported total."""
