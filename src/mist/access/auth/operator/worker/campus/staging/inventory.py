"""Collect only the evidence needed to copy a single unattached switch template."""

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from ipaddress import ip_network

from mistapi import APISession
from mistapi.api.v1.orgs.networks import listOrgNetworks
from mistapi.api.v1.orgs.networktemplates import getOrgNetworkTemplate, listOrgNetworkTemplates
from mistapi.api.v1.sites.networktemplates import listSiteNetworkTemplatesDerived
from mistapi.api.v1.sites.sites import getSiteInfo

from src.interfaces.campus_clone.discovery.evpn.site import SiteFabric
from src.interfaces.campus_clone.discovery.inventory_pages.resources.network import NetworkInventory
from src.interfaces.campus_clone.discovery.site.derived_templates import DerivedTemplateDiscovery, DerivedTemplatePage
from src.interfaces.campus_clone.discovery.site.site_list.rules.paging.headers import HeaderRules
from src.interfaces.campus_clone.discovery.site.site_ownership import VerifiedSite
from src.interfaces.campus_clone.discovery.site.template_references import (
    SiteTemplateReference,
    SiteTemplateReferenceProjector,
)
from src.interfaces.campus_clone.domain.selection import SiteScope
from src.interfaces.campus_clone.planning.addressing.placement.preview import LabPreview
from src.interfaces.campus_clone.planning.composition.names import TemplateNames
from src.interfaces.campus_clone.planning.composition.templates import TemplateFields
from src.interfaces.campus_clone.planning.routing.network import NetworkFields
from src.interfaces.campus_clone.planning.routing.network_source import NetworkSourceProjector
from src.interfaces.campus_clone.planning.routing.schema import NetworkReferenceNames
from src.mist.access.auth.operator.worker.campus.composition import ScopeReads
from src.mist.access.auth.operator.worker.campus.grants import OperatorGrants
from src.mist.access.auth.operator.worker.campus.schema import AccessDenied, CampusRequest
from src.mist.access.auth.operator.worker.campus.staging.schema import (
    Allocation,
    LabEvidence,
    Snapshot,
    SwitchRequest,
    SwitchReview,
)

LOGGER = logging.getLogger(__name__)


class Record:
    """Refuse ambiguous, foreign, or unsuccessful SDK responses."""

    @staticmethod
    def detail(response: object) -> dict[str, object]:
        """Require a single successful object with no continuation."""
        if getattr(response, "status_code", None) != 200 or getattr(response, "proxy_error", None) is not False:
            raise ValueError("The template operation did not return a verified response.")
        data = getattr(response, "data", None)
        if not isinstance(data, dict) or "error" in data or getattr(response, "next", None):
            raise ValueError("The template operation returned an invalid record.")
        return data

    @staticmethod
    def name(value: object) -> str:
        """Do not display an unnamed organization, site, or template for confirmation."""
        if not isinstance(value, str) or not NetworkReferenceNames.label(value):
            raise ValueError("A campus name is missing or invalid.")
        return value

    @staticmethod
    def settings(data: dict[str, object]) -> dict[str, object]:
        """Remove only server identity and timestamps. The planner must check every other field."""
        metadata = {"id", "org_id", "created_time", "modified_time"}
        return {key: value for key, value in data.items() if key not in metadata}

    @classmethod
    def check_derived(cls, derived: dict[str, object], settings: dict[str, object]) -> str:
        """Accept a partial projection only if each supplied setting matches the organization record."""
        supplied = cls.settings(derived)
        supplied.pop("site_id", None)  # The derived reader already checked the site owner.
        expected = json.dumps(settings, sort_keys=True, allow_nan=False)
        if json.dumps({**settings, **supplied}, sort_keys=True, allow_nan=False) != expected:
            raise ValueError("The derived switch template differs from its organization record.")
        return json.dumps(supplied, sort_keys=True, allow_nan=False)

    @classmethod
    def translate(cls, original: dict[str, object], name: str, preview: LabPreview) -> str:
        """Use the operator preview rules to build the exact body for one template."""
        LOGGER.info("Translating the assigned switch template.")
        translated = {**cls.settings(original), "name": name}
        document = json.dumps({"templates": {"network_templates": [translated]}}, allow_nan=False)
        result = json.loads(preview.with_routing(document).routing)["templates"]["network_templates"][0]
        body = json.dumps(result, sort_keys=True, allow_nan=False)
        LOGGER.debug("Translated one switch template.")
        return body


