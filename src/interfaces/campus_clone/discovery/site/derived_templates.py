"""Validate derived template identifiers without claiming complete site configuration.

The caller must supply lookups that protect response content at the logging boundary.
Do not bind these lookups to an SDK session before that protection is established.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from uuid import UUID

from requests import RequestException


class DerivedTemplateError(ValueError):
    """Report a derived template read failure without exposing response content."""


@dataclass(frozen=True)
class DerivedTemplateInventory:
    """Record identifiers from two unproven derived template lists."""

    site_id: str = field(repr=False)
    org_id: str = field(repr=False)
    gateway_template_ids: tuple[str, ...] = field(repr=False)
    network_template_ids: tuple[str, ...] = field(repr=False)
    complete: bool = field(init=False, default=False)

    @property
    def write_authorized(self) -> bool:
        """Deny writes because the lists do not establish complete evidence."""
        return False


class DerivedTemplateDiscovery:
    """Validate identifiers from injected site-scoped read-only template lookups."""

    LOGGER = logging.getLogger(__name__)

    def __init__(self, gateway: Callable[[str], object], network: Callable[[str], object]) -> None:
        """Store independent lookups without retaining a Mist session."""
        self._gateway = gateway
        self._network = network

    def read(self, site_id: str, org_id: str) -> DerivedTemplateInventory:
        """Return validated identifiers without proving site ownership or completeness."""
        site_id = self._uuid(site_id)
        org_id = self._uuid(org_id)
        gateways = self._read_one("gateway", self._gateway, site_id, org_id)
        networks = self._read_one("network", self._network, site_id, org_id)
        return DerivedTemplateInventory(site_id, org_id, gateways, networks)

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
        status = getattr(response, "status_code", None)
        if isinstance(status, bool) or not isinstance(status, int) or status != 200:
            raise DerivedTemplateError("Derived template read did not return HTTP 200")
        if getattr(response, "next", None) not in (None, ""):
            raise DerivedTemplateError("Derived template response has an unsupported next page")
        identifiers = self._records(getattr(response, "data", None), org_id)
        self.LOGGER.debug("Read %d derived %s template identifiers", len(identifiers), kind)
        return identifiers

    @classmethod
    def _records(cls, data: object, org_id: str) -> tuple[str, ...]:
        """Check each bounded record and discard all configuration fields."""
        if not isinstance(data, list) or len(data) > 2000:
            raise DerivedTemplateError("Derived template response must be a bounded list")
        identifiers: list[str] = []
        seen: set[str] = set()
        for item in data:
            if not isinstance(item, dict) or cls._uuid(item.get("org_id")) != org_id:
                raise DerivedTemplateError("Derived template organization does not match")
            identifier = cls._uuid(item.get("id"))
            if identifier in seen:
                raise DerivedTemplateError("Derived template response contains a duplicate ID")
            identifiers.append(identifier)
            seen.add(identifier)
        return tuple(identifiers)

    @staticmethod
    def _uuid(value: object) -> str:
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
