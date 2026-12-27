"""Behavior tests for read-only inventory page evidence validation."""

from dataclasses import replace
from typing import Any

import pytest

from src.interfaces.campus_clone.discovery.inventory_pages.schemas import (
    InventoryEvidenceError,
    InventoryPage,
    InventoryRecord,
)
from src.interfaces.campus_clone.discovery.inventory_pages.validator import InventoryPageValidator

SCOPE = "site:site-prod"  # Explicit resource scope that every test page shares
PAGE_SIZE = 5  # Small page size so multi-page cases stay short


def build_pages(total: int, page_size: int = PAGE_SIZE, scope: str = SCOPE) -> list[InventoryPage]:
    """Build complete, consistent pages that hold exactly the total number of records."""
    page_count = 1 if total == 0 else (total + page_size - 1) // page_size  # Ceiling division for the page count
    pages: list[InventoryPage] = []  # Collect the pages in order
    next_index = 1  # Sequential suffix that keeps every record identifier unique
    for page_number in range(1, page_count + 1):  # Build each page by position
        first_index = (page_number - 1) * page_size  # Zero-based index of this page's first record
        expected = 0 if total == 0 else min(page_size, total - first_index)  # Count implied by position
        records = tuple(InventoryRecord(f"rec-{index}") for index in range(next_index, next_index + expected))
        next_index += expected  # Advance the identifier counter past this page
        pages.append(
            InventoryPage(
                resource_scope=scope,
                page_number=page_number,
                page_size=page_size,
                advertised_total=total,
                expected_record_count=expected,
                empty_page_proven=expected == 0,  # Only a zero-count page carries the empty proof
                records=records,
            )
        )
    return pages


def replace_page(pages: list[InventoryPage], index: int, **overrides: Any) -> list[InventoryPage]:
    """Return a copy of the page list with one page replaced by a modified copy."""
    changed = list(pages)  # Copy the list so the caller's fixture stays unchanged
    changed[index] = replace(pages[index], **overrides)  # Rebuild one frozen page with new values
    return changed


def test_complete_multi_page_inventory_returns_ids_in_page_order() -> None:
    """A complete inventory returns every record identifier, in page order."""
    result = InventoryPageValidator().validate(build_pages(total=12))
    assert result.page_count == 3
    assert result.advertised_total == 12
    assert result.resource_scope == SCOPE
    assert result.record_ids == tuple(f"rec-{index}" for index in range(1, 13))


def test_pages_given_out_of_order_are_proven_in_page_order() -> None:
    """Pages supplied in any order still prove completeness and return page order."""
    pages = list(reversed(build_pages(total=7)))
    result = InventoryPageValidator().validate(pages)
    assert result.record_ids == tuple(f"rec-{index}" for index in range(1, 8))


def test_explicitly_proven_empty_inventory_returns_zero_records() -> None:
    """A single page with a proven zero count is a complete, empty inventory."""
    result = InventoryPageValidator().validate(build_pages(total=0))
    assert result.page_count == 1
    assert result.record_ids == ()


@pytest.mark.parametrize("pages", [None, [], ()])
def test_missing_evidence_is_rejected_and_never_read_as_empty(pages: object) -> None:
    """None and empty page lists are missing evidence, so validation fails."""
    with pytest.raises(InventoryEvidenceError, match="missing"):
        InventoryPageValidator().validate(pages)


@pytest.mark.parametrize("pages", ["page-1", b"page-1"])
def test_text_is_rejected_as_a_page_list(pages: object) -> None:
    """Text is not a sequence of pages, so it is malformed evidence."""
    with pytest.raises(InventoryEvidenceError, match="sequence of InventoryPage"):
        InventoryPageValidator().validate(pages)


def test_item_that_is_not_a_page_is_rejected() -> None:
    """A dictionary in place of a page is malformed evidence."""
    with pytest.raises(InventoryEvidenceError, match="Item 0 is not an InventoryPage"):
        InventoryPageValidator().validate([{"page_number": 1}])


def test_missing_middle_page_is_rejected_as_non_consecutive() -> None:
    """Pages 1 and 3 without page 2 leave a gap, so completeness is not proven."""
    pages = build_pages(total=15)
    with pytest.raises(InventoryEvidenceError, match="consecutive"):
        InventoryPageValidator().validate([pages[0], pages[2]])


def test_missing_last_page_is_rejected_as_incomplete() -> None:
    """A total that needs three pages with only two supplied is incomplete."""
    pages = build_pages(total=12)
    with pytest.raises(InventoryEvidenceError, match="Incomplete evidence: expected 3 pages"):
        InventoryPageValidator().validate(pages[:2])


def test_extra_page_is_rejected_as_inconsistent() -> None:
    """A page beyond the count that the total implies contradicts the advertised total."""
    pages = build_pages(total=5)
    extra = replace(pages[0], page_number=2, expected_record_count=0, empty_page_proven=True, records=())
    with pytest.raises(InventoryEvidenceError, match="Inconsistent evidence: expected 1 pages"):
        InventoryPageValidator().validate([pages[0], extra])


