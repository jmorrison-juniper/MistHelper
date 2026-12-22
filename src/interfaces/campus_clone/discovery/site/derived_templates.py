"""Validate derived template identifiers without claiming complete site configuration.

The caller must supply lookups that protect response content at the logging boundary.
Do not bind these lookups to an SDK session before that protection is established.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from uuid import UUID

from requests import RequestException

from src.interfaces.campus_clone.discovery.site.site_list.rules.paging.headers import HeaderRules
from src.interfaces.campus_clone.discovery.site.site_list.schema.errors import SiteDiscoveryError


class DerivedTemplateError(ValueError):
    """Report a derived template read failure without exposing response content."""


@dataclass(frozen=True)
class DerivedTemplateInventory:
    """Keep each template family separate without assuming inheritance order."""

    site_id: str = field(repr=False)
    org_id: str = field(repr=False)
    gateway_template_ids: tuple[str, ...] = field(repr=False)
    network_template_ids: tuple[str, ...] = field(repr=False)
    site_template_ids: tuple[str, ...] = field(repr=False)
    complete: bool = field(init=False, default=False)

    @property
    def write_authorized(self) -> bool:
        """Deny writes because the lists do not establish complete evidence."""
        return False


class DerivedTemplatePage:
    """Check optional paging evidence even when the SDK cannot construct a next link."""

    @staticmethod
    def has_metadata(headers: object) -> bool:
        """Reject ambiguous header sets before deciding whether paging applies."""
        if not isinstance(headers, Mapping) or not all(isinstance(key, str) for key in headers):
            raise DerivedTemplateError("Invalid derived template headers")
        names = {key.lower() for key in headers}
        if "link" in names or len(names) != len(headers):
            raise DerivedTemplateError("Ambiguous derived template headers")
        return any(name.startswith("x-page-") for name in names)

    @classmethod
    def require_single(cls, response: object, count: int) -> None:
        """Allow absent paging headers, but never an incomplete or inconsistent page."""
        if not cls.has_metadata(getattr(response, "headers", None)):
            return  # The derived GET methods do not require paging headers.
        try:
            page = HeaderRules.read_metadata(response)
        except SiteDiscoveryError as error:
            raise DerivedTemplateError("Invalid derived template paging headers") from error
        if page.page != 1 or page.total != count or page.limit < max(1, count):
            raise DerivedTemplateError("Expected one derived template page")


class DerivedTemplateDiscovery:
    """Validate identifiers from injected site-scoped read-only template lookups."""

    LOGGER = logging.getLogger(__name__)

    def __init__(
        self, gateway: Callable[[str], object], network: Callable[[str], object], site: Callable[[str], object]
    ) -> None:
        """Store independent lookups without retaining a Mist session."""
        self._gateway = gateway
        self._network = network
        self._site = site

    def read(self, site_id: str, org_id: str) -> DerivedTemplateInventory:
        """Return validated identifiers without proving site ownership or completeness."""
        site_id = TemplateIdentifiers.require(site_id)
        org_id = TemplateIdentifiers.require(org_id)
        return DerivedTemplateInventory(
            site_id,
            org_id,
            self._read_one("gateway", self._gateway, site_id, org_id),
            self._read_one("network", self._network, site_id, org_id),
            self._read_one("site", self._site, site_id, org_id),
        )

    def _read_one(self, kind: str, lookup: Callable[[str], object], site_id: str, org_id: str) -> tuple[str, ...]:
        """Reject failed, partial, malformed, or foreign-organization responses."""
        self.LOGGER.info("Reading derived %s template identifiers", kind)
        read_failed = False
        response: object = None
        try:
            response = lookup(site_id)
        except (OSError, RequestException):
            read_failed = True
        if read_failed:
            self.LOGGER.error("The derived %s template read failed", kind)
            raise DerivedTemplateError("Derived template read failed")
        identifiers = self.validate_response(response, site_id, org_id)
        self.LOGGER.debug("Read %d derived %s template identifiers", len(identifiers), kind)
        return identifiers

    @staticmethod
    def validate_response(response: object, site_id: str, org_id: str) -> tuple[str, ...]:
        """Validate one SDK response without making another request or returning configuration."""
        status = getattr(response, "status_code", None)
        if isinstance(status, bool) or not isinstance(status, int) or status != 200:
            raise DerivedTemplateError("Derived template read did not return HTTP 200")
        if getattr(response, "proxy_error", None) is not False:
            raise DerivedTemplateError("The proxy could not verify the derived template response")
        if getattr(response, "next", None) not in (None, ""):
            raise DerivedTemplateError("Derived template response has an unsupported next page")
        identifiers = TemplateIdentifiers.records(getattr(response, "data", None), org_id, site_id)
        DerivedTemplatePage.require_single(response, len(identifiers))
        return identifiers


class TemplateIdentifiers:
    """Check the scope and unique identifiers without retaining template settings."""

    @classmethod
    def records(cls, data: object, org_id: str, site_id: str) -> tuple[str, ...]:
        """Check each bounded record and discard all configuration fields."""
        org_id, site_id = cls.require(org_id), cls.require(site_id)
        if not isinstance(data, list) or len(data) > 2000:
            raise DerivedTemplateError("Derived template response must be a bounded list")
        identifiers: list[str] = []
        seen: set[str] = set()
        for item in data:
            if not isinstance(item, dict) or "error" in item or cls.require(item.get("org_id")) != org_id:
                raise DerivedTemplateError("Derived template organization does not match")
            if "site_id" in item and cls.require(item["site_id"]) != site_id:
                raise DerivedTemplateError("Derived template site does not match")
            identifier = cls.require(item.get("id"))
            if identifier in seen:
                raise DerivedTemplateError("Derived template response contains a duplicate ID")
            identifiers.append(identifier)
            seen.add(identifier)
        return tuple(identifiers)

    @staticmethod
    def require(value: object) -> str:
        """Require a canonical UUID before use in a path or comparison."""
        if not isinstance(value, str):
            raise DerivedTemplateError("A template scope or identifier is not a canonical UUID")
        parsed: UUID | None
        try:
            parsed = UUID(value)
        except ValueError:
            parsed = None
        if parsed is None or str(parsed) != value.lower():
            raise DerivedTemplateError("A template scope or identifier is not a canonical UUID")
        return str(parsed)
