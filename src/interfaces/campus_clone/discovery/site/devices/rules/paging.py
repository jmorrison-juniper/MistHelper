"""Paging math and paging header reading. Each header must be present and hold plain decimal digits."""

import re  # Check paging header text before any value is used
from collections.abc import Mapping  # Read headers without trusting their exact type

from src.interfaces.campus_clone.discovery.site.devices.schema.errors import SiteDeviceInventoryError
from src.interfaces.campus_clone.discovery.site.devices.schema.records import PageMetadata

DIGITS_PATTERN = re.compile(r"[0-9]{1,9}")  # Paging headers hold plain decimal digits and nothing else


def expected_records_on_page(total: int, page_size: int, page_number: int) -> int:
    """Return the entry count that one page must hold for the reported total."""
    first_index = (page_number - 1) * page_size  # Zero-based index of the first device on this page
    return max(0, min(page_size, total - first_index))  # Full pages hold page_size, the last page holds the rest


def page_count_for_total(total: int, page_size: int) -> int:
    """Return the number of pages that the total needs. An empty site still has one page."""
    needed_pages = (total + page_size - 1) // page_size  # Ceiling division for the page count
    return max(1, needed_pages)  # Page 1 always exists, so the first request always has a target


class HeaderRules:
    """Read the three paging headers from one SDK response."""

    PAGE_TOTAL = "X-Page-Total"  # Header that names the total number of devices
    PAGE_LIMIT = "X-Page-Limit"  # Header that names the page size that Mist applied
    PAGE_NUMBER = "X-Page-Page"  # Header that names the page that Mist returned

    @staticmethod
    def read_metadata(response: object) -> PageMetadata:
        """Return the paging values. Raise SiteDeviceInventoryError when a header is absent or malformed."""
        headers = getattr(response, "headers", None)  # Read the headers that the SDK recorded
        if not isinstance(headers, Mapping):  # Without headers, the paging evidence is missing
            raise SiteDeviceInventoryError("response has no paging headers")
        total = HeaderRules._read_number(headers, HeaderRules.PAGE_TOTAL)  # Read the total device count
        limit = HeaderRules._read_number(headers, HeaderRules.PAGE_LIMIT)  # Read the page size that Mist applied
        page = HeaderRules._read_number(headers, HeaderRules.PAGE_NUMBER)  # Read the page number that Mist returned
        return PageMetadata(total=total, limit=limit, page=page)  # Return the checked paging values

    @staticmethod
    def _read_number(headers: Mapping[str, str], header_name: str) -> int:
        """Return one header as an integer. Reject an absent header and any text that is not digits."""
        value = headers.get(header_name)  # Read the raw header text, or None when the header is absent
        if value is None:  # An absent header means that the paging evidence is incomplete
            raise SiteDeviceInventoryError(f"paging header {header_name} is absent")
        if not isinstance(value, str) or DIGITS_PATTERN.fullmatch(value) is None:  # Reject signs, spaces, and text
            raise SiteDeviceInventoryError(f"paging header {header_name} is malformed")
        return int(value)  # Convert the checked digits to an integer
