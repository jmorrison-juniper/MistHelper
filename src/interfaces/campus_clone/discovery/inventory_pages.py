"""Validate page counts and identifiers before a caller uses inventory data.

The module uses only the standard library. It does not call the Mist API, the file system, or any
other project module. It treats missing, malformed, and inconsistent evidence as an error. It never
treats missing data as an empty page. These checks do not prove a consistent source snapshot.
The caller must validate the response status and metadata against the source separately.
"""

from __future__ import annotations

import logging  # Record each validation step for operators
from collections.abc import Sequence  # Accept any ordered, non-text collection of pages
from dataclasses import dataclass  # Build immutable evidence records

LOGGER = logging.getLogger(__name__)  # Module logger for validation progress
MAX_PAGE_SIZE = 1000  # Largest page size that the tool accepts for one request


class InventoryEvidenceError(ValueError):
    """Report the first missing, malformed, or inconsistent inventory evidence."""


class FieldRules:
    """Check one field of inventory evidence. Each check raises InventoryEvidenceError on failure."""

    @staticmethod
    def require_token(field_name: str, value: object) -> str:
        """Return the value when it is a nonblank string without outer whitespace."""
        if not isinstance(value, str):  # Reject every value that is not text
            raise InventoryEvidenceError(f"{field_name} must be a string")
        if not value.strip() or value != value.strip():  # Reject blank and padded text
            raise InventoryEvidenceError(f"{field_name} must be nonblank with no leading or trailing spaces")
        if not value.isprintable():
            raise InventoryEvidenceError(f"{field_name} must contain printable text")
        return value

    @staticmethod
    def require_int(field_name: str, value: object, minimum: int, maximum: int | None = None) -> int:
        """Return the value when it is an integer inside the allowed range. Booleans are not integers here."""
        if not isinstance(value, int) or isinstance(value, bool):  # bool is an int subclass, so reject it first
            raise InventoryEvidenceError(f"{field_name} must be an integer")
        if value < minimum or (maximum is not None and value > maximum):  # Keep the value inside the range
            raise InventoryEvidenceError(f"{field_name} is out of range: {value}")
        return value


@dataclass(frozen=True)
class InventoryRecord:
    """One inventory record with a stable identifier assigned by the source."""

    record_id: str  # Stable identifier that the source assigns to this record

    def __post_init__(self) -> None:
        """Reject a record whose identifier is blank or padded."""
        FieldRules.require_token("record_id", self.record_id)  # Check the identifier before any use


@dataclass(frozen=True)
class InventoryPage:
    """One read-only page of inventory evidence with its declared metadata."""

    resource_scope: str  # Explicit scope that names the resource set this page belongs to
    page_number: int  # One-based position of this page in the complete inventory
    page_size: int  # Maximum number of records that one page can hold
    advertised_total: int  # Total record count that the source reports for the whole inventory
    expected_record_count: int  # Exact record count that this page must carry
    empty_page_proven: bool  # Caller-supplied indication that the page is empty
    records: tuple[InventoryRecord, ...]  # Records that the source returned for this page

    def __post_init__(self) -> None:
        """Reject page metadata that is missing, malformed, or out of range."""
        FieldRules.require_token("resource_scope", self.resource_scope)  # Check the scope name
        FieldRules.require_int("page_number", self.page_number, minimum=1)  # Pages are one-based
        FieldRules.require_int("page_size", self.page_size, minimum=1, maximum=MAX_PAGE_SIZE)  # Keep page sizes bounded
        FieldRules.require_int("advertised_total", self.advertised_total, minimum=0)  # A total cannot be negative
        FieldRules.require_int("expected_record_count", self.expected_record_count, minimum=0)
        self._require_proof_and_records()  # Check the empty-page proof and the record types

    def _require_proof_and_records(self) -> None:
        """Require a real records tuple and an empty-page proof that matches the expected count."""
        if not isinstance(self.empty_page_proven, bool):  # The proof must be an explicit boolean
            raise InventoryEvidenceError("empty_page_proven must be a boolean")
        if self.empty_page_proven != (self.expected_record_count == 0):  # Proof needed only for empty pages
            raise InventoryEvidenceError("empty_page_proven must be True only when expected_record_count is zero")
        if not isinstance(self.records, tuple):  # Reject lists and other containers that can change after validation
            raise InventoryEvidenceError("records must be a tuple of InventoryRecord objects")
        for record in self.records:  # Check each record type before the collection is used
            if not isinstance(record, InventoryRecord):
                raise InventoryEvidenceError("records must contain only InventoryRecord objects")


