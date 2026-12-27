"""Collect private evidence for creation of lab templates and a separate site."""

import hashlib
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, replace

from mistapi import APISession
from mistapi.api.v1.orgs.gatewaytemplates import listOrgGatewayTemplates
from mistapi.api.v1.orgs.networktemplates import listOrgNetworkTemplates
from mistapi.api.v1.sites.gatewaytemplates import listSiteGatewayTemplatesDerived
from mistapi.api.v1.sites.networktemplates import listSiteNetworkTemplatesDerived
from mistapi.api.v1.sites.sites import getSiteInfo

from src.interfaces.campus_clone.discovery.evpn.site import FabricPools
from src.interfaces.campus_clone.discovery.inventory_pages.composition import (
    NetworkInventoryComposition,
    PolicyDirectory,
)
from src.interfaces.campus_clone.discovery.inventory_pages.resources.service_policy import PolicyLinks
from src.interfaces.campus_clone.discovery.site.derived_templates import DerivedTemplateDiscovery, DerivedTemplatePage
from src.interfaces.campus_clone.discovery.site.site_ownership import VerifiedSite
from src.interfaces.campus_clone.discovery.site.template_references import (
    DirectAssignments,
    SiteTemplateReference,
    SiteTemplateReferenceProjector,
    SiteTemplateReferences,
)
from src.interfaces.campus_clone.domain.plan.source import SourceEvidence
from src.interfaces.campus_clone.domain.selection import SiteScope
from src.interfaces.campus_clone.planning.addressing.placement.preview import LabInputs, LabPreview
from src.interfaces.campus_clone.planning.composition.names import TemplateNames
from src.interfaces.campus_clone.planning.composition.services import ServiceDependencies, ServiceMatches
from src.interfaces.campus_clone.planning.composition.templates import TemplateFields, TemplatePlanner, TemplateSubnets
from src.interfaces.campus_clone.planning.routing.network import NetworkFields
from src.mist.access.auth.operator.worker.campus.composition import ScopeReads
from src.mist.access.auth.operator.worker.campus.grants import OperatorGrants
from src.mist.access.auth.operator.worker.campus.schema import AccessDenied, CampusRequest
from src.mist.access.auth.operator.worker.campus.staging.schema import (
    Allocation,
    BuildRequest,
    LabAssignments,
    LabEvidence,
    PolicyEvidence,
    PolicyPairRequest,
    PolicyRequest,
    PolicyReview,
    ProfileRequest,
    Snapshot,
    SourceSnapshot,
    SwitchRequest,
    SwitchReview,
    SwitchScope,
    TemplateOrigin,
)
from src.mist.access.auth.operator.worker.campus.templates import LabTemplates, Record, TemplateChecks

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, repr=False)
class LabNetworks:
    """Bind the supported organization settings to the review without exporting the inventory."""

    evidence: tuple[tuple[str, str], ...]
    exclusions: tuple[str, ...]

    @classmethod
    def read(
        cls, session: APISession, grants: OperatorGrants, request: SwitchRequest | ProfileRequest | BuildRequest
    ) -> LabNetworks:
        """Authorize each page independently and never follow a supplied continuation URL."""
        scope = request.destination

        def authorize(org: str) -> None:
            """Require the original MSP administrator grant and membership on every page."""
            grants.current(admin_msp=request.msp)
            if org != scope.org_id or org not in dict(ScopeReads(session, grants).organizations(request.msp).entries):
                raise AccessDenied

        reader = NetworkInventoryComposition(session).discovery(authorize)
        result = reader.discover(scope.org_id, page_size=1000, max_pages=2, max_networks=2000)
        if result.blocked_network_ids:
            raise ValueError("The lab has unsupported network settings.")
        records = {item.resource_id: item.configuration() for item in result.networks}
        evidence = tuple(sorted((key, json.dumps(value, sort_keys=True)) for key, value in records.items()))
        return cls(evidence, cls.overlaps(request.allocation, tuple(records.values())))

    @staticmethod
    def overlaps(allocation: Allocation, records: tuple[dict[str, object], ...]) -> tuple[str, ...]:
        """Exclude only canonical subnets that can intersect this allocation."""
        subnets = {
            str(NetworkFields.network(record[field], version))
            for record in records
            for field, version in (("subnet", 4), ("subnet6", 6))
            if field in record
        }
        return LabNetworks.exclusions_for(allocation, subnets)

    @staticmethod
    def exclusions_for(allocation: Allocation, prefixes: set[str]) -> tuple[str, ...]:
        """Keep additional exclusions for every selected lab pool."""
        pools = LabInputs.pool_inputs(allocation.pool, allocation.protected)
        return pools.additional(prefixes)

    @staticmethod
    def preview(allocation: Allocation, exclusions: tuple[str, ...] = ()) -> LabPreview:
        """Keep the operator exclusions and refuse a combined list above the planner bound."""
        protected = ",".join((allocation.protected, *exclusions))
        return LabPreview.build(allocation.sources, allocation.pool, protected, "")


