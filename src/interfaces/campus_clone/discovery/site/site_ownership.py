"""Verify a site belongs to an organization from a read-only Mist response.

The caller supplies the site lookup. A successful result does not authorize writes
or establish that the source and destination inventories are complete.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from requests import RequestException


class SiteOwnershipError(ValueError):
    """Report a site lookup or ownership validation failure."""


class SiteResponse(Protocol):
    """Describe the response fields required from a site lookup."""

    @property
    def status_code(self) -> int | None:
        """Return the HTTP status from the SDK."""
        ...

    @property
    def data(self) -> object:
        """Return the untrusted response body."""
        ...


@dataclass(frozen=True)
class VerifiedSite:
    """Identify a site and its organization at the time of a successful lookup."""

    site_id: str
    org_id: str


class SiteOwnershipVerifier:
    """Check one site lookup without changing the source or destination."""

    LOGGER = logging.getLogger(__name__)

    def __init__(self, lookup: Callable[[str], SiteResponse]) -> None:
        """Store the read-only lookup supplied by the caller."""
        self._lookup = lookup

    @staticmethod
    def _require_id(value: object, label: str) -> str:
        """Require a canonical UUID so an identifier cannot alter a request path."""
        if not isinstance(value, str):
            raise SiteOwnershipError(f"{label} must be a canonical UUID")
        try:
            parsed = UUID(value)
        except ValueError:
            parsed = None
        if parsed is None:
            raise SiteOwnershipError(f"{label} must be a canonical UUID")
        if str(parsed) != value.lower():
            raise SiteOwnershipError(f"{label} must be a canonical UUID")
        return str(parsed)

    def _read(self, site_id: str) -> dict[str, object]:
        """Keep transport failures separate from site ownership checks."""
        self.LOGGER.info("Reading the selected site to verify its organization")
        try:
            response = self._lookup(site_id)
        except (OSError, RequestException) as error:
            self.LOGGER.error("The selected site lookup failed: %s", type(error).__name__)
            response = None
        if response is None:
            raise SiteOwnershipError("The selected site lookup failed") from None
        status = getattr(response, "status_code", None)
        if not isinstance(status, int) or status != 200:
            self.LOGGER.error("The selected site lookup did not return HTTP 200")
            raise SiteOwnershipError("The selected site lookup did not succeed")
        data = getattr(response, "data", None)
        if not isinstance(data, dict):
            raise SiteOwnershipError("The selected site response must be an object")
        if data.get("error"):
            raise SiteOwnershipError("The selected site response reports an error")
        self.LOGGER.debug("Received a site record for the ownership check.")
        return data

    def verify(self, site_id: str, org_id: str) -> VerifiedSite:
        """Read a site and reject a missing or mismatched organization identifier."""
        site_id = self._require_id(site_id, "Site ID")
        org_id = self._require_id(org_id, "Organization ID")
        data = self._read(site_id)
        actual_site = self._require_id(data.get("id"), "Response site ID")
        actual_org = self._require_id(data.get("org_id"), "Response organization ID")
        if actual_site != site_id or actual_org != org_id:
            raise SiteOwnershipError("The selected site does not match the requested organization and site")
        self.LOGGER.debug("The selected site matches the requested organization")
        return VerifiedSite(site_id=site_id, org_id=org_id)

    def verify_pair(self, source: tuple[str, str], destination: tuple[str, str]) -> tuple[VerifiedSite, VerifiedSite]:
        """Verify both selected sites, stopping before the second read if the first fails."""
        first = self.verify(*source)
        second = self.verify(*destination)
        return first, second