@dataclass(frozen=True)
class InventoryResult:
    """Inventory identifiers from validated pages, not an authorization or source snapshot."""

    resource_scope: str  # Scope that every page shares
    advertised_total: int  # Total record count that the supplied pages advertise
    page_count: int  # Number of supplied pages that passed validation
    record_ids: tuple[str, ...]  # Every record identifier in page order


class InventoryPageValidator:
    """Validate page counts and identifiers without claiming source snapshot consistency."""

    def validate(self, pages: object) -> InventoryResult:
        """Return checked identifiers. Reject missing or inconsistent page metadata."""
        LOGGER.info("Validating inventory page evidence")  # Log before the checks run
        page_tuple = self._require_page_tuple(pages)  # Reject missing and malformed page lists
        self._require_same_metadata(page_tuple)  # Reject pages that disagree on scope, size, or total
        ordered = self._order_consecutive_pages(page_tuple)  # Reject gaps and duplicate page numbers
        self._require_page_count(ordered)  # Reject a missing or extra page
        self._require_record_counts(ordered)  # Reject a page with a wrong or truncated record count
        record_ids = self._require_unique_ids(ordered)  # Reject duplicate identifiers across pages
        result = InventoryResult(
            resource_scope=ordered[0].resource_scope,  # Every page shares this scope
            advertised_total=ordered[0].advertised_total,  # Every page shares this total
            page_count=len(ordered),  # Count the pages that passed every check
            record_ids=record_ids,  # Keep the identifiers in page order
        )
        LOGGER.debug("Validated %d pages and %d records", result.page_count, len(result.record_ids))
        return result

    @staticmethod
    def _require_page_tuple(pages: object) -> tuple[InventoryPage, ...]:
        """Return the pages as a tuple. Reject missing, empty, text, and mistyped collections."""
        if pages is None:  # None means that the evidence was never collected
            raise InventoryEvidenceError("Inventory evidence is missing. No pages were supplied.")
        if isinstance(pages, (str, bytes)) or not isinstance(pages, Sequence):  # Text is not a page list
            raise InventoryEvidenceError("Inventory pages must be a sequence of InventoryPage objects")
        page_tuple = tuple(pages)  # Freeze the sequence so the checks see one stable view
        if not page_tuple:  # An empty list is missing evidence, not an empty inventory
            raise InventoryEvidenceError("Inventory evidence is missing. An empty page list is not an empty inventory.")
        for index, page in enumerate(page_tuple):  # Check the type of each supplied item
            if not isinstance(page, InventoryPage):
                raise InventoryEvidenceError(f"Item {index} is not an InventoryPage object")
        return page_tuple

    @staticmethod
    def _require_same_metadata(page_tuple: tuple[InventoryPage, ...]) -> None:
        """Require every page to share one scope, one page size, and one advertised total."""
        first_page = page_tuple[0]  # Use the first page as the reference for the shared metadata
        for page in page_tuple:  # Compare each page with the reference
            if page.resource_scope != first_page.resource_scope:
                raise InventoryEvidenceError("Inconsistent evidence: pages name different resource scopes")
            if page.page_size != first_page.page_size:
                raise InventoryEvidenceError("Inconsistent evidence: pages declare different page sizes")
            if page.advertised_total != first_page.advertised_total:
                raise InventoryEvidenceError("Inconsistent evidence: pages advertise different totals")

    @staticmethod
    def _order_consecutive_pages(page_tuple: tuple[InventoryPage, ...]) -> tuple[InventoryPage, ...]:
        """Return the pages in order. Require page numbers to be exactly 1 through N with no repeats."""
        page_numbers = [page.page_number for page in page_tuple]  # Collect the declared page numbers
        if len(set(page_numbers)) != len(page_numbers):  # A repeated number means two pages claim one slot
            raise InventoryEvidenceError("Inconsistent evidence: two pages declare the same page number")
        ordered = tuple(sorted(page_tuple, key=lambda page: page.page_number))  # Sort by declared position
        if [page.page_number for page in ordered] != list(range(1, len(ordered) + 1)):  # Each page needs a slot from 1
            raise InventoryEvidenceError("Incomplete evidence: page numbers must be consecutive and start at 1")
        return ordered

    @staticmethod
    def _require_page_count(ordered: tuple[InventoryPage, ...]) -> None:
        """Require the exact page count that the advertised total needs."""
        total = ordered[0].advertised_total  # Total that the source advertises for the whole inventory
        page_size = ordered[0].page_size  # Page size that every page declares
        needed_pages = 1 if total == 0 else (total + page_size - 1) // page_size  # Ceiling division for the page count
        if len(ordered) < needed_pages:  # Fewer pages than the total needs means that data is missing
            raise InventoryEvidenceError(
                f"Incomplete evidence: expected {needed_pages} pages but received {len(ordered)}"
            )
        if len(ordered) > needed_pages:  # Extra pages contradict the advertised total
            raise InventoryEvidenceError(
                f"Inconsistent evidence: expected {needed_pages} pages but received {len(ordered)}"
            )

    @classmethod
    def _require_record_counts(cls, ordered: tuple[InventoryPage, ...]) -> None:
        """Require each page to carry exactly the count that its position and the total imply."""
        total = ordered[0].advertised_total  # Total that the source advertises
        page_size = ordered[0].page_size  # Page size that every page declares
        for page in ordered:  # Check each page against its own position
            expected = cls._expected_for_position(page.page_number, total, page_size)  # Count implied by the metadata
            if page.expected_record_count != expected:  # The declared count must match the metadata
                raise InventoryEvidenceError(
                    f"Inconsistent evidence: page {page.page_number} declares {page.expected_record_count} records "
                    f"but the metadata implies {expected}"
                )
            if len(page.records) != page.expected_record_count:  # A short or long page is incomplete or inconsistent
                raise InventoryEvidenceError(
                    f"Incomplete evidence: page {page.page_number} holds {len(page.records)} records "
                    f"but expects {page.expected_record_count}"
                )

    @staticmethod
    def _expected_for_position(page_number: int, total: int, page_size: int) -> int:
        """Return the record count that one page position must hold."""
        if total == 0:  # An empty inventory has exactly one page, and that page holds no records
            return 0
        first_index = (page_number - 1) * page_size  # Zero-based index of the first record on this page
        return min(page_size, total - first_index)  # The last page holds the remainder, not a full page

    @staticmethod
    def _require_unique_ids(ordered: tuple[InventoryPage, ...]) -> tuple[str, ...]:
        """Return every record identifier in page order. Reject an identifier that appears twice."""
        seen_ids: set[str] = set()  # Track identifiers that already appeared on an earlier record
        record_ids: list[str] = []  # Collect identifiers in page order for the result
        for page in ordered:  # Walk the pages in their proven order
            for record in page.records:  # Walk the records of each page
                if record.record_id in seen_ids:  # A repeated identifier means the inventory is inconsistent
                    raise InventoryEvidenceError(f"Duplicate record identifier on page {page.page_number}")
                seen_ids.add(record.record_id)  # Remember this identifier for later pages
                record_ids.append(record.record_id)  # Keep the identifier in page order
        if len(record_ids) != ordered[0].advertised_total:  # The final count must equal the advertised total
            raise InventoryEvidenceError("Inconsistent evidence: record count does not match the advertised total")
        return tuple(record_ids)