@dataclass(frozen=True, slots=True, repr=False)
class SourceTemplate:
    """Keep one verified assignment and its settings together during the two inventory reads."""

    request: SwitchRequest
    source: tuple[str, str]
    template: tuple[str, str]
    original: dict[str, object]
    projection: str
    consumers: frozenset[tuple[str, SiteTemplateReference]]

    def origin(self) -> TemplateOrigin:
        """Count the selected site only when its detail proves a direct assignment."""
        LOGGER.info("Checking direct source template use.")
        derived_only = dict(self.consumers)[self.request.source.site_id].state == "null"
        others = [item for site, item in self.consumers if site != self.request.source.site_id]
        direct = int(not derived_only) + sum(item.template_id == self.template[0] for item in others)
        missing = sum(item.state == "missing" for item in others)
        LOGGER.debug("Found %d direct sites and %d other sites without the field.", direct, missing)
        return TemplateOrigin(self.template, (direct, missing), derived_only)

    def snapshot(self) -> SourceSnapshot:
        """Compare exact JSON types and assignment identities during the final check."""
        LOGGER.info("Recording private source template evidence.")
        original = json.dumps(self.original, sort_keys=True, allow_nan=False)
        LOGGER.debug("Recorded source evidence for %d sites.", len(self.consumers))
        return SourceSnapshot(original, self.projection, self.consumers)

    @staticmethod
    def validate_inputs(inputs: Allocation) -> None:
        """Reject invalid manual ranges and lab protections before any cloud request."""
        if inputs.sources == "auto":
            LabInputs.pool_inputs(inputs.pool, inputs.protected)
        else:
            LabNetworks.preview(inputs)

    def prefixes(self) -> tuple[str, ...]:
        """Only automatic allocation reads subnet claims from the source settings."""
        if self.request.allocation.sources != "auto":
            return ()
        return TemplateFields.prefixes(Record.settings(self.original), switch=self.request.family == "switch")

    def allocation(self, peer: SourceTemplate | tuple[str, ...]) -> tuple[Allocation, tuple[str, ...]]:
        """Check both sources after authorization, before automatic allocation reads either prefix list."""
        TemplateChecks.source(Record.settings(self.original), self.request.family == "switch")
        if isinstance(peer, SourceTemplate):
            TemplateChecks.source(Record.settings(peer.original), peer.request.family == "switch")
            TemplatePlanner.check_scope(
                {
                    self.request.collection: [Record.settings(self.original)],
                    peer.request.collection: [Record.settings(peer.original)],
                }
            )
            peer = peer.prefixes()
        inputs = self.request.allocation
        if inputs.sources != "auto":
            return inputs, peer
        prefixes = TemplateSubnets.combine(self.prefixes(), peer)
        return replace(inputs, sources=",".join(prefixes)), peer


