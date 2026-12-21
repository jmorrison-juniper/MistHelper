"""Collect only the evidence needed to copy a single unattached switch template."""

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass

from mistapi import APISession
from mistapi.api.v1.orgs.networktemplates import getOrgNetworkTemplate, listOrgNetworkTemplates
from mistapi.api.v1.sites.networktemplates import listSiteNetworkTemplatesDerived
from mistapi.api.v1.sites.sites import getSiteInfo

from src.interfaces.campus_clone.discovery.site.derived_templates import DerivedTemplateDiscovery, DerivedTemplatePage
from src.interfaces.campus_clone.discovery.site.template_references import (
    SiteTemplateReference,
    SiteTemplateReferenceProjector,
)
from src.interfaces.campus_clone.domain.selection import SiteScope
from src.interfaces.campus_clone.planning.addressing.placement.preview import LabPreview
from src.interfaces.campus_clone.planning.composition.names import TemplateNames
from src.interfaces.campus_clone.planning.routing.schema import NetworkReferenceNames
from src.mist.access.auth.operator.worker.campus.composition import ScopeReads
from src.mist.access.auth.operator.worker.campus.grants import OperatorGrants
from src.mist.access.auth.operator.worker.campus.schema import AccessDenied, CampusRequest
from src.mist.access.auth.operator.worker.campus.staging.schema import Snapshot, SwitchRequest, SwitchReview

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

    def collect(self, request: SwitchRequest, require_free: Callable[[SwitchRequest], None]) -> Snapshot:
        """Repeat the same reads for operator review and for the final preflight."""
        allocation = request.allocation
        preview = LabPreview.build(allocation.sources, allocation.pool, allocation.protected, "")
        source, reference = self.site(request.msp, request.source)
        identifier = reference.template_id
        if identifier is None:
            raise ValueError("Select a site with a directly assigned switch template.")
        original = self._source(request, identifier)
        body = Record.translate(original, request.name, preview)
        destination, assignment = self.site(request.msp, request.destination)
        self.grants.current(admin_msp=request.msp)
        require_free(request)  # An ambiguous inventory must not hide an unresolved submission.
        inventory = self.targets(request)
        TemplateNames.require_free("switch", (request.name,), [name for _, name in inventory])
        template = (identifier, Record.name(original.get("name")))
        review = SwitchReview(request, source, destination, template, preview.prefixes, body)
        return Snapshot(review, json.dumps(original, sort_keys=True, allow_nan=False), inventory, assignment)

    def _source(self, request: SwitchRequest, identifier: str) -> dict[str, object]:
        """Do not flatten unresolved inheritance or trust a stale assignment."""
        scope = request.source
        LOGGER.info("Checking the derived switch template against the site assignment.")
        response = listSiteNetworkTemplatesDerived(self.session, scope.site_id)
        if DerivedTemplateDiscovery.validate_response(response, scope.site_id, scope.org_id) != (identifier,):
            raise ValueError("The source has unresolved switch template dependencies.")
        LOGGER.debug("Verified one derived switch template.")
        data = self.template(scope, CampusRequest.identifier(identifier))
        if self.site(request.msp, scope)[1].template_id != identifier:
            raise AccessDenied
        return data
