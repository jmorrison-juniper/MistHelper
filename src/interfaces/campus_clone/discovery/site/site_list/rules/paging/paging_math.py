"""Paging arithmetic for one reported total. Each method depends only on its arguments."""


class PagingMath:
    """Compute the expected entry count of a page and the page count of a total."""

    @staticmethod
    def expected_records_on_page(total: int, page_size: int, page_number: int) -> int:
        """Return the entry count that one page must hold for the reported total."""
        first_index = (page_number - 1) * page_size  # Zero-based index of the first site on this page
        return max(0, min(page_size, total - first_index))  # Full pages hold page_size, the last page holds the rest

    @staticmethod
    def page_count_for_total(total: int, page_size: int) -> int:
        """Return the number of pages that the total needs. An empty organization still has one page."""
        needed_pages = (total + page_size - 1) // page_size  # Ceiling division for the page count
        return max(1, needed_pages)  # Page 1 always exists, so the first request always has a target