@dataclass(frozen=True, repr=False)
class PolicyBindings(PolicyEvidence):
    """Keep the ID and canonical definition of each referenced service private."""

    @staticmethod
    def _directory(inventory: Inventory, request: PolicyRequest, scope: SiteScope) -> PolicyDirectory:
        """Require both the site and administrator grant around each linked policy read."""

        def authorize() -> None:
            """Stop when either scope no longer belongs to the selected MSP."""
            inventory.site(request.msp, scope)
            inventory.grants.current(admin_msp=request.msp)

        return PolicyDirectory(inventory.session, scope, authorize)

    @classmethod
    def read(cls, inventory: Inventory, request: PolicyRequest, settings: dict[str, object]) -> PolicyBindings:
        """Require the organization and derived views to agree in both scopes."""
        with TemplateChecks.policies():  # Name an override in the source rules for the operator.
            identifiers = PolicyLinks.identifiers(settings)  # Only pure links can enter the source comparison.
        origin = cls._directory(inventory, request, request.source)
        source = Record.policy_links(origin, identifiers, by_name=False)
        target = cls._directory(inventory, request, request.destination)
        lab = Record.policy_links(target, source.names, by_name=True)
        if set(identifiers).intersection(identifier for identifier, _ in lab.records):
            raise ValueError("A source policy ID cannot identify a lab policy.")
        expanded = source.expand(settings)
        ServiceDependencies.linked(expanded, list(source.names))
        names = ServiceDependencies.references(expanded)
        records = cls._services(inventory, request, names)
        return cls(records, source, lab)

    @classmethod
    def _services(
        cls, inventory: Inventory, request: PolicyRequest, names: tuple[str, ...]
    ) -> tuple[tuple[str, str], ...]:
        """Verify every dependency of the expanded rules against both service inventories."""
        if not names:
            raise ValueError("The selected gateway has no service dependencies.")
        LOGGER.info("Checking %d policy references in both organizations and sites.", len(names))
        services = NetworkInventoryComposition(inventory.session)
        records = []
        for scope in (request.source, request.destination):
            inventory.site(request.msp, scope)
            inventory.grants.current(admin_msp=request.msp)
            with TemplateChecks.policies(source=scope == request.source):  # Name only a source gap.
                rows = services.services(scope, names)
            inventory.grants.current(admin_msp=request.msp)
            derived = services.derived_services(scope, names)
            for name, row in zip(names, rows, strict=True):
                records.append(cls._verified(row, derived[TemplateNames.key(name)]))
            inventory.site(request.msp, scope)
            inventory.grants.current(admin_msp=request.msp)
        LOGGER.debug("Verified %d organization and derived service pairs.", len(records))
        return tuple(records)

    @staticmethod
    def _verified(row: dict[str, object], candidates: list[dict[str, object]]) -> tuple[str, str]:
        """A name match cannot substitute for an exact ID and complete derived definition."""
        identifier = CampusRequest.identifier(row.get("id"))
        if len(candidates) != 1 or candidates[0].get("id") != identifier or "site_id" in row:
            raise ValueError("The organization and derived service identities differ.")
        settings = Record.settings(row)
        Record.check_derived(candidates[0], settings, complete=True)
        return identifier, json.dumps(settings, sort_keys=True, allow_nan=False)

    def translate(
        self, settings: dict[str, object], request: PolicyRequest, preview: LabPreview
    ) -> tuple[str, tuple[str, ...]]:
        """Use only source settings to produce the body. Never submit a service definition."""
        LOGGER.info("Comparing translated gateway policy references with the lab.")
        split = len(self.records) // 2
        services = [json.loads(text) for _, text in self.records[:split]]
        settings = self.source.expand(settings)
        with TemplateChecks.policies():  # Name a source tenant that is not a gateway network.
            ServiceDependencies.checked(settings, services)
        document = {request.collection: [{**settings, "name": request.name}], "services": services}
        routing = preview.with_routing(json.dumps({"templates": document}, allow_nan=False)).routing
        result = json.loads(routing)["templates"]
        body = result[request.collection][0]
        translated = ServiceDependencies.checked(body, result["services"])
        if translated != tuple(text for _, text in self.records[split:]):
            raise ValueError("The translated service does not match the lab.")
        if request.service_digest != ServiceMatches.fingerprint({"services": result["services"]}):
            raise ValueError("The reviewed service definitions changed.")
        LOGGER.debug("Verified %d translated service definitions.", len(translated))
        return json.dumps(body, sort_keys=True, allow_nan=False), translated


