"""HTTP status and shape checks for one SDK page: status, requested paging, body type, and entry count."""

from src.interfaces.campus_clone.discovery.site.site_list.schema.errors import SiteDiscoveryError
from src.interfaces.campus_clone.discovery.site.site_list.schema.page_protocols import PagingCalculator
from src.interfaces.campus_clone.discovery.site.site_list.schema.records import PageMetadata

HTTP_OK = 200  # The only HTTP status that carries a valid site page
HTTP_AUTH_FAILURES = frozenset({401, 403})  # Statuses that mean the token lacks the right to list sites


class ResponseStatusRules:
    """Require HTTP 200 and name each failure class for operators."""

    @staticmethod
    def require_success(response: object) -> None:
        """Require HTTP 200. A missing or non-integer status is never treated as success."""
        status = getattr(response, "status_code", None)  # Read the HTTP status that the SDK recorded
        if isinstance(status, bool) or not isinstance(status, int):  # Reject a missing or non-integer status
            raise SiteDiscoveryError("response has no integer HTTP status code")
        if status == HTTP_OK:  # Only status 200 carries the site list
            return
        if status in HTTP_AUTH_FAILURES:  # Name authorization failures so operators check the token rights
            raise SiteDiscoveryError(f"Mist denied the site list with HTTP {status}, so authorization is missing")
        if 400 <= status < 500:  # Other client errors mean that the request failed
            raise SiteDiscoveryError(f"Mist returned client error HTTP {status}")
        if status >= 500:  # Server errors mean that the service failed
            raise SiteDiscoveryError(f"Mist returned server error HTTP {status}")
        raise SiteDiscoveryError(f"Mist returned unexpected HTTP status {status}")


class PageShapeRules:
    """Reject a page whose paging, body, or entry count disagrees with the request."""

    def __init__(self, paging: PagingCalculator) -> None:
        """Store the paging arithmetic that the entry count check uses."""
        self._paging = paging

    @staticmethod
    def require_requested_paging(metadata: PageMetadata, page_number: int, page_size: int) -> None:
        """Require the page and the page size that the request asked for."""
        if metadata.page != page_number:  # Mist must return the page that the request named
            raise SiteDiscoveryError(f"paging header names page {metadata.page} but page {page_number} was requested")
        if metadata.limit != page_size:  # Mist must apply the page size that the request named
            raise SiteDiscoveryError(f"paging header names page size {metadata.limit} but {page_size} was requested")

    @staticmethod
    def require_entry_list(data: object) -> list[object]:
        """Return the body when it is a JSON array. An empty array is valid only when the headers agree."""
        if not isinstance(data, list):  # The site list schema defines a JSON array
            raise SiteDiscoveryError("response body must be a list of sites")
        return data

    def require_entry_count(self, metadata: PageMetadata, page_number: int, page_size: int, count: int) -> None:
        """Require the exact entry count that the total and the page position imply."""
        expected = self._paging.expected_records_on_page(metadata.total, page_size, page_number)
        if count != expected:  # A short page is incomplete, and a long page is inconsistent
            raise SiteDiscoveryError(
                f"page {page_number} holds {count} site entries but the paging headers imply {expected}"
            )
