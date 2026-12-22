"""Project site template references without claiming complete configuration."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from src.interfaces.campus_clone.discovery.site.site_list.rules.page_shape import ResponseStatusRules
from src.interfaces.campus_clone.discovery.site.site_list.rules.paging.headers import HeaderRules
from src.interfaces.campus_clone.discovery.site.site_list.schema.inputs import DiscoveryBounds

LOGGER = logging.getLogger(__name__)


class SiteTemplateReferenceError(ValueError):
    """Report an invalid site template reference without exposing its value."""


@dataclass(frozen=True)
class SiteTemplateReference:
    """Record whether one site template field is missing, null, or set."""

    field_name: str
    state: Literal["missing", "null", "present"]
    template_id: str | None = field(default=None, repr=False)

    def resolve(self, identifiers: tuple[str, ...]) -> str:
        """Never select a record by precedence or treat an omitted field as explicit null."""
        if self.state == "missing" or len(identifiers) != 1:
            raise SiteTemplateReferenceError("The source needs one verified derived template.")
        if self.state == "present" and self.template_id != identifiers[0]:
            raise SiteTemplateReferenceError("The direct and derived template identifiers differ.")
        return identifiers[0]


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
        references = tuple(self.reference(record, name) for name in self.FIELDS)
        return SiteTemplateReferences(site_id, org_id, references)

    def reference(self, record: dict[str, object], name: str) -> SiteTemplateReference:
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


@dataclass(slots=True, repr=False)
class DirectAssignments:
    """Collect one family while the site reader checks page counts, owners, and unique site IDs."""

    key: str
    entries: dict[str, SiteTemplateReference] = field(default_factory=dict, init=False)

    @staticmethod
    def _page(response: object) -> list[object]:
        """Check transport and size before extracting references from a page."""
        ResponseStatusRules.require_success(response)
        page = HeaderRules.read_metadata(response)
        rows = getattr(response, "data", None)
        if getattr(response, "proxy_error", None) is not False:
            raise SiteTemplateReferenceError("Cannot verify the site list.")
        if page.page * page.limit >= page.total and getattr(response, "next", None) not in (None, ""):
            raise SiteTemplateReferenceError("The final site page has a continuation.")
        if not isinstance(rows, list) or len(rows) > DiscoveryBounds().page_size:
            raise SiteTemplateReferenceError("Invalid assignment page size.")
        return rows

    def capture(self, response: object) -> None:
        """Hold only reference states until the caller verifies the complete inventory."""
        LOGGER.info("Checking a site assignment page.")
        rows = self._page(response)
        projector = SiteTemplateReferenceProjector()
        for row in rows:
            if not isinstance(row, dict) or "error" in row or not isinstance(row.get("id"), str):
                raise SiteTemplateReferenceError("Invalid site assignment.")
            self.entries[row["id"].lower()] = projector.reference(row, self.key)
        LOGGER.debug("Checked %d site assignments.", len(rows))

    def selected(self, site: SiteTemplateReferences) -> SiteTemplateReference:
        """Use the detail when the list omits a field, but never override an explicit value."""
        direct = next(item for item in site.references if item.field_name == self.key)
        listed = self.entries.get(site.site_id)
        if listed is None or (listed.state != "missing" and listed != direct):
            raise SiteTemplateReferenceError("Check the site assignment and site list.")
        return direct

    def verify(self, site: SiteTemplateReferences) -> SiteTemplateReference:
        """A derived-only source requires explicit null in both independent site reads."""
        direct = self.selected(site)
        if direct.state == "missing" or (direct.state == "null" and self.entries[site.site_id] != direct):
            raise SiteTemplateReferenceError("Check the direct source assignment and site list.")
        return direct

    @staticmethod
    def counts(value: object, *, derived_only: bool = False) -> tuple[int, int]:
        """Reject impossible direct and unreported site counts at the private message boundary."""
        if not isinstance(value, list) or len(value) != 2:
            raise SiteTemplateReferenceError("Supply both source site counts.")
        direct, missing = value
        if not all(isinstance(item, int) and not isinstance(item, bool) for item in value):
            raise SiteTemplateReferenceError("Supply integer source site counts.")
        if not isinstance(derived_only, bool):
            raise SiteTemplateReferenceError("Invalid source assignment origin.")
        if (
            direct < int(not derived_only)
            or missing < 0
            or direct + missing + int(derived_only) > DiscoveryBounds().max_records
        ):
            raise SiteTemplateReferenceError("Invalid source site counts.")
        return direct, missing
