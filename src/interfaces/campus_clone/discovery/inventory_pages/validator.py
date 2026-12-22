"""Validate page counts and identifiers without claiming source snapshot consistency."""

import logging
from collections.abc import Sequence

from src.interfaces.campus_clone.discovery.inventory_pages.schemas import (
    InventoryEvidenceError,
    InventoryPage,
    InventoryResult,
)

LOGGER = logging.getLogger(__name__)


class PageRules:
    """Validate the collection and the metadata shared across its pages."""

    @staticmethod
    def require_pages(pages: object) -> tuple[InventoryPage, ...]:
        """Reject missing, empty, text, and mistyped page collections."""
        if pages is None:
            raise InventoryEvidenceError("Inventory evidence is missing. No pages were supplied.")
        if isinstance(pages, (str, bytes)) or not isinstance(pages, Sequence):
            raise InventoryEvidenceError("Inventory pages must be a sequence of InventoryPage objects")
        page_tuple = tuple(pages)
        if not page_tuple:
            raise InventoryEvidenceError("Inventory evidence is missing. An empty page list is not an empty inventory.")
        for index, page in enumerate(page_tuple):
            if not isinstance(page, InventoryPage):
                raise InventoryEvidenceError(f"Item {index} is not an InventoryPage object")
        return page_tuple

    @staticmethod
    def require_same_metadata(pages: tuple[InventoryPage, ...]) -> None:
        """Require one scope, page size, and advertised total."""
        first_page = pages[0]
        for page in pages:
            if page.resource_scope != first_page.resource_scope:
                raise InventoryEvidenceError("Inconsistent evidence: pages name different resource scopes")
            if page.page_size != first_page.page_size:
                raise InventoryEvidenceError("Inconsistent evidence: pages declare different page sizes")
            if page.advertised_total != first_page.advertised_total:
                raise InventoryEvidenceError("Inconsistent evidence: pages advertise different totals")

    @staticmethod
    def order_consecutive(pages: tuple[InventoryPage, ...]) -> tuple[InventoryPage, ...]:
        """Return pages in order after rejecting gaps and repeated numbers."""
        page_numbers = [page.page_number for page in pages]
        if len(set(page_numbers)) != len(page_numbers):
            raise InventoryEvidenceError("Inconsistent evidence: two pages declare the same page number")
        ordered = tuple(sorted(pages, key=lambda page: page.page_number))
        if [page.page_number for page in ordered] != list(range(1, len(ordered) + 1)):
            raise InventoryEvidenceError("Incomplete evidence: page numbers must be consecutive and start at 1")
        return ordered

    @staticmethod
    def require_count(ordered: tuple[InventoryPage, ...]) -> None:
        """Require the page count that the advertised total needs."""
        total = ordered[0].advertised_total
        page_size = ordered[0].page_size
        needed_pages = 1 if total == 0 else (total + page_size - 1) // page_size
        if len(ordered) < needed_pages:
            raise InventoryEvidenceError(
                f"Incomplete evidence: expected {needed_pages} pages but received {len(ordered)}"
            )
        if len(ordered) > needed_pages:
            raise InventoryEvidenceError(
                f"Inconsistent evidence: expected {needed_pages} pages but received {len(ordered)}"
            )


class RecordRules:
    """Validate record counts and identifiers across ordered pages."""

    @classmethod
    def require_counts(cls, ordered: tuple[InventoryPage, ...]) -> None:
        """Require each page to hold the record count implied by its metadata."""
        total = ordered[0].advertised_total
        page_size = ordered[0].page_size
        for page in ordered:
            expected = cls._expected_for_position(page.page_number, total, page_size)
            if page.expected_record_count != expected:
                raise InventoryEvidenceError(
                    f"Inconsistent evidence: page {page.page_number} declares {page.expected_record_count} records "
                    f"but the metadata implies {expected}"
                )
            if len(page.records) != page.expected_record_count:
                raise InventoryEvidenceError(
                    f"Incomplete evidence: page {page.page_number} holds {len(page.records)} records "
                    f"but expects {page.expected_record_count}"
                )

    @staticmethod
    def _expected_for_position(page_number: int, total: int, page_size: int) -> int:
        """Return the record count implied by one page position."""
        if total == 0:
            return 0
        first_index = (page_number - 1) * page_size
        return min(page_size, total - first_index)

    @classmethod
    def checked_ids(cls, ordered: tuple[InventoryPage, ...]) -> tuple[str, ...]:
        """Require a full page sequence before accepting any identities."""
        cls.require_counts(ordered)
        return cls.require_unique_ids(ordered)

    @staticmethod
    def require_unique_ids(ordered: tuple[InventoryPage, ...]) -> tuple[str, ...]:
        """Return ordered identifiers after rejecting duplicates and count mismatches."""
        seen_ids: set[str] = set()
        record_ids: list[str] = []
        for page in ordered:
            for record in page.records:
                if record.record_id in seen_ids:
                    raise InventoryEvidenceError(f"Duplicate record identifier on page {page.page_number}")
                seen_ids.add(record.record_id)
                record_ids.append(record.record_id)
        if len(record_ids) != ordered[0].advertised_total:
            raise InventoryEvidenceError("Inconsistent evidence: record count does not match the advertised total")
        return tuple(record_ids)


class InventoryPageValidator:
    """Validate inventory pages without authorizing any operation."""

    def validate(self, pages: object) -> InventoryResult:
        """Return checked identifiers or reject inconsistent evidence."""
        LOGGER.info("Validating inventory page evidence")
        ordered = self._ordered_pages(pages)
        result = InventoryResult(
            resource_scope=ordered[0].resource_scope,
            advertised_total=ordered[0].advertised_total,
            page_count=len(ordered),
            record_ids=RecordRules.checked_ids(ordered),
        )
        LOGGER.debug("Validated %d pages and %d records", result.page_count, len(result.record_ids))
        return result

    @staticmethod
    def _ordered_pages(pages: object) -> tuple[InventoryPage, ...]:
        """Check shared metadata and return the complete page sequence."""
        page_tuple = PageRules.require_pages(pages)
        PageRules.require_same_metadata(page_tuple)
        ordered = PageRules.order_consecutive(page_tuple)
        PageRules.require_count(ordered)
        return ordered
