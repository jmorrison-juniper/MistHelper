"""Protocols for the page-level collaborators that the site page validator receives through injection."""

from typing import Protocol

from src.interfaces.campus_clone.discovery.site.site_list.schema.records import PageMetadata


class ResponseStatusCheck(Protocol):
    """Require HTTP 200 for one SDK response."""

    def require_success(self, response: object) -> None:
        """Raise SiteDiscoveryError unless the response status is HTTP 200."""


class PagingHeaderReader(Protocol):
    """Read the three paging headers from one SDK response."""

    def read_metadata(self, response: object) -> PageMetadata:
        """Return the paging values. Raise SiteDiscoveryError when a header is absent or malformed."""


class PagingCalculator(Protocol):
    """Paging arithmetic for one reported total."""

    def expected_records_on_page(self, total: int, page_size: int, page_number: int) -> int:
        """Return the entry count that one page must hold for the reported total."""

    def page_count_for_total(self, total: int, page_size: int) -> int:
        """Return the number of pages that the total needs."""


class PageShapeCheck(Protocol):
    """Check the requested paging, the body type, and the entry count of one page."""

    def require_requested_paging(self, metadata: PageMetadata, page_number: int, page_size: int) -> None:
        """Require the page and the page size that the request asked for."""

    def require_entry_list(self, data: object) -> list[object]:
        """Return the body when it is a JSON array."""

    def require_entry_count(self, metadata: PageMetadata, page_number: int, page_size: int, count: int) -> None:
        """Require the exact entry count that the total and the page position imply."""
