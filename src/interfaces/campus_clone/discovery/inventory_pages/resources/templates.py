"""Validate private site template observations before either interface displays them."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from src.interfaces.campus_clone.discovery.site.template_references import SiteTemplateReferenceProjector
from src.mist.access.auth.operator.worker.campus.schema import CampusRequest, CampusRows

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, repr=False)
class TemplateFamily:
    """Keep an absent assignment distinct from an empty or unavailable derived list."""

    field: str
    direct: str
    derived: tuple[str, ...] | None

    @classmethod
    def parse(cls, row: object) -> TemplateFamily:
        """Accept only a known family and an ID that agrees with its direct state."""
        if not isinstance(row, dict) or set(row) != {"field", "state", "id", "derived_ids"}:
            raise ValueError("Invalid template fields.")
        field, state = row["field"], row["state"]
        if field not in SiteTemplateReferenceProjector.FIELDS:
            raise ValueError("Unknown template family.")
        if state == "present":
            direct = CampusRequest.identifier(row["id"])
        elif state in ("null", "missing") and row["id"] is None:
            direct = state
        else:
            raise ValueError("Invalid direct template assignment.")
        return cls(field, direct, cls._derived(field, row["derived_ids"]))

    @staticmethod
    def _derived(field: str, value: object) -> tuple[str, ...] | None:
        """Only router templates lack a verified derived lookup."""
        if field == "routertemplate_id" and value is None:
            return None
        if field == "routertemplate_id" or not isinstance(value, list):
            raise ValueError("Invalid derived template evidence.")
        identifiers = tuple(CampusRequest.identifier(item) for item in value)
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("Duplicate derived template ID.")
        return identifiers

    def lines(self, side: str) -> tuple[str, ...]:
        """Show discrepancies without assuming that a derived template overrides a direct assignment."""
        family = self.field.removesuffix("template_id")
        label = f"{side} {'switch' if family == 'network' else family}"
        observed = "unavailable" if self.derived is None else ", ".join(self.derived) or "none"
        line = f"{label} template: direct {self.direct}. Derived: {observed}."
        if self.derived is not None and self.direct not in ("missing", "null") and self.direct not in self.derived:
            return line, f"{label}: the direct ID is absent from the derived list."
        return (line,)


@dataclass(frozen=True, slots=True, repr=False)
class TemplateReport:
    """Hold all observed families in a stable order without granting write authority."""

    families: tuple[TemplateFamily, ...]

    @classmethod
    def parse(cls, reply: object) -> TemplateReport:
        """Reject extra fields and false claims of complete configuration."""
        LOGGER.info("Checking the private template evidence.")
        if not isinstance(reply, dict) or set(reply) != {"ok", "complete", "rows"}:
            raise ValueError("Invalid template reply.")
        rows = CampusRows.bounded(reply)["rows"]
        if reply["ok"] is not True or reply["complete"] is not False or not isinstance(rows, list):
            raise ValueError("Cannot verify the template evidence.")
        fields = SiteTemplateReferenceProjector.FIELDS
        if len(rows) != len(fields):
            raise ValueError("Unexpected number of template families.")
        families = {item.field: item for item in map(TemplateFamily.parse, rows)}
        if len(families) != len(fields):
            raise ValueError("Duplicate template family.")
        LOGGER.debug("Checked %d template families.", len(families))
        return cls(tuple(families[field] for field in fields))

    def lines(self, side: str) -> tuple[str, ...]:
        """Label each observation so a lab assignment cannot be mistaken for a source reference."""
        return tuple(line for family in self.families for line in family.lines(side))