@dataclass(frozen=True, repr=False)
class Inventory:
    """Read the selected MSP and validate both site owners before using their resources."""

    session: APISession
    grants: OperatorGrants

    def site(
        self, msp: str, scope: SiteScope, *assignments: DirectAssignments
    ) -> tuple[tuple[str, str], SiteTemplateReferences]:
        """Require both list membership and a matching site detail."""
        reads = ScopeReads(self.session, self.grants)
        organization = Record.name(dict(reads.organizations(msp).entries).get(scope.org_id))
        rows = reads.sites(msp, scope.org_id, *assignments)
        site = Record.name(dict(rows.entries).get(scope.site_id))
        LOGGER.info("Checking the site owner and template assignments.")
        data = Record.detail(getSiteInfo(self.session, scope.site_id))
        refs = SiteTemplateReferenceProjector().project(data, scope.site_id, scope.org_id)
        LOGGER.debug("Checked the site template assignments.")
        return (organization, site), refs

    @staticmethod
    def translate(original: dict[str, object], request: SwitchRequest, preview: LabPreview) -> str:
        """Use the operator preview rules to build the exact body for one template."""
        LOGGER.info("Translating the assigned %s template.", request.family)
        translated = {**Record.settings(original), "name": request.name}
        document = json.dumps({"templates": {request.collection: [translated]}}, allow_nan=False)
        result = json.loads(preview.with_routing(document).routing)["templates"][request.collection][0]
        body = json.dumps(result, sort_keys=True, allow_nan=False)
        LOGGER.debug("Translated one %s template.", request.family)
        return body

    def targets(self, request: SwitchScope) -> tuple[tuple[str, str], ...]:
        """Refuse partial pages instead of assuming a name on another page is free."""
        scope = request.destination
        self.grants.current(admin_msp=request.msp)
        LOGGER.info("Checking destination %s template names and identifiers.", request.family)
        response = (
            listOrgNetworkTemplates(self.session, scope.org_id, limit=1000, page=1)
            if request.family == "switch"
            else listOrgGatewayTemplates(self.session, scope.org_id, limit=1000, page=1)
        )
        identifiers = DerivedTemplateDiscovery.validate_response(response, scope.site_id, scope.org_id)
        if not DerivedTemplatePage.has_metadata(response.headers) or len(identifiers) > 1000:
            raise ValueError("The destination template list lacks complete page evidence.")
        names = (Record.name(item.get("name")) for item in response.data)
        rows = tuple(sorted(zip(identifiers, names, strict=True)))
        LOGGER.debug("Checked %d destination templates.", len(rows))
        return rows

    def observe(self, request: SwitchScope, fingerprint: str) -> str:
        """Compare a unique destination record without treating a match as proof of creation."""
        key = TemplateNames.key(request.name)
        matches = [(identifier, name) for identifier, name in self.targets(request) if TemplateNames.key(name) == key]
        if not matches:
            return "absent"
        if len(matches) != 1:
            return "unavailable"
        identifier, name = matches[0]
        self.grants.current(admin_msp=request.msp)
        detail = Record.template(self.session, request.destination, identifier, switch=request.family == "switch")
        if detail.get("name") != name:
            return "unavailable"
        settings = json.dumps(Record.settings(detail), sort_keys=True, allow_nan=False)
        return "matching" if hashlib.sha256(settings.encode()).hexdigest() == fingerprint else "different"

    def lab_sites(
        self, request: SwitchRequest | ProfileRequest | BuildRequest
    ) -> tuple[tuple[str, str], LabAssignments]:
        """Capture both direct references from each authorized lab site page."""
        switches = DirectAssignments("networktemplate_id")
        gateways = DirectAssignments("gatewaytemplate_id")
        labels, selected = self.site(request.msp, request.destination, switches, gateways)
        self.grants.current(admin_msp=request.msp)
        switches.selected(selected)
        gateways.selected(selected)
        listed = frozenset(switches.entries.items()).union(gateways.entries.items())
        return labels, LabAssignments(selected, listed)

    def lab_evidence(
        self, request: SwitchRequest | ProfileRequest | BuildRequest, assignment: LabAssignments
    ) -> LabEvidence:
        """Require administrator access for site and organization topology reads."""
        scope = request.destination
        reads = ScopeReads(self.session, self.grants)

        def verify() -> VerifiedSite:
            """Verify the site and administrator independently of the previous inventory."""
            site = reads.verify_site(request.msp, scope.org_id, scope.site_id)
            self.grants.current(admin_msp=request.msp)
            return site

        def refresh() -> SiteTemplateReferences:
            """A read-only grant cannot authorize staging even if both assignments still match."""
            current = self.lab_sites(request)[1]
            if current != assignment:
                raise AccessDenied
            return current.selected

        networks = LabNetworks.read(self.session, self.grants, request)
        templates, gateways = LabTemplates.pair(self.session, scope, assignment.selected, refresh)
        fabric = FabricPools.laboratory(self.session, verify)
        management = reads.management((request.msp, scope.org_id, scope.site_id), admin=True)
        refresh()  # Detect changes during the topology and management reads.
        prefixes = fabric.protected_prefixes().union(
            networks.exclusions, templates.prefixes, gateways.prefixes, management
        )
        exclusions = LabNetworks.exclusions_for(request.allocation, prefixes)
        return LabEvidence(
            networks.evidence, templates.evidence, gateways.evidence, (fabric.details, management), exclusions
        )

    def collect(
        self,
        source: SourceTemplate,
        require_free: Callable[[SwitchRequest], None],
        peer: SourceTemplate | tuple[str, ...] = (),
    ) -> Snapshot:
        """Repeat the same reads for operator review and for the final preflight."""
        request = source.request
        destination, assignment = self._review_target(request, require_free)
        inputs, peer_prefixes = source.allocation(peer)
        lab = self.lab_evidence(request, assignment)
        preview = LabNetworks.preview(inputs, lab.exclusions)
        review, bindings = self._review(source, destination, preview, lab)
        inventory = self.targets(request)
        assignment.require_membership(request.family, inventory)
        lab.require_membership(request.family, inventory)
        TemplateChecks.destination(request.family, request.name, inventory)
        return Snapshot(review, source.snapshot(), inventory, assignment, lab, peer_prefixes, bindings)

    def _review(
        self, source: SourceTemplate, destination: tuple[str, str], preview: LabPreview, lab: LabEvidence
    ) -> tuple[SwitchReview, PolicyBindings]:
        """Only the separate selected application decision can include external dependencies."""
        request = source.request
        common = (request, source.source, destination, source.origin(), preview.prefixes)
        if isinstance(request, PolicyRequest):
            settings = Record.settings(source.original)
            bindings = PolicyBindings.read(self, request, settings)
            body, services = bindings.translate(settings, request, preview)
            bindings.lab.submission(body)  # Verify exact lab definitions before releasing the review.
            return PolicyReview(*common, body, lab.exclusions, services, bindings.source.names), bindings
        body = self.translate(source.original, request, preview)
        return SwitchReview(*common, body, lab.exclusions), PolicyBindings(())

    def _review_target(
        self, request: SwitchRequest, require_free: Callable[[SwitchRequest], None]
    ) -> tuple[tuple[str, str], LabAssignments]:
        """Check authority and prior submissions before releasing a source diagnostic."""
        target = self.lab_sites(request)
        require_free(request)
        return target

    def verify_comparison(self, request: SwitchRequest | ProfileRequest) -> dict[str, dict[str, object]]:
        """Repeat only fixed source reads before the final destination checks."""
        evidence = request.allocation.evidence
        if evidence is None:
            return {}
        scope = (request.msp, request.source.org_id, request.source.site_id)
        reads = ScopeReads(self.session, self.grants)
        LOGGER.info("Checking source devices, networks, EVPN, and selected routing before creation.")
        fabric = "fabric_interfaces" if evidence.switches else "fabric_plan"
        checks = (
            (CampusRequest("devices", scope), evidence.devices, reads.devices),
            (CampusRequest("networks", scope), evidence.networks, reads.networks),
            (CampusRequest(fabric, scope, switches=evidence.switches), evidence.fabric_plan, reads.devices),
        )
        verified = {}
        for command, expected, read in checks:
            verified[command.name] = read(command)
            if SourceEvidence.fingerprint(verified[command.name]) != expected:
                raise ValueError("The source comparison changed.")
        if isinstance(request, (PolicyRequest, PolicyPairRequest)):
            request.check_devices(verified["devices"].get("rows"))
        pair = evidence.router_plan
        if pair is not None:
            routers = CampusRequest("router_plan", (*scope, pair.first, pair.second))
            verified["router_plan"] = reads.routers(routers)
            if SourceEvidence.fingerprint(verified["router_plan"]) != pair.fingerprint:
                raise ValueError("The selected source routing changed.")
        LOGGER.debug("Checked %d source projections.", len(checks) + int(pair is not None))
        return verified

    def source(self, request: SwitchRequest) -> SourceTemplate:
        """Do not flatten unresolved inheritance or trust a stale assignment."""
        SourceTemplate.validate_inputs(request.allocation)
        scope = request.source
        switch = request.family == "switch"
        field = "networktemplate_id" if switch else "gatewaytemplate_id"
        initial, final = DirectAssignments(field), DirectAssignments(field)
        source, references = self.site(request.msp, scope, initial)
        assignment = initial.verify(references)
        identifier, data, projection = self._derived(request, assignment)
        if self.site(request.msp, scope, final) != (source, references) or initial != final:
            raise AccessDenied
        if assignment.state == "null":
            LabTemplates.verify_source(self.session, scope, assignment, data)
            confirmed = DirectAssignments(field)
            if self.site(request.msp, scope, confirmed) != (source, references) or initial != confirmed:
                raise AccessDenied
        template = identifier, Record.name(data.get("name"))
        return SourceTemplate(request, source, template, data, projection, frozenset(initial.entries.items()))

    def _derived(self, request: SwitchRequest, assignment: SiteTemplateReference) -> tuple[str, dict[str, object], str]:
        """Check the selected derived settings between two independent source assignment reads."""
        scope = request.source
        switch = request.family == "switch"
        LOGGER.info("Checking the derived %s template against the site assignment.", request.family)
        response = (
            listSiteNetworkTemplatesDerived(self.session, scope.site_id)
            if switch
            else listSiteGatewayTemplatesDerived(self.session, scope.site_id)
        )
        identifiers = DerivedTemplateDiscovery.validate_response(response, scope.site_id, scope.org_id)
        identifier = assignment.resolve(identifiers)
        data = Record.template(self.session, scope, CampusRequest.identifier(identifier), switch=switch)
        if not switch and data.get("type") != "standalone":
            raise ValueError("Select a standalone gateway template.")
        projection = Record.check_derived(response.data[0], Record.settings(data), complete=assignment.state == "null")
        LOGGER.debug("Verified one derived %s template and its settings.", request.family)
        return identifier, data, projection