def test_truncated_page_is_rejected_as_incomplete() -> None:
    """A page that holds fewer records than its expected count is incomplete."""
    pages = build_pages(total=10)
    truncated = replace_page(pages, 0, records=pages[0].records[:3])
    with pytest.raises(InventoryEvidenceError, match="page 1 holds 3 records but expects 5"):
        InventoryPageValidator().validate(truncated)


def test_page_with_no_records_and_no_proof_cannot_be_built() -> None:
    """A page with no records must carry the empty proof, or construction fails."""
    with pytest.raises(InventoryEvidenceError, match="empty_page_proven must be True only"):
        InventoryPage(SCOPE, 1, PAGE_SIZE, 0, 0, False, ())


def test_empty_proof_on_a_page_that_expects_records_cannot_be_built() -> None:
    """An empty-page proof contradicts a nonzero expected count."""
    with pytest.raises(InventoryEvidenceError, match="empty_page_proven must be True only"):
        InventoryPage(SCOPE, 1, PAGE_SIZE, 5, 5, True, ())


def test_wrong_expected_count_for_position_is_rejected() -> None:
    """A page that declares a count the metadata does not imply is inconsistent."""
    pages = build_pages(total=10)
    wrong = replace_page(pages, 1, expected_record_count=4, records=pages[1].records[:4])
    with pytest.raises(InventoryEvidenceError, match="page 2 declares 4 records but the metadata implies 5"):
        InventoryPageValidator().validate(wrong)


def test_zero_total_with_two_pages_is_rejected() -> None:
    """An empty inventory needs exactly one proven page, so a second page is inconsistent."""
    pages = build_pages(total=0)
    second = replace(pages[0], page_number=2)
    with pytest.raises(InventoryEvidenceError, match="expected 1 pages but received 2"):
        InventoryPageValidator().validate([pages[0], second])


def test_duplicate_page_number_is_rejected() -> None:
    """Two pages that claim the same position are inconsistent."""
    pages = build_pages(total=10)
    with pytest.raises(InventoryEvidenceError, match="same page number"):
        InventoryPageValidator().validate([pages[0], replace(pages[1], page_number=1)])


def test_duplicate_record_id_across_pages_is_rejected() -> None:
    """A stable identifier that appears on two pages makes the inventory inconsistent."""
    pages = build_pages(total=10)
    duplicated = replace_page(pages, 1, records=(InventoryRecord("rec-1"),) + pages[1].records[1:])
    with pytest.raises(InventoryEvidenceError, match="Duplicate record identifier on page 2"):
        InventoryPageValidator().validate(duplicated)


@pytest.mark.parametrize(
    ("field_name", "value", "match"),
    [
        ("resource_scope", "other-scope", "different resource scopes"),
        ("page_size", 10, "different page sizes"),
        ("advertised_total", 11, "different totals"),
    ],
)
def test_pages_that_disagree_on_shared_metadata_are_rejected(field_name: str, value: Any, match: str) -> None:
    """Every page must share one scope, one page size, and one advertised total."""
    pages = build_pages(total=10)
    mixed = replace_page(pages, 1, **{field_name: value})
    with pytest.raises(InventoryEvidenceError, match=match):
        InventoryPageValidator().validate(mixed)


@pytest.mark.parametrize(
    ("overrides", "match"),
    [
        ({"resource_scope": "  "}, "resource_scope must be nonblank"),
        ({"page_number": 0}, "page_number is out of range"),
        ({"page_number": True}, "page_number must be an integer"),
        ({"page_size": 0}, "page_size is out of range"),
        ({"page_size": 1001}, "page_size is out of range"),
        ({"advertised_total": -1}, "advertised_total is out of range"),
        ({"expected_record_count": "5"}, "expected_record_count must be an integer"),
        ({"empty_page_proven": 1}, "empty_page_proven must be a boolean"),
        ({"records": [InventoryRecord("rec-1")]}, "records must be a tuple"),
        ({"records": ("rec-1",)}, "records must contain only InventoryRecord"),
    ],
)
def test_invalid_page_metadata_cannot_be_built(overrides: dict[str, Any], match: str) -> None:
    """Each malformed page field stops construction with a message that names the field."""
    base = build_pages(total=5)[0]
    with pytest.raises(InventoryEvidenceError, match=match):
        replace(base, **overrides)


@pytest.mark.parametrize("record_id", ["", "   ", " rec-1", "rec-1 ", "rec\n1", 7, None])
def test_blank_padded_or_non_text_record_ids_cannot_be_built(record_id: Any) -> None:
    """A record identifier must be a nonblank string with no outer spaces."""
    with pytest.raises(InventoryEvidenceError, match="record_id"):
        InventoryRecord(record_id)