@dataclass(frozen=True, repr=False)
class LabNetworks:
    """Bind the supported organization settings to the review without exporting the inventory."""

    evidence: tuple[tuple[str, str], ...]
    exclusions: tuple[str, ...]

    @classmethod
    def read(cls, session: APISession, grants: OperatorGrants, request: SwitchRequest) -> LabNetworks:
        """Authorize each page independently and never follow a supplied continuation URL."""
        scope = request.destination

        def page(org: str, size: int, number: int) -> object:
            """Require the original MSP administrator grant and membership on every page."""
            grants.current(admin_msp=request.msp)
            if org != scope.org_id or org not in dict(ScopeReads(session, grants).organizations(request.msp).entries):
                raise AccessDenied
            response = listOrgNetworks(session, org, limit=size, page=number)
            if getattr(response, "proxy_error", None) is not False:
                raise ValueError("Cannot verify the destination network response.")
            return response

        projector = NetworkSourceProjector(NetworkFields.validate)
        reader = NetworkInventory(page, projector.project, HeaderRules.read_metadata)
        result = reader.discover(scope.org_id, page_size=1000, max_pages=2, max_networks=2000)
        if result.blocked_network_ids:
            raise ValueError("The lab has unsupported network settings.")
        records = {item.resource_id: item.configuration() for item in result.networks}
        evidence = tuple(sorted((key, json.dumps(value, sort_keys=True)) for key, value in records.items()))
        return cls(evidence, cls.overlaps(request.allocation, tuple(records.values())))

    @staticmethod
    def overlaps(allocation: Allocation, records: tuple[dict[str, object], ...]) -> tuple[str, ...]:
        """Exclude only canonical subnets that can intersect this allocation."""
        pool = ip_network(allocation.pool.strip())
        field = "subnet" if pool.version == 4 else "subnet6"
        subnets = {str(NetworkFields.network(record[field], pool.version)) for record in records if field in record}
        return LabNetworks.exclusions_for(allocation, subnets)

    @staticmethod
    def exclusions_for(allocation: Allocation, prefixes: set[str]) -> tuple[str, ...]:
        """Keep only additional exclusions for the selected address family and lab pool."""
        pool = ip_network(allocation.pool.strip())
        protected = {item.strip() for item in allocation.protected.split(",")}
        subnets = (ip_network(prefix) for prefix in prefixes - protected)
        return tuple(sorted(str(net) for net in subnets if net.version == pool.version and net.overlaps(pool)))

    @staticmethod
    def preview(allocation: Allocation, exclusions: tuple[str, ...] = ()) -> LabPreview:
        """Keep the operator exclusions and refuse a combined list above the planner bound."""
        protected = ",".join((allocation.protected, *exclusions))
        return LabPreview.build(allocation.sources, allocation.pool, protected, "")


@dataclass(frozen=True, repr=False)
class LabTemplates:
    """Keep the identity and settings of each lab switch template inside the worker."""

    evidence: tuple[tuple[str, str, str], ...]
    exclusions: tuple[str, ...]

    @staticmethod
    def settings(derived: dict[str, object], detail: dict[str, object]) -> dict[str, object]:
        """Accept only network settings whose address use the lab planner can verify."""
        settings = Record.settings(detail)
        if set(settings) != {"name", "networks"}:
            raise ValueError("The lab switch template has unsupported settings.")
        TemplateFields.validate(settings, switch=True)
        Record.check_derived(derived, settings)
        return settings


