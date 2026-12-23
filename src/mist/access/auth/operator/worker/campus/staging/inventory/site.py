"""Create a separate site only from template IDs verified in the same decision."""

import json
import logging
from dataclasses import dataclass, field, replace

from mistapi.api.v1.orgs.sites import createOrgSite
from mistapi.api.v1.sites.sites import getSiteInfo
from requests import Session

from src.interfaces.campus_clone.discovery.site.template_references import DirectAssignments, SiteTemplateReference
from src.interfaces.campus_clone.planning.composition.names import TemplateNames
from src.mist.access.auth.operator.worker.campus.composition import ScopeReads
from src.mist.access.auth.operator.worker.campus.schema import CampusRequest
from src.mist.access.auth.operator.worker.campus.staging.inventory import Inventory
from src.mist.access.auth.operator.worker.campus.staging.inventory.profiles import ProfileRun
from src.mist.access.auth.operator.worker.campus.staging.schema import (
    LabAssignments,
    SiteReview,
    Snapshot,
    SwitchRequest,
)
from src.mist.access.auth.operator.worker.campus.templates import Record

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, repr=False)
class SiteDirectory:
    """Compare every site name and identifier without sending unrelated sites to either client."""

    inventory: Inventory
    request: SwitchRequest

    def read(self, expected: LabAssignments) -> tuple[tuple[str, str], ...]:
        """Verify names and both assignments from the same complete directory pages."""
        request = self.request
        self.inventory.grants.current(admin_msp=request.msp)
        LOGGER.info("Checking the lab site directory.")
        reads = ScopeReads(self.inventory.session, self.inventory.grants)
        switches = DirectAssignments("networktemplate_id")
        gateways = DirectAssignments("gatewaytemplate_id")
        rows = reads.sites(request.msp, request.destination.org_id, switches, gateways).entries
        if expected.listed != frozenset(switches.entries.items()).union(gateways.entries.items()):
            raise ValueError("The lab assignments changed during the directory check.")
        directory = tuple(sorted((identifier, Record.name(name)) for identifier, name in rows))
        LOGGER.debug("Checked %d lab sites.", len(directory))
        return directory

    def review(self, first: Snapshot, second: Snapshot) -> SiteReview:
        """Refuse an existing name before the operator can approve either template."""
        directory = self.read(first.assignment)
        TemplateNames.require_free("site", (self.request.name,), [name for _, name in directory])
        if dict(directory).get(self.request.destination.site_id) != first.review.destination[1]:
            raise ValueError("The protected site changed.")
        return SiteReview(first.review, second.review, directory)


@dataclass(slots=True, repr=False)
class SiteRun:
    """Keep server-issued identifiers local to one consumed approval, never a name lookup."""

    directory: SiteDirectory
    review: SiteReview
    templates: tuple[Snapshot, Snapshot]
    profiles: ProfileRun | None = None
    identifiers: dict[str, str] = field(default_factory=dict, init=False)

    def check_directory(self) -> None:
        """Stop the next action if another client changed any site name or identity."""
        if self.directory.read(self.templates[0].assignment) != self.review.directory:
            raise ValueError("The lab site directory changed.")

    def preflight(self) -> None:
        """Repeat the original source checks and verify both new records before association."""
        inventory = self.directory.inventory
        if self.profiles:
            self.profiles.check_saved()
        inventory.verify_comparison(self.directory.request)
        for pending in self.templates:
            source = inventory.source(pending.review.request)
            if source.source != pending.review.source or source.snapshot() != pending.source:
                raise ValueError("The source template changed before site creation.")
        self.verify_lab(self.templates[0].assignment)
        self.check_directory()  # The final GET must cover all names in the destination collection.

    def verify_lab(self, assignment: LabAssignments) -> None:
        """Check the original protected site, both template collections, and the exact settings."""
        inventory = self.directory.inventory
        first = self.templates[0]
        expected = first.review.destination, assignment
        if inventory.lab_sites(self.directory.request) != expected:
            raise ValueError("The lab assignments changed.")
        for pending in self.templates:
            self.verify_template(pending)
        if inventory.lab_evidence(self.directory.request, assignment) != first.lab:
            raise ValueError("The protected lab settings changed.")

    def verify_template(self, pending: Snapshot) -> None:
        """Require the exact new ID and settings before a later dependent request."""
        inventory = self.directory.inventory
        request = pending.review.request
        identifier = self.identifiers[request.family]
        if inventory.targets(request) != tuple(sorted((*pending.inventory, (identifier, request.name)))):
            raise ValueError("A lab template collection changed.")
        detail = Record.template(inventory.session, request.destination, identifier, switch=request.family == "switch")
        if json.dumps(Record.settings(detail), sort_keys=True, allow_nan=False) != pending.review.body:
            raise ValueError("A verified template changed.")

    def create(self, transport: Session) -> str:
        """Submit only the reviewed name and both verified IDs, with no redirect or update."""
        request = self.directory.request
        body = {
            "name": request.name,
            "networktemplate_id": self.identifiers["switch"],
            "gatewaytemplate_id": self.identifiers["gateway"],
        }
        previous = transport.max_redirects
        LOGGER.info("Submitting the new lab site with two verified template IDs.")
        try:
            transport.max_redirects = 0
            reply = createOrgSite(self.directory.inventory.session, request.destination.org_id, body.copy())
        finally:
            transport.max_redirects = previous
        LOGGER.debug("Received the site creation response.")
        if getattr(reply, "proxy_error", None) is False and getattr(reply, "status_code", None) in (400, 401, 403, 404):
            LOGGER.error("Mist rejected the new site with HTTP %d.", reply.status_code)
            return "failed"
        self.verify(Record.detail(reply), body)
        return "created"

    def verify(self, created: dict[str, object], body: dict[str, str]) -> None:
        """Require agreement between the response, independent detail, directory, and assignments."""
        identifier = CampusRequest.identifier(created.get("id"))
        scope = self.directory.request
        if identifier in dict(self.review.directory) or identifier == scope.source.site_id:
            raise ValueError("The site ID is not new.")
        expected = {**body, "id": identifier, "org_id": scope.destination.org_id}
        if any(created.get(key) != value for key, value in expected.items()):
            raise ValueError("The new site response differs from the review.")
        inventory = self.directory.inventory
        inventory.grants.current(admin_msp=scope.msp)
        LOGGER.info("Verifying the new lab site and both direct assignments.")
        detail = Record.detail(getSiteInfo(inventory.session, identifier))
        if any(detail.get(key) != value for key, value in expected.items()):
            raise ValueError("The new site detail differs from the review.")
        self._verify_assignments(identifier, body)
        inventory.grants.current(admin_msp=scope.msp)
        LOGGER.debug("Verified one new site with two direct assignments.")

    def _verify_assignments(self, identifier: str, body: dict[str, str]) -> None:
        """Allow only the new site and its two reviewed template references in the final inventory."""
        original = self.templates[0].assignment
        added = {(identifier, SiteTemplateReference(key, "present", body[key])) for key in body if key != "name"}
        assigned = replace(original, listed=original.listed.union(added))
        self.verify_lab(assigned)
        expected = (*self.review.directory, (identifier, self.directory.request.name))
        if self.directory.read(assigned) != tuple(sorted(expected)):
            raise ValueError("The lab site directory differs from the review.")
        if self.profiles:
            self.profiles.check_saved()  # The new assignments change the site inventory, not the profile directory.
