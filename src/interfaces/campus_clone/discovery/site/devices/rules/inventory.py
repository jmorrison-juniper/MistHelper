"""Check inventory bounds and consistency before the reader returns device records."""

from src.interfaces.campus_clone.discovery.site.devices.rules.paging import page_count_for_total
from src.interfaces.campus_clone.discovery.site.devices.schema.errors import SiteDeviceInventoryError
from src.interfaces.campus_clone.discovery.site.devices.schema.inputs import DeviceInventoryBounds
from src.interfaces.campus_clone.discovery.site.devices.schema.records import DeviceRecord, PageMetadata


class InventoryRules:
    """Reject incomplete or inconsistent device inventory results."""

    @staticmethod
    def require_within_bounds(metadata: PageMetadata, bounds: DeviceInventoryBounds) -> int:
        """Return the page count when the total fits the bounds."""
        if metadata.total > bounds.max_records:
            raise SiteDeviceInventoryError(
                f"site reports {metadata.total} devices, above the limit of {bounds.max_records}"
            )
        page_count = page_count_for_total(metadata.total, bounds.page_size)
        if page_count > bounds.max_pages:
            raise SiteDeviceInventoryError(f"site needs {page_count} pages, above the limit of {bounds.max_pages}")
        return page_count

    @staticmethod
    def require_stable_total(first: PageMetadata, current: PageMetadata, page_number: int) -> None:
        """Reject a total that changes between pages."""
        if current.total != first.total:
            raise SiteDeviceInventoryError(
                f"page {page_number} reports {current.total} devices but page 1 reported {first.total}"
            )

    @staticmethod
    def require_unique_ids(records: list[DeviceRecord]) -> None:
        """Reject a repeated device identifier, regardless of case."""
        seen: set[str] = set()
        for position, record in enumerate(records, start=1):
            key = record.device_id.lower()
            if key in seen:
                raise SiteDeviceInventoryError(f"device entry {position} repeats an earlier device ID")
            seen.add(key)

    @staticmethod
    def require_final_count(records: list[DeviceRecord], total: int) -> None:
        """Require the collected device count to match the paging total."""
        if len(records) != total:
            raise SiteDeviceInventoryError(f"collected {len(records)} devices but the paging total is {total}")
