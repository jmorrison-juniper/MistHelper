"""Validate one SDK site page and convert each site entry into a record."""

import logging
from collections.abc import Mapping

from src.interfaces.campus_clone.discovery.site.site_list.schema.errors import SiteDiscoveryError
from src.interfaces.campus_clone.discovery.site.site_list.schema.page_protocols import (
    PageShapeCheck,
    PagingHeaderReader,
    ResponseStatusCheck,
)
from src.interfaces.campus_clone.discovery.site.site_list.schema.read_protocols import FieldCheck
from src.interfaces.campus_clone.discovery.site.site_list.schema.records import PageMetadata, PageResult, SiteRecord

LOGGER = logging.getLogger(__name__)


class SiteResponseValidator:
    """Validate one SDK page response and convert each site entry into a record."""

    def __init__(
        self,
        status: ResponseStatusCheck,
        headers: PagingHeaderReader,
        shape: PageShapeCheck,
        fields: FieldCheck,
    ) -> None:
        """Store the injected status, header, shape, and field checks."""
        self._status = status
        self._headers = headers
        self._shape = shape
        self._fields = fields

    def validate_page(self, response: object, org_id: str, page_number: int, page_size: int) -> PageResult:
        """Return the validated page. Raise SiteDiscoveryError for any missing or inconsistent evidence."""
        LOGGER.info("Validating site page %d.", page_number)
        metadata, entries = self._page(response, page_number, page_size)
        self._shape.require_entry_count(metadata, page_number, page_size, len(entries))
        return self._records(metadata, entries, org_id)

    def _records(self, metadata: PageMetadata, entries: list[object], org_id: str) -> PageResult:
        """Release site records only after the full page passes ownership checks."""
        records = tuple(
            self._parse_entry(entry, org_id, position) for position, entry in enumerate(entries, start=1)
        )  # Convert each entry in order, stopping at the first malformed one
        LOGGER.debug("Validated %d site entries on page %d", len(records), metadata.page)
        return PageResult(metadata=metadata, records=records)

    def _page(self, response: object, page_number: int, page_size: int) -> tuple[PageMetadata, list[object]]:
        """Verify status and page boundaries before parsing the site entries."""
        self._status.require_success(response)  # Reject every status other than HTTP 200
        metadata = self._headers.read_metadata(response)  # Read the paging headers, failing closed when missing
        self._shape.require_requested_paging(metadata, page_number, page_size)  # Reject a page or size that differs
        entries = self._shape.require_entry_list(getattr(response, "data", None))  # Reject a body that is not a list
        return metadata, entries

    def _parse_entry(self, entry: object, org_id: str, position: int) -> SiteRecord:
        """Validate one site object and return its record."""
        if not isinstance(entry, Mapping):  # Each entry must be one JSON object
            raise SiteDiscoveryError(f"site entry {position} must be an object")
        site_id = self._fields.require_uuid(f"site entry {position} id", entry.get("id"))  # Identify the site
        entry_org_id = self._fields.require_uuid(f"site entry {position} org_id", entry.get("org_id"))  # Require org
        if entry_org_id.lower() != org_id.lower():  # A different organization means the entry is not ours
            raise SiteDiscoveryError(f"site entry {position} names a different organization")
        name = self._fields.optional_text(f"site entry {position} name", entry.get("name"))  # Keep the name when given
        return SiteRecord(site_id=site_id, org_id=entry_org_id, name=name)
