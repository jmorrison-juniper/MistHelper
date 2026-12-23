"""Build independent routing profiles from authenticated source reads without assigning devices."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

from mistapi.api.v1.orgs.deviceprofiles import createOrgDeviceProfile, getOrgDeviceProfile, listOrgDeviceProfiles
from requests import Session

from src.interfaces.campus_clone.discovery.site.derived_templates import DerivedTemplateDiscovery, DerivedTemplatePage
from src.interfaces.campus_clone.discovery.site.devices.behavior.switch_interfaces import SwitchInterfaces
from src.interfaces.campus_clone.discovery.site.devices.schema.routers import RouterPair
from src.interfaces.campus_clone.planning.addressing.placement.preview import FabricPool, LabPreview
from src.interfaces.campus_clone.planning.composition import AssignedTemplate
from src.interfaces.campus_clone.planning.composition.names import TemplateNames
from src.interfaces.campus_clone.planning.composition.networks import NetworkReport
from src.mist.access.auth.operator.worker.campus.composition import ScopeReads
from src.mist.access.auth.operator.worker.campus.schema import CampusRequest
from src.mist.access.auth.operator.worker.campus.staging.inventory import Inventory
from src.mist.access.auth.operator.worker.campus.staging.inventory.profile_schema import ProfileDevices, ProfileReview
from src.mist.access.auth.operator.worker.campus.staging.schema import (
    LabAssignments,
    LabEvidence,
    PairedReview,
    ProfileAction,
    ProfileRequest,
    Snapshot,
)
from src.mist.access.auth.operator.worker.campus.templates import Record

LOGGER = logging.getLogger(__name__)
type Directory = tuple[tuple[str, str, str], ...]


@dataclass(frozen=True, slots=True, repr=False)
class ProfileInventory:
    """Verify both site owners and read all profile types because the SDK defaults to APs."""

    inventory: Inventory
    request: ProfileRequest
    templates: tuple[Snapshot, ...] = ()

    def directory(self) -> Directory:
        """Reject partial, ambiguous, or foreign records before checking the proposed names."""
        scope = self.request.destination
        rows = []
        LOGGER.info("Checking AP, switch, and gateway profile names in the lab.")
        for kind in ("ap", "switch", "gateway"):
            self.inventory.grants.current(admin_msp=self.request.msp)
            reply = listOrgDeviceProfiles(self.inventory.session, scope.org_id, type=kind, limit=1000, page=1)
            identifiers = DerivedTemplateDiscovery.validate_response(reply, scope.site_id, scope.org_id)
            if not DerivedTemplatePage.has_metadata(reply.headers) or len(identifiers) > 1000:
                raise ValueError("The profile list lacks complete page evidence.")
            for identifier, record in zip(identifiers, reply.data, strict=True):
                if record.get("type") != kind or "site_id" in record:
                    raise ValueError("The lab profile type or scope changed.")
                rows.append((identifier, kind, Record.name(record.get("name"))))
        if len({row[0] for row in rows}) != len(rows):
            raise ValueError("Duplicate lab profile identifier.")
        LOGGER.debug("Checked %d lab profiles.", len(rows))
        return tuple(sorted(rows))

    def verify_detail(self, identifier: str, action: ProfileAction, created: dict[str, object] | None = None) -> None:
        """Check the exact profile at creation and before each later submission."""
        org = self.request.destination.org_id
        self.inventory.grants.current(admin_msp=self.request.msp)
        LOGGER.info("Reading the %s profile independently.", action.kind)
        detail = Record.detail(getOrgDeviceProfile(self.inventory.session, org, identifier))
        for row in (detail,) if created is None else (created, detail):
            if row.get("org_id") != org or row.get("id") != identifier:
                raise ValueError("The profile owner or identifier changed.")
            if json.dumps(Record.settings(row), sort_keys=True, allow_nan=False) != action.body:
                raise ValueError("The device profile does not match the review.")
        LOGGER.debug("Verified the %s profile settings.", action.kind)

    def compare(self) -> tuple[ProfileReview, LabAssignments, LabEvidence]:
        """Rebuild the common allocation from both organizations, never from a client body."""
        request = self.request
        self.inventory.grants.current(admin_msp=request.msp)
        source, _ = self.inventory.site(request.msp, request.source)
        verified = self.inventory.verify_comparison(request)
        target, assignment = self.inventory.lab_sites(request)
        lab = self.inventory.lab_evidence(request, assignment)
        preview, devices = self._translate(verified, lab)
        actions = ProfileReview.translate(request, devices, preview)
        pair = None
        if self.templates:
            first, second = self.templates
            if (assignment, lab) != (first.assignment, first.lab):
                raise ValueError("The protected lab changed between reviews.")
            pair = PairedReview(first.review, second.review)
        return ProfileReview(request, source, target, preview.prefixes, actions, pair), assignment, lab

    def _assigned(self) -> tuple[AssignedTemplate, ...]:
        """Rebuild template claims from private source evidence, never from a submitted address list."""
        records = []
        for pending in self.templates:
            review = pending.review
            raw = Record.settings(json.loads(pending.source.original))
            records.append(
                AssignedTemplate.checked(review.source_template.identity[0], review.request.collection, raw, [])
            )
        return tuple(records)

    def _translate(self, verified: dict[str, dict[str, object]], lab: LabEvidence) -> tuple[LabPreview, ProfileDevices]:
        """Resolve only the reachable networks of a source topology with an actual member."""
        request = self.request
        inputs = request.allocation
        devices = self._devices(verified)
        secondary = devices.routers.secondary_prefixes() if devices.routers else ()
        options = self._options(verified["fabric_interfaces" if devices.switches else "fabric_plan"])
        scope = request.destination
        command = CampusRequest("networks", (request.msp, scope.org_id, scope.site_id))
        reads = ScopeReads(self.inventory.session, self.inventory.grants)
        reports = NetworkReport.parse(verified["networks"], request.source), NetworkReport.parse(
            reads.networks(command), scope
        )
        pool = FabricPool(inputs.pool, inputs.protected)
        preview = pool.translate(options, reports, set(lab.exclusions), self._assigned(), secondary)
        if inputs.sources != ",".join(source for source, _ in preview.prefixes):
            raise ValueError("The original fabric ranges changed.")
        return preview, devices

    def _devices(self, verified: dict[str, dict[str, object]]) -> ProfileDevices:
        """Use each projection that the worker just checked against the original evidence."""
        evidence = self.request.allocation.evidence
        if evidence is None:
            raise ValueError("The profile evidence is missing.")
        switches = None
        if evidence.switches:
            switches = SwitchInterfaces.parse(verified["fabric_interfaces"].get("interfaces"), evidence.switches)
        pair = evidence.router_plan
        routers = RouterPair.checked(verified["router_plan"]["routers"], (pair.first, pair.second)) if pair else None
        return ProfileDevices(switches, routers)

    def _options(self, fabric: dict[str, object]) -> dict[str, object]:
        """Require a listed switch with a real role on the requested source topology."""
        members, options = fabric.get("rows"), fabric.get("options")
        if not isinstance(members, list) or not isinstance(options, dict):
            raise ValueError("Missing source topology evidence.")
        selected = self.request.topology
        eligible = {
            row.get("id")
            for row in members
            if isinstance(row, dict) and row.get("topology_id") == selected and row.get("role") not in (None, "none")
        }
        if not eligible.issuperset(self.request.members):
            raise ValueError("A selected source switch does not belong to this topology.")
        settings = options.get(selected)
        if not isinstance(settings, dict):
            raise ValueError("Missing source topology settings.")
        return settings


@dataclass(slots=True, repr=False)
class ProfileRun:
    """Track only verified inventory additions within one consumed decision."""

    reader: ProfileInventory
    comparison: tuple[ProfileReview, LabAssignments, LabEvidence]
    expected: Directory
    review: ProfileAction
    verified: dict[str, ProfileAction] = field(default_factory=dict)

    def check(self) -> None:
        """Keep the complete profile directory as the final read before the reservation."""
        if self.reader.compare() != self.comparison:
            raise ValueError("The source or laboratory changed during profile creation.")
        self.check_saved()

    def check_saved(self) -> None:
        """Check earlier settings even when the next creation belongs to another collection."""
        for identifier, action in self.verified.items():
            self.reader.verify_detail(identifier, action)
        if self.reader.directory() != self.expected:
            raise ValueError("The laboratory profile directory changed.")

    def create(self, transport: Session) -> str:
        """Send one create request without retry or redirection. Never call the assignment endpoint."""
        scope = self.review.request
        previous = transport.max_redirects
        LOGGER.info("Submitting one new %s profile without a device assignment.", self.review.kind)
        try:
            transport.max_redirects = 0
            reply = createOrgDeviceProfile(
                self.reader.inventory.session, scope.destination.org_id, json.loads(self.review.body)
            )
        finally:
            transport.max_redirects = previous
        LOGGER.debug("Received the profile submission response.")
        if getattr(reply, "proxy_error", None) is False and getattr(reply, "status_code", None) in (400, 401, 403, 404):
            LOGGER.error("Mist rejected the device profile with HTTP %d.", reply.status_code)
            return "failed"
        self._verify(Record.detail(reply))
        return "created"

    def _verify(self, created: dict[str, object]) -> None:
        """Check new identity, exact settings, independent detail, and unchanged lab protections."""
        scope = self.review.request
        identifier = CampusRequest.identifier(created.get("id"))
        if identifier in {row[0] for row in self.expected}:
            raise ValueError("Mist returned an existing profile identifier.")
        self.reader.verify_detail(identifier, self.review, created)
        self.expected = tuple(sorted((*self.expected, (identifier, self.review.kind, scope.name))))
        self.check()
        self.reader.inventory.grants.current(admin_msp=scope.msp)
        self.verified[identifier] = self.review  # A name cannot prove that the earlier settings still match.
        LOGGER.debug("Verified one new %s profile.", self.review.kind)

    @classmethod
    def prepare(cls, reader: ProfileInventory) -> ProfileRun:
        """Require every proposed name to be available in all three collections."""
        comparison = reader.compare()
        directory = reader.directory()
        names = [action.request.name for action in comparison[0].actions]
        for kind in ("ap", "switch", "gateway"):
            existing = [name for _, family, name in directory if family == kind]
            TemplateNames.require_free("profile", names, existing)
            additions = sum(action.kind == kind for action in comparison[0].actions)
            if len(existing) + additions > 1000:
                raise ValueError("The new profiles would exceed the verified profile page.")
        return cls(reader, comparison, directory, comparison[0].actions[0])
