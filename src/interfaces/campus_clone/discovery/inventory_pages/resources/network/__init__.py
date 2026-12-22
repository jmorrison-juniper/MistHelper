"""Read bounded organization network pages without authorizing changes."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from uuid import UUID

import requests

from .schema import NetworkInventoryResult, PagingMetadata, ProjectedNetwork

LOGGER = logging.getLogger(__name__)


class NetworkInventoryError(ValueError):
    """Report invalid network inventory without exposing response content."""


class NetworkInventory:
    """Read and validate network pages through caller-supplied read and projection functions."""

    def __init__(
        self,
        read_page: Callable[[str, int, int], object],
        project: Callable[[object, str], ProjectedNetwork],
        read_headers: Callable[[object], PagingMetadata],
    ) -> None:
        """Store the independent read, projection, and header validation functions."""
        self._pages = NetworkPages(read_page, read_headers)
        self._project = project

    def discover(
        self, org_id: str, page_size: int = 100, max_pages: int = 20, max_networks: int = 2000
    ) -> NetworkInventoryResult:
        """Return all checked pages and identify records that cannot enter a preview."""
        org_id = NetworkRecords.identifier(org_id)
        self.validate_bounds(page_size, max_pages, max_networks)
        LOGGER.info("Reading network inventory for one organization")
        records = NetworkRecords(org_id, self._project)
        total: int | None = None
        for number in range(1, max_pages + 1):
            entries, advertised, has_next = self._pages.read(org_id, page_size, number)
            if total is not None and total != advertised:
                raise NetworkInventoryError("Network page totals changed")
            total = advertised
            if total > max_networks or (total + page_size - 1) // page_size > max_pages:
                raise NetworkInventoryError("The network inventory exceeds its bounds")
            records.collect(entries)
            if not has_next:
                LOGGER.debug("Read %d network records across %d pages", len(records.seen), number)
                return NetworkInventoryResult(org_id, tuple(records.supported), tuple(records.blocked), number)
        raise NetworkInventoryError("The network inventory exceeds its page bound")

    @staticmethod
    def validate_bounds(size: int, pages: int, networks: int) -> None:
        """Reject invalid or excessive request limits before the first read."""
        for value, maximum in ((size, 1000), (pages, 100), (networks, 10000)):
            if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= maximum:
                raise NetworkInventoryError("A network inventory bound is invalid")


@dataclass(frozen=True, slots=True, repr=False)
class NetworkPages:
    """Validate one requested page before the inventory uses its rows."""

    _read_page: Callable[[str, int, int], object]
    _read_headers: Callable[[object], PagingMetadata]

    def read(self, org_id: str, size: int, number: int) -> tuple[list[object], int, bool]:
        """Read one page and reject inconsistent pagination before using its records."""
        response = self._request(org_id, size, number)
        status = getattr(response, "status_code", None)
        if not isinstance(status, int) or isinstance(status, bool):
            raise NetworkInventoryError("The network page has no valid HTTP status")
        if status != 200:
            raise NetworkInventoryError(f"The network page request failed with HTTP {status}")
        metadata = self._metadata(response)
        if metadata.page != number or metadata.limit != size:
            raise NetworkInventoryError("The network page metadata does not match the request")
        entries = self._entries(response, metadata)
        return entries, metadata.total, self._continuation(response, metadata)

    @staticmethod
    def _entries(response: object, metadata: PagingMetadata) -> list[object]:
        """Require the array and record count implied by the page headers."""
        entries = getattr(response, "data", None)
        if not isinstance(entries, list):
            raise NetworkInventoryError("The network page body must be an array")
        expected = max(0, min(metadata.limit, metadata.total - (metadata.page - 1) * metadata.limit))
        if len(entries) != expected:
            raise NetworkInventoryError("The network page count does not match its metadata")
        return entries

    @staticmethod
    def _continuation(response: object, metadata: PagingMetadata) -> bool:
        """Check the SDK continuation marker without following its URL."""
        has_next = metadata.page * metadata.limit < metadata.total
        if not hasattr(response, "next"):
            raise NetworkInventoryError("The network page continuation is missing")
        marker = getattr(response, "next", None)
        if (has_next and (not isinstance(marker, str) or not marker)) or (not has_next and marker is not None):
            raise NetworkInventoryError("The network page continuation is inconsistent")
        return has_next

    def _request(self, org_id: str, size: int, number: int) -> object:
        """Drop transport error details before reporting a failed read."""
        LOGGER.info("Reading network page %d", number)
        try:
            response = self._read_page(org_id, size, number)
        except (requests.RequestException, OSError) as error:
            LOGGER.error("Network page %d failed with error type %s", number, type(error).__name__)
        else:
            LOGGER.debug("Received network page %d", number)
            return response
        raise NetworkInventoryError("The network page request failed")

    def _metadata(self, response: object) -> PagingMetadata:
        """Reject missing or invalid paging metadata without exposing header contents."""
        metadata = None
        try:
            metadata = self._read_headers(response)
        except ValueError:
            LOGGER.error("Network page metadata failed validation")
        if metadata is None:
            raise NetworkInventoryError("The network page metadata is invalid")
        values = (metadata.total, metadata.limit, metadata.page)
        if any(not isinstance(value, int) or isinstance(value, bool) for value in values):
            raise NetworkInventoryError("The network page metadata is invalid")
        if metadata.total < 0:
            raise NetworkInventoryError("The network page total is invalid")
        return metadata


@dataclass(slots=True, repr=False)
class NetworkRecords:
    """Keep accepted and rejected records local to one inventory read."""

    org_id: str
    _project: Callable[[object, str], ProjectedNetwork]
    seen: set[str] = field(default_factory=set, init=False)
    supported: list[ProjectedNetwork] = field(default_factory=list, init=False)
    blocked: list[str] = field(default_factory=list, init=False)

    def collect(self, entries: list[object]) -> None:
        """Check each source identity and report records the projector cannot support."""
        LOGGER.info("Checking network record identities and settings.")
        for entry in entries:
            if not isinstance(entry, dict):
                raise NetworkInventoryError("A network record must be an object")
            identifier = self.identifier(entry.get("id"))
            if self.identifier(entry.get("org_id")) != self.org_id or identifier in self.seen:
                raise NetworkInventoryError("A network record has a foreign or repeated identity")
            self.seen.add(identifier)
            projected = self._projection(entry)
            if projected is None:
                self.blocked.append(identifier)
            elif (self.identifier(projected.resource_id), self.identifier(projected.org_id)) != (
                identifier,
                self.org_id,
            ):
                raise NetworkInventoryError("The network projection changed its identity")
            else:
                self.supported.append(projected)
        LOGGER.debug("Checked %d network records. Blocked %d.", len(self.seen), len(self.blocked))

    def _projection(self, entry: object) -> ProjectedNetwork | None:
        """Return a projection or mark a rejected record without exposing its contents."""
        try:
            return self._project(entry, self.org_id)
        except ValueError:
            LOGGER.error("A network record cannot enter the preview")
        return None

    @staticmethod
    def identifier(value: object) -> str:
        """Require a canonical UUID before a request or record is accepted."""
        if not isinstance(value, str):
            raise NetworkInventoryError("A network identifier is invalid")
        try:
            canonical = str(UUID(value))
        except ValueError:
            LOGGER.error("A network identifier failed validation.")
        else:
            if canonical == value.lower():
                return canonical
        raise NetworkInventoryError("A network identifier is invalid")
