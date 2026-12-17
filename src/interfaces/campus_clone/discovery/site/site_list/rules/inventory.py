"""Cross-page checks for a complete site list: bounds, total stability, unique IDs, and final count."""

from src.interfaces.campus_clone.discovery.site.site_list.schema.errors import SiteDiscoveryError
from src.interfaces.campus_clone.discovery.site.site_list.schema.inputs import DiscoveryBounds
from src.interfaces.campus_clone.discovery.site.site_list.schema.page_protocols import PagingCalculator
from src.interfaces.campus_clone.discovery.site.site_list.schema.records import PageMetadata, SiteRecord


class InventoryRules:
    """Reject an incomplete, excess, or inconsistent site list instead of truncating it."""

    def __init__(self, paging: PagingCalculator) -> None:
        """Store the paging arithmetic that the bounds check uses."""
        self._paging = paging

    def require_within_bounds(self, metadata: PageMetadata, bounds: DiscoveryBounds) -> int:
        """Return the page count when the total fits the bounds. Reject excess instead of truncating."""
        if metadata.total > bounds.max_records:  # Too many sites means that the result would be incomplete
            raise SiteDiscoveryError(
                f"organization reports {metadata.total} sites, above the limit of {bounds.max_records}"
            )
        page_count = self._paging.page_count_for_total(metadata.total, bounds.page_size)  # Pages needed for this total
        if page_count > bounds.max_pages:  # Too many pages means that the result would be incomplete
            raise SiteDiscoveryError(f"organization needs {page_count} pages, above the limit of {bounds.max_pages}")
        return page_count

    @staticmethod
    def require_stable_total(first: PageMetadata, current: PageMetadata, page_number: int) -> None:
        """Reject a total that changes between pages, because the count drifted during paging."""
        if current.total != first.total:  # A changed total means that the organization changed mid-read
            raise SiteDiscoveryError(
                f"page {page_number} reports {current.total} sites but page 1 reported {first.total}"
            )

    @staticmethod
    def require_unique_ids(records: list[SiteRecord]) -> None:
        """Reject a repeated site ID. Compare IDs without case, because UUID case is not significant."""
        seen: set[str] = set()  # Track each normalized site ID that appeared so far
        for position, record in enumerate(records, start=1):  # Check the sites in page order
            key = record.site_id.lower()  # Normalize the ID before the comparison
            if key in seen:  # A repeated ID means that two entries claim the same site
                raise SiteDiscoveryError(f"site entry {position} repeats an earlier site ID")
            seen.add(key)  # Remember this ID for the entries that follow

    @staticmethod
    def require_final_count(records: list[SiteRecord], total: int) -> None:
        """Require the number of collected sites to equal the total that every page reported."""
        if len(records) != total:  # A mismatch means that the paged sum does not equal the reported total
            raise SiteDiscoveryError(f"collected {len(records)} sites but the paging total is {total}")
