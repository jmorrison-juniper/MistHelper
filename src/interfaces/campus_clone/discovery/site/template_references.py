"""Project site template references without claiming complete configuration."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

LOGGER = logging.getLogger(__name__)


class SiteTemplateReferenceError(ValueError):
    """Report an invalid site template reference without exposing its value."""


@dataclass(frozen=True)
class SiteTemplateReference:
    """Record whether one site template field is missing, null, or set."""

    field_name: str
    state: Literal["missing", "null", "present"]
    template_id: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class SiteTemplateReferences:
    """Hold site references without asserting inherited settings or write safety."""

    site_id: str = field(repr=False)
    org_id: str = field(repr=False)
    references: tuple[SiteTemplateReference, ...] = field(repr=False)
    complete: Literal[False] = field(default=False, init=False)
    write_authorized: Literal[False] = field(default=False, init=False)


class SiteTemplateReferenceProjector:
    """Validate site identity and project the campus template references."""

    FIELDS = ("gatewaytemplate_id", "networktemplate_id", "routertemplate_id", "sitetemplate_id")

    def project(self, record: object, site_id: str, org_id: str) -> SiteTemplateReferences:
        """Return explicit references from a site record without reading Mist."""
        LOGGER.info("Projecting site template references")
        try:
            result = self._project(record, site_id, org_id)
        except SiteTemplateReferenceError:
            LOGGER.error("The site template reference projection failed")
            raise
        LOGGER.debug("Projected %d site template reference fields", len(result.references))
        return result

    def _project(self, record: object, site_id: str, org_id: str) -> SiteTemplateReferences:
        """Reject an invalid scope before reading template fields."""
        site_id = self._uuid(site_id)
        org_id = self._uuid(org_id)
        if not isinstance(record, dict) or "error" in record:
            raise SiteTemplateReferenceError("The site record is invalid")
        if self._uuid(record.get("id")) != site_id or self._uuid(record.get("org_id")) != org_id:
            raise SiteTemplateReferenceError("The site record does not match the requested scope")
        references = tuple(self._reference(record, name) for name in self.FIELDS)
        return SiteTemplateReferences(site_id, org_id, references)

    def _reference(self, record: dict[str, object], name: str) -> SiteTemplateReference:
        """Preserve the distinction between absent, null, and explicit references."""
        if name not in record:
            return SiteTemplateReference(name, "missing")
        if record[name] is None:
            return SiteTemplateReference(name, "null")
        return SiteTemplateReference(name, "present", self._uuid(record[name]))

    @staticmethod
    def _uuid(value: object) -> str:
        """Reject malformed identifiers without including their contents in an error."""
        if not isinstance(value, str):
            raise SiteTemplateReferenceError("A site template identifier is invalid")
        parsed = None
        try:
            parsed = UUID(value)
        except ValueError:
            parsed = None
        if parsed is None or str(parsed) != value.lower():
            raise SiteTemplateReferenceError("A site template identifier is invalid")
        return str(parsed)
