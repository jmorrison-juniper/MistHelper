"""Bind one nonpersistent Mist generation request to private switch and lab evidence."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

from mistapi.api.v1.sites.evpn_topologies import createSiteEvpnTopology
from requests import Session

from src.interfaces.campus_clone.discovery.evpn.schemas.checks.mac import MacRules
from src.interfaces.campus_clone.discovery.evpn.schemas.records.topology import EvpnTopologyDetail
from src.interfaces.campus_clone.discovery.evpn.site import SiteFabric, SwitchIndex
from src.interfaces.campus_clone.discovery.site.devices.schema.records import PageResult
from src.interfaces.campus_clone.domain.plan.source import SourceEvidence
from src.interfaces.campus_clone.domain.selection import SiteScope
from src.interfaces.campus_clone.planning.composition.names import TemplateNames
from src.mist.access.auth.operator.worker.campus.composition import ScopeReads
from src.mist.access.auth.operator.worker.campus.staging.inventory import Inventory
from src.mist.access.auth.operator.worker.campus.staging.inventory.generation import BuildResult, PortRoles
from src.mist.access.auth.operator.worker.campus.staging.inventory.generation.projection import Infrastructure
from src.mist.access.auth.operator.worker.campus.staging.schema import BuildRequest, LabAssignments, LabEvidence

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, repr=False)
class Hardware:
    """Retain a change detector, not the full device configuration."""

    mac: str
    model: str
    fingerprint: str
    ports: PortRoles


class BuildIndex(SwitchIndex):
    """Resolve only the signed device IDs within their verified sites."""

    def __init__(self, scope: SiteScope, selected: tuple[str, ...], *, lab: bool) -> None:
        """Use a new index for every inventory pass."""
        super().__init__(scope.org_id)
        self.selected = selected
        self.lab = lab
        self.entries: dict[str, Hardware] = {}

    def validate_page(self, response: object, site_id: str, page_number: int, page_size: int) -> PageResult:
        """Require a complete switch identity and reject any reported topology on a lab device."""
        page = super().validate_page(response, site_id, page_number, page_size)
        for row, device in zip(getattr(response, "data", ()), page.records, strict=True):
            key = device.device_id.lower()
            if key not in self.selected:
                continue
            if (
                device.device_type != "switch"
                or not device.model
                or row.get("org_id", self.organization) != self.organization
            ):
                raise ValueError("Invalid switch identity.")
            if self.lab and (row.get("evpntopo_id") is not None or row.get("evpn_config") is not None):
                raise ValueError("A lab switch already reports EVPN settings.")
            mac = MacRules.require_mac("switch", row.get("mac"))
            evidence = SourceEvidence.fingerprint({"ok": True, "device": row})
            self.entries[key] = Hardware(mac, device.model, evidence, PortRoles.read(row))
        return page

    def read(self, reads: ScopeReads, msp: str, site: str) -> tuple[Hardware, ...]:
        """Preserve operator pair order even when inventory pages change order."""
        reads.check_switches((msp, self.organization, site), self)
        if self.entries.keys() != set(self.selected):
            raise ValueError("A selected switch is missing.")
        return tuple(self.entries[key] for key in self.selected)


@dataclass(frozen=True, slots=True, repr=False)
class BuildReview:
    """Keep MACs, operator evidence, and change detectors out of the public response."""

    request: BuildRequest
    design: Infrastructure
    labels: tuple[tuple[str, str], tuple[str, str]]
    devices: tuple[tuple[Hardware, ...], tuple[Hardware, ...]]
    assignment: LabAssignments
    lab: LabEvidence

    def switches(self, *, private: bool) -> list[dict[str, object]]:
        """Expose lab IDs for review and resolve lab MACs only inside the worker."""
        source, lab = self.devices
        targets = tuple(item.mac for item in lab) if private else self.request.targets
        return self.design.members({item.mac: target for item, target in zip(source, targets, strict=True)})

    def public(self) -> dict[str, object]:
        """Show each operator the exact translated fields, never the device fingerprint."""
        names = self.design.source.settings.pod_names
        rows = self.switches(private=False)
        for row in rows:
            row["device"] = row.pop("mac")
        overrides = {(item.mac, item.origin): item.ports for item in self.design.source.settings.overrides}
        return {
            "labels": [list(pair) for pair in self.labels],
            "topology": self.design.source.topology_id.lower(),
            "prefixes": [list(pair) for pair in self.design.prefixes],
            "exclusions": list(self.lab.exclusions),
            "options": json.loads(self.design.options),
            "pod_names": dict(names) if names is not None else None,
            "switches": rows,
            "models": [item.model for item in self.devices[0]],
            "port_roles": {
                target: source.ports.compare(lab.ports)
                for target, source, lab in zip(self.request.targets, *self.devices, strict=True)
            },
            "port_overrides": {
                target: lab.ports.overrides(source.mac, overrides)
                for target, source, lab in zip(self.request.targets, *self.devices, strict=True)
            },
        }

    def submit(self, inventory: Inventory, transport: Session) -> BuildResult:
        """Set overwrite to false inside the trusted call and never follow a redirect."""
        switches = self.switches(private=True)
        body = {
            "name": self.request.name,
            "overwrite": False,
            "switches": switches,
            "evpn_options": json.loads(self.design.options),
        }
        if self.design.source.settings.pod_names is not None:
            body["pod_names"] = dict(self.design.source.settings.pod_names)
        previous = transport.max_redirects
        LOGGER.info("Requesting one EVPN infrastructure build without storage.")
        try:
            transport.max_redirects = 0
            reply = createSiteEvpnTopology(inventory.session, self.request.destination.site_id, body)
        finally:
            transport.max_redirects = previous
        LOGGER.debug("Received the EVPN build response.")
        if getattr(reply, "proxy_error", None) is False and getattr(reply, "status_code", None) in (400, 401, 403, 404):
            return BuildResult("failed")
        return self.design.compare(self.request, reply, switches)


@dataclass(frozen=True, slots=True, repr=False)
class BuildInventory:
    """Reconstruct the selected infrastructure at review, submission, and verification."""

    inventory: Inventory
    request: BuildRequest

    def collect(self) -> BuildReview:
        """Compare the whole selected topology with fresh lab membership and management evidence."""
        request = self.request
        self.inventory.grants.current(admin_msp=request.msp)
        source = self.inventory.site(request.msp, request.source)[0]
        reads = ScopeReads(self.inventory.session, self.inventory.grants)
        first = BuildIndex(request.source, request.members, lab=False)
        members = first.read(reads, request.msp, request.source.site_id)
        topology = self._source(reads, members)
        destination, assignment = self.inventory.lab_sites(request)
        lab = self.inventory.lab_evidence(request, assignment)
        second = BuildIndex(request.destination, request.targets, lab=True)
        targets = second.read(reads, request.msp, request.destination.site_id)
        second.require_targets(request.targets, lab.infrastructure[0])
        self._verify(lab, members, targets)
        design = Infrastructure.translate(topology, request.allocation, lab.exclusions)
        self.inventory.grants.current(admin_msp=request.msp)
        return BuildReview(request, design, (source, destination), (members, targets), assignment, lab)

    def _source(self, reads: ScopeReads, members: tuple[Hardware, ...]) -> EvpnTopologyDetail:
        """Reject a subset and never infer the source topology from a displayed name."""
        scope = self.request.source
        site = SiteFabric.read(
            self.inventory.session,
            lambda: reads.verify_site(self.request.msp, scope.org_id, scope.site_id),
            require_paging=True,
        )
        addresses = {item.mac for item in members}
        for detail in site.details:
            if {item.mac for item in detail.switches} == addresses:
                return detail
        raise ValueError("Map all switches of one source topology.")

    def _verify(self, lab: LabEvidence, members: tuple[Hardware, ...], targets: tuple[Hardware, ...]) -> None:
        """Exclude an occupied site, reused hardware, or a conflicting organization topology."""
        if {item.mac for item in members}.intersection(item.mac for item in targets):
            raise ValueError("Source and lab switch addresses overlap.")
        if any(first.model != second.model for first, second in zip(members, targets, strict=True)):
            raise ValueError("The switch models differ.")
        for detail in lab.infrastructure[0]:
            if (
                detail.site_id is not None
                or not detail.name
                or TemplateNames.key(detail.name) == TemplateNames.key(self.request.name)
            ):
                raise ValueError("Check existing lab topologies.")
