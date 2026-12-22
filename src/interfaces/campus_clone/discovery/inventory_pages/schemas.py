"""Define inventory evidence records and their field validation."""

from dataclasses import dataclass

from src.interfaces.campus_clone.discovery.inventory_pages.limits import MAX_PAGE_SIZE


class InventoryEvidenceError(ValueError):
    """Report missing, malformed, or inconsistent inventory evidence."""


class FieldRules:
    """Check individual fields before they enter immutable evidence."""

    @staticmethod
    def require_token(field_name: str, value: object) -> str:
        """Return printable, nonblank text without outer whitespace."""
        if not isinstance(value, str):
            raise InventoryEvidenceError(f"{field_name} must be a string")
        if not value.strip() or value != value.strip():
            raise InventoryEvidenceError(f"{field_name} must be nonblank with no leading or trailing spaces")
        if not value.isprintable():
            raise InventoryEvidenceError(f"{field_name} must contain printable text")
        return value

    @staticmethod
    def require_int(field_name: str, value: object, minimum: int, maximum: int | None = None) -> int:
        """Return an integer in the requested range, excluding booleans."""
        if not isinstance(value, int) or isinstance(value, bool):
            raise InventoryEvidenceError(f"{field_name} must be an integer")
        if value < minimum or (maximum is not None and value > maximum):
            raise InventoryEvidenceError(f"{field_name} is out of range: {value}")
        return value


@dataclass(frozen=True)
class InventoryRecord:
    """Hold one identifier assigned by the inventory source."""

    record_id: str

    def __post_init__(self) -> None:
        """Reject an invalid source identifier."""
        FieldRules.require_token("record_id", self.record_id)


@dataclass(frozen=True)
class InventoryPage:
    """Hold one read-only inventory page and its declared metadata."""

    resource_scope: str
    page_number: int
    page_size: int
    advertised_total: int
    expected_record_count: int
    empty_page_proven: bool
    records: tuple[InventoryRecord, ...]

    def __post_init__(self) -> None:
        """Reject missing, malformed, and out-of-range metadata."""
        FieldRules.require_token("resource_scope", self.resource_scope)
        FieldRules.require_int("page_number", self.page_number, minimum=1)
        FieldRules.require_int("page_size", self.page_size, minimum=1, maximum=MAX_PAGE_SIZE)
        FieldRules.require_int("advertised_total", self.advertised_total, minimum=0)
        self._require_proof_and_records()

    def _require_proof_and_records(self) -> None:
        """Require immutable records and an empty-page proof that matches the count."""
        FieldRules.require_int("expected_record_count", self.expected_record_count, minimum=0)
        if not isinstance(self.empty_page_proven, bool):
            raise InventoryEvidenceError("empty_page_proven must be a boolean")
        if self.empty_page_proven != (self.expected_record_count == 0):
            raise InventoryEvidenceError("empty_page_proven must be True only when expected_record_count is zero")
        if not isinstance(self.records, tuple):
            raise InventoryEvidenceError("records must be a tuple of InventoryRecord objects")
        for record in self.records:
            if not isinstance(record, InventoryRecord):
                raise InventoryEvidenceError("records must contain only InventoryRecord objects")


@dataclass(frozen=True)
class InventoryResult:
    """Hold validated identifiers without claiming a consistent source snapshot."""

    resource_scope: str
    advertised_total: int
    page_count: int
    record_ids: tuple[str, ...]
