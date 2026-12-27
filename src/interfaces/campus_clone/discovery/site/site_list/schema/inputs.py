"""Caller inputs for one site list read. Each value is checked when it is built."""

from dataclasses import dataclass

from src.interfaces.campus_clone.discovery.site.site_list.schema.errors import SiteDiscoveryError

MAX_PAGE_SIZE = 1000  # Largest page size that Mist accepts for one request
MAX_PAGES = 100  # Hard ceiling on the number of pages that one discovery may read
MAX_RECORDS = 10000  # Hard ceiling on the number of sites that one discovery may accept


@dataclass(frozen=True)
class DiscoveryBounds:
    """Explicit limits for one discovery. Each value must stay inside a fixed ceiling."""

    page_size: int = 100  # Records requested per page
    max_pages: int = 20  # Pages that one discovery may read before it rejects the result
    max_records: int = 2000  # Sites that one discovery may accept before it rejects the result

    def __post_init__(self) -> None:
        """Reject a bound that is not an integer or that falls outside its ceiling."""
        self._require_range("page_size", self.page_size, MAX_PAGE_SIZE)  # Page size needs 1 to the page ceiling
        self._require_range("max_pages", self.max_pages, MAX_PAGES)  # Page count needs 1 to the page ceiling
        self._require_range("max_records", self.max_records, MAX_RECORDS)  # Record count needs 1 to the record ceiling

    @staticmethod
    def _require_range(field_name: str, value: object, ceiling: int) -> None:
        """Require an integer from 1 through the ceiling. Booleans are not integers here."""
        if isinstance(value, bool) or not isinstance(value, int):  # bool is an int subclass, so reject it first
            raise SiteDiscoveryError(f"{field_name} must be an integer")
        if value < 1 or value > ceiling:  # Keep the value inside the fixed range
            raise SiteDiscoveryError(f"{field_name} must be from 1 through {ceiling}")
