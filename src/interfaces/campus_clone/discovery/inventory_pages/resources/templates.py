"""Validate private site template observations before either interface displays them."""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace

from src.interfaces.campus_clone.discovery.site.template_references import SiteTemplateReferenceProjector
from src.interfaces.campus_clone.domain.selection import SiteScope
from src.interfaces.campus_clone.planning.composition import AssignedTemplate
from src.interfaces.campus_clone.planning.composition.services import ServiceDependencies
from src.interfaces.campus_clone.planning.routing.network import NetworkFields
from src.mist.access.auth.operator.worker.campus.schema import CampusRequest, CampusRows

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, repr=False)
class LabServices:
    """Accept observations for the original lab and the exact translated definitions only."""

    results: tuple[tuple[str, str], ...]

    @classmethod
    def parse(cls, reply: object, site: SiteScope, matches: list[list[str]]) -> LabServices:
        """Refuse reordered or partial results and extra fields that could disclose lab data."""
        if not isinstance(reply, dict) or set(reply) != {"ok", "complete", "org_id", "site_id", "results"}:
            raise ValueError("Invalid lab service fields.")
        if reply["ok"] is not True or reply["complete"] is not False:
            raise ValueError("Invalid lab service status.")
        if (reply["org_id"], reply["site_id"]) != (site.org_id, site.site_id):
            raise ValueError("Unexpected lab service owner.")
        results = CampusRows.bounded(reply)["results"]
        if not isinstance(results, list) or not matches or len(results) != len(matches):
            raise ValueError("Incomplete lab service results.")
        return cls(tuple(cls._result(pair, row) for pair, row in zip(matches, results, strict=True)))

    @staticmethod
    def _result(pair: list[str], row: object) -> tuple[str, str]:
        """Bind one status to its service name and translated settings."""
        if not isinstance(row, list) or len(row) != 3 or row[:2] != pair:
            raise ValueError("The proposed service matches changed.")
        if row[2] not in ("missing", "ambiguous", "different", "matching"):
            raise ValueError("Invalid lab service status.")
        return pair[0], row[2]

    def permits_review(self, components: tuple[str, ...]) -> bool:
        """Do not promote an implicit comparison or a mixed selection to a policy review."""
        required = {"fabric_topology", "networks", "gateway_templates", "application_policies"}
        return (
            set(components) in (required, required | {"switch_templates"})
            and bool(self.results)
            and all(status == "matching" for _, status in self.results)
        )

    def lines(self, *, review: bool = False) -> tuple[str, ...]:
        """Distinguish configuration equality from effective policy behavior."""
        return (
            *(f"Lab service {name}: {status}." for name, status in self.results),
            (
                "A separate review checks derived services. No service will change."
                if review
                else "Gateway preview only. A match does not verify service groups or user tenants."
            ),
        )


@dataclass(frozen=True, slots=True, repr=False)
class LabPrefixes:
    """Keep the three private exclusion sources distinct for the comparison report."""

    templates: frozenset[str]
    management: frozenset[str]
    fabric: frozenset[str]

    def combined(self) -> set[str]:
        """Combine the lab protections without exposing topology membership."""
        return set(self.templates.union(self.management, self.fabric))

    def lines(self) -> tuple[str, ...]:
        """Show coverage without disclosing the private network names."""
        return (
            f"Distinct lab switch and gateway template prefixes checked: {len(self.templates)}.",
            f"Lab interface, route, VRF, DNS, NTP, and DHCP relay prefixes checked: {len(self.management)}.",
            f"Lab site and organization EVPN prefixes checked: {len(self.fabric)}.",
        )


@dataclass(frozen=True, slots=True, repr=False)
class SitePrefixes:
    """Accept only a successful prefix report for the requested lab."""

    prefixes: frozenset[str]

    @classmethod
    def parse(cls, reply: object, site: SiteScope) -> SitePrefixes:
        """Reject a scope mismatch, unsupported fields, and noncanonical or repeated subnets."""
        if not isinstance(reply, dict) or set(reply) != {"ok", "complete", "org_id", "site_id", "prefixes"}:
            raise ValueError("Invalid lab prefix fields.")
        if reply["ok"] is not True or reply["complete"] is not False:
            raise ValueError("Invalid lab prefix status.")
        if reply["org_id"] != site.org_id or reply["site_id"] != site.site_id:
            raise ValueError("Unexpected lab prefix owner.")
        return cls(cls._validated(CampusRows.bounded(reply)["prefixes"]))

    @staticmethod
    def _validated(rows: object) -> frozenset[str]:
        """Keep one canonical representation for each IPv4 or IPv6 subnet."""
        if not isinstance(rows, list):
            raise ValueError("Invalid lab prefix list.")
        prefixes: set[str] = set()
        for prefix in rows:
            if not isinstance(prefix, str) or prefix in prefixes:
                raise ValueError("Invalid or repeated lab prefix.")
            NetworkFields.network(prefix, 6 if ":" in prefix else 4)
            prefixes.add(prefix)
        return frozenset(prefixes)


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

    def assigned(self, reply: dict[str, object], site: SiteScope, family: str) -> AssignedTemplate:
        """Bind the verified origin to the direct state and the single observed identifier."""
        self._require_site(reply, site)
        if family not in ("switch", "gateway"):
            raise ValueError("Invalid template family.")
        key = "network" if family == "switch" else "gateway"
        collection = f"{key}_templates"
        assignment = next(item for item in self.families if item.field == f"{key}template_id")
        identifier = CampusRequest.identifier(reply["id"])
        derived_only = assignment.direct == "null"
        if reply["derived_only"] is not derived_only or assignment.direct not in ("null", identifier):
            raise ValueError("The source template origin changed.")
        if reply["collection"] != collection or assignment.derived != (identifier,):
            raise ValueError("The source template assignment changed.")
        settings = CampusRows.bounded(reply)["settings"]
        template = AssignedTemplate.checked(identifier, collection, settings, reply["services"])
        linked = ServiceDependencies.linked(template.record(), reply.get("linked", []))
        return replace(template, derived_only=derived_only, linked=linked)

    @staticmethod
    def _require_site(reply: object, site: SiteScope) -> None:
        """Refuse another site's settings or a claim of complete configuration."""
        fields = {"ok", "complete", "org_id", "site_id", "id", "collection", "settings", "services", "derived_only"}
        if isinstance(reply, dict) and reply.get("collection") == "gateway_templates" and reply.get("linked"):
            fields.add("linked")
        if (
            not isinstance(reply, dict)
            or set(reply) != fields
            or reply["ok"] is not True
            or reply["complete"] is not False
        ):
            raise ValueError("Invalid template plan response.")
        if reply["org_id"] != site.org_id or reply["site_id"] != site.site_id:
            raise ValueError("Unexpected source template site.")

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
