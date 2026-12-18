"""Read bounded organization network pages without authorizing changes."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal, Protocol
from uuid import UUID

import requests

LOGGER = logging.getLogger(__name__)


class NetworkInventoryError(ValueError):
    """Report invalid network inventory without exposing response content."""


class PagingMetadata(Protocol):
    """Describe the validated paging headers supplied by the caller."""

    @property
    def total(self) -> int:
        """Return the advertised record count."""

    @property
    def limit(self) -> int:
        """Return the applied page size."""

    @property
    def page(self) -> int:
        """Return the page number."""


class ProjectedNetwork(Protocol):
    """Describe the source identity supplied by the projection."""

    @property
    def org_id(self) -> str:
        """Return the source organization identifier."""

    @property
    def resource_id(self) -> str:
        """Return the source network identifier."""

    def configuration(self) -> dict[str, object]:
        """Return the supported configuration for a read-only preview."""


@dataclass(frozen=True)
class NetworkInventoryResult:
    """Hold supported and blocked records without claiming a complete snapshot."""

    org_id: str = field(repr=False)
    networks: tuple[ProjectedNetwork, ...] = field(repr=False)
    blocked_network_ids: tuple[str, ...] = field(repr=False)
    page_count: int
    complete: Literal[False] = field(default=False, init=False)
    write_authorized: Literal[False] = field(default=False, init=False)


class NetworkInventory:
    """Read and validate network pages through caller-supplied read and projection functions."""

    def __init__(
        self,
        read_page: Callable[[str, int, int], object],
        project: Callable[[object, str], ProjectedNetwork],
        read_headers: Callable[[object], PagingMetadata],
    ) -> None:
        """Store the independent read, projection, and header validation functions."""
        self._read_page = read_page
        self._project = project
        self._read_headers = read_headers

    def discover(
        self, org_id: str, page_size: int = 100, max_pages: int = 20, max_networks: int = 2000
    ) -> NetworkInventoryResult:
        """Return all checked pages and identify records that cannot enter a preview."""
        org_id = self._uuid(org_id)
        self._bounds(page_size, max_pages, max_networks)
        LOGGER.info("Reading network inventory for one organization")
        supported: list[ProjectedNetwork] = []
        blocked: list[str] = []
        seen: set[str] = set()
        total: int | None = None
        for number in range(1, max_pages + 1):
            entries, advertised, has_next = self._page(org_id, page_size, number)
            if total is not None and total != advertised:
                raise NetworkInventoryError("Network page totals changed")
            total = advertised
            if total > max_networks or (total + page_size - 1) // page_size > max_pages:
                raise NetworkInventoryError("The network inventory exceeds its bounds")
            self._collect(entries, org_id, seen, supported, blocked)
            if not has_next:
                LOGGER.debug("Read %d network records across %d pages", len(seen), number)
                return NetworkInventoryResult(org_id, tuple(supported), tuple(blocked), number)
        raise NetworkInventoryError("The network inventory exceeds its page bound")

    def _page(self, org_id: str, size: int, number: int) -> tuple[list[object], int, bool]:
        """Read one page and reject inconsistent pagination before using its records."""
        response = self._request(org_id, size, number)
        status = getattr(response, "status_code", None)
        if type(status) is not int:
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
        if metadata is None or any(type(value) is not int for value in (metadata.total, metadata.limit, metadata.page)):
            raise NetworkInventoryError("The network page metadata is invalid")
        if metadata.total < 0:
            raise NetworkInventoryError("The network page total is invalid")
        return metadata

    def _collect(
        self,
        entries: list[object],
        org_id: str,
        seen: set[str],
        supported: list[ProjectedNetwork],
        blocked: list[str],
    ) -> None:
        """Check each source identity and report records the projector cannot support."""
        for entry in entries:
            if not isinstance(entry, dict):
                raise NetworkInventoryError("A network record must be an object")
            identifier = self._uuid(entry.get("id"))
            if self._uuid(entry.get("org_id")) != org_id or identifier in seen:
                raise NetworkInventoryError("A network record has a foreign or repeated identity")
            seen.add(identifier)
            projected = self._projection(entry, org_id)
            if projected is None:
                blocked.append(identifier)
            elif self._uuid(projected.resource_id) != identifier or self._uuid(projected.org_id) != org_id:
                raise NetworkInventoryError("The network projection changed its identity")
            else:
                supported.append(projected)

    def _projection(self, entry: object, org_id: str) -> ProjectedNetwork | None:
        """Return a projection or mark a rejected record without exposing its contents."""
        try:
            return self._project(entry, org_id)
        except ValueError:
            LOGGER.error("A network record cannot enter the preview")
        return None

    @staticmethod
    def _uuid(value: object) -> str:
        """Require a canonical UUID before a request or record is accepted."""
        if not isinstance(value, str):
            raise NetworkInventoryError("A network identifier is invalid")
        parsed = None
        try:
            parsed = UUID(value)
        except ValueError:
            parsed = None
        if parsed is None or str(parsed) != value.lower():
            raise NetworkInventoryError("A network identifier is invalid")
        return str(parsed)

    @staticmethod
    def _bounds(size: int, pages: int, networks: int) -> None:
        """Reject invalid or excessive request limits before the first read."""
        for value, maximum in ((size, 1000), (pages, 100), (networks, 10000)):
            if type(value) is not int or not 1 <= value <= maximum:
                raise NetworkInventoryError("A network inventory bound is invalid")