@dataclass(frozen=True, repr=False)
class Inventory:
    """Read the selected MSP and validate both site owners before using their resources."""

    session: APISession
    grants: OperatorGrants

    def site(self, msp: str, scope: SiteScope) -> tuple[tuple[str, str], SiteTemplateReference]:
        """Require both list membership and a matching site detail."""
        reads = ScopeReads(self.session, self.grants)
        organization = Record.name(dict(reads.organizations(msp).entries).get(scope.org_id))
        site = Record.name(dict(reads.sites(msp, scope.org_id).entries).get(scope.site_id))
        LOGGER.info("Checking the site owner and switch template assignment.")
        data = Record.detail(getSiteInfo(self.session, scope.site_id))
        refs = SiteTemplateReferenceProjector().project(data, scope.site_id, scope.org_id)
        assigned = next(item for item in refs.references if item.field_name == "networktemplate_id")
        LOGGER.debug("Checked the switch template assignment.")
        return (organization, site), assigned

    def template(self, scope: SiteScope, identifier: str) -> dict[str, object]:
        """Bind the returned template to the requested organization and identifier."""
        LOGGER.info("Reading the selected switch template.")
        data = Record.detail(getOrgNetworkTemplate(self.session, scope.org_id, identifier))
        if data.get("org_id") != scope.org_id or data.get("id") != identifier:
            raise AccessDenied
        LOGGER.debug("Verified the switch template owner and identifier.")
        return data

    def targets(self, request: SwitchRequest) -> tuple[tuple[str, str], ...]:
        """Refuse partial pages instead of assuming a name on another page is free."""
        scope = request.destination
        self.grants.current(admin_msp=request.msp)
        LOGGER.info("Checking destination switch template names and identifiers.")
        response = listOrgNetworkTemplates(self.session, scope.org_id, limit=1000, page=1)
        identifiers = DerivedTemplateDiscovery.validate_response(response, scope.site_id, scope.org_id)
        if not DerivedTemplatePage.has_metadata(response.headers) or len(identifiers) > 1000:
            raise ValueError("The destination template list lacks complete page evidence.")
        names = (Record.name(item.get("name")) for item in response.data)
        rows = tuple(sorted(zip(identifiers, names, strict=True)))
        LOGGER.debug("Checked %d destination templates.", len(rows))
        return rows

    def lab_templates(self, request: SwitchRequest, assignment: SiteTemplateReference) -> LabTemplates:
        """Protect all derived switch networks without selecting an inheritance order."""
        scope = request.destination
        self.grants.current(admin_msp=request.msp)
        LOGGER.info("Checking the destination switch template assignments.")
        response = listSiteNetworkTemplatesDerived(self.session, scope.site_id)
        identifiers = DerivedTemplateDiscovery.validate_response(response, scope.site_id, scope.org_id)
        if len(identifiers) > 5 or (assignment.template_id and assignment.template_id not in identifiers):
            raise ValueError("Cannot verify all destination switch templates.")
        evidence = []
        exclusions: set[str] = set()
        for key, row in zip(identifiers, response.data, strict=True):
            self.grants.current(admin_msp=request.msp)
            if self.site(request.msp, scope)[1] != assignment:
                raise AccessDenied
            settings = LabTemplates.settings(row, self.template(scope, key))
            networks = tuple(NetworkFields.validate(item) for item in TemplateFields.networks(settings, switch=True))
            exclusions.update(LabNetworks.overlaps(request.allocation, networks))
            evidence.append((key, Record.name(settings["name"]), json.dumps(settings, sort_keys=True, allow_nan=False)))
        if self.site(request.msp, scope)[1] != assignment:
            raise AccessDenied
        LOGGER.debug("Checked %d destination switch templates.", len(evidence))
        return LabTemplates(tuple(evidence), tuple(sorted(exclusions)))

    def lab_evidence(self, request: SwitchRequest, assignment: SiteTemplateReference) -> LabEvidence:
        """Require administrator access before each site topology request and after the final response."""
        scope = request.destination
        reads = ScopeReads(self.session, self.grants)

        def verify() -> VerifiedSite:
            """Verify the site and administrator independently of the previous inventory."""
            site = reads.verify_site(request.msp, scope.org_id, scope.site_id)
            self.grants.current(admin_msp=request.msp)
            return site

        networks = LabNetworks.read(self.session, self.grants, request)
        templates = self.lab_templates(request, assignment)
        fabric = SiteFabric.read(self.session, verify, require_paging=True)
        prefixes = fabric.protected_prefixes().union(networks.exclusions, templates.exclusions)
        exclusions = LabNetworks.exclusions_for(request.allocation, prefixes)
        return LabEvidence(networks.evidence, templates.evidence, fabric.details, exclusions)

    def collect(self, request: SwitchRequest, require_free: Callable[[SwitchRequest], None]) -> Snapshot:
        """Repeat the same reads for operator review and for the final preflight."""
        LabNetworks.preview(request.allocation)  # Reject invalid inputs before the first cloud request.
        source, template, original, projection = self._source(request)
        destination, assignment = self.site(request.msp, request.destination)
        self.grants.current(admin_msp=request.msp)
        require_free(request)  # An ambiguous inventory must not hide an unresolved submission.
        lab = self.lab_evidence(request, assignment)
        preview = LabNetworks.preview(request.allocation, lab.exclusions)
        body = Record.translate(original, request.name, preview)
        inventory = self.targets(request)
        lab.require_membership(inventory)
        TemplateNames.require_free("switch", (request.name,), [name for _, name in inventory])
        return Snapshot(
            SwitchReview(request, source, destination, template, preview.prefixes, body, lab.exclusions),
            json.dumps(original, sort_keys=True, allow_nan=False),
            projection,
            inventory,
            assignment,
            lab,
        )

    def _source(self, request: SwitchRequest) -> tuple[tuple[str, str], tuple[str, str], dict[str, object], str]:
        """Do not flatten unresolved inheritance or trust a stale assignment."""
        scope = request.source
        source, reference = self.site(request.msp, scope)
        identifier = reference.template_id
        if identifier is None:
            raise ValueError("Select a site with a directly assigned switch template.")
        LOGGER.info("Checking the derived switch template against the site assignment.")
        response = listSiteNetworkTemplatesDerived(self.session, scope.site_id)
        if DerivedTemplateDiscovery.validate_response(response, scope.site_id, scope.org_id) != (identifier,):
            raise ValueError("The source has unresolved switch template dependencies.")
        data = self.template(scope, CampusRequest.identifier(identifier))
        projection = Record.check_derived(response.data[0], Record.settings(data))
        if self.site(request.msp, scope)[1].template_id != identifier:
            raise AccessDenied
        LOGGER.debug("Verified one derived switch template and its settings.")
        return source, (identifier, Record.name(data.get("name"))), data, projection
