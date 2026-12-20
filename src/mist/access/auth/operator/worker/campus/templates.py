"""Compare explicit site references with derived template IDs inside the private worker."""

import logging
from collections.abc import Callable
from dataclasses import dataclass

from mistapi import APISession
from mistapi.api.v1.sites.gatewaytemplates import listSiteGatewayTemplatesDerived
from mistapi.api.v1.sites.networktemplates import listSiteNetworkTemplatesDerived
from mistapi.api.v1.sites.sites import getSiteInfo
from mistapi.api.v1.sites.sitetemplates import listSiteSiteTemplatesDerived

from src.interfaces.campus_clone.discovery.site.derived_templates import (
    DerivedTemplateDiscovery,
    DerivedTemplateInventory,
)
from src.interfaces.campus_clone.discovery.site.template_references import (
    SiteTemplateReferenceProjector,
    SiteTemplateReferences,
)
from src.mist.access.auth.operator.worker.campus.schema import AccessDenied, CampusRequest, CampusRows

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, repr=False)
class TemplateEvidence:
    """Distinguish an empty list from a family that has no verified discovery path."""

    explicit: SiteTemplateReferences
    derived: DerivedTemplateInventory

    def reply(self) -> dict[str, object]:
        """Never present the observed lists as complete or as permission to attach a template."""
        families = {
            "gatewaytemplate_id": list(self.derived.gateway_template_ids),
            "networktemplate_id": list(self.derived.network_template_ids),
            "routertemplate_id": None,  # The router field is not an alias for a gateway template.
            "sitetemplate_id": list(self.derived.site_template_ids),
        }
        if sum(len(ids) for ids in families.values() if ids is not None) > 2000:
            raise ValueError("Too many derived template records.")
        rows = [
            {
                "field": item.field_name,
                "state": item.state,
                "id": item.template_id,
                "derived_ids": families[item.field_name],
            }
            for item in self.explicit.references
        ]
        return CampusRows.bounded({"ok": True, "complete": False, "rows": rows})


@dataclass(frozen=True, repr=False)
class TemplateReads:
    """Repeat the scope check before each derived GET and before releasing its result."""

    session: APISession
    sites: Callable[[str, str], CampusRows]

    def read(self, request: CampusRequest) -> TemplateEvidence:
        """Discard all three lists if an assignment or parent grant changes."""
        msp, organization, site = request.scope
        initial = self._references(msp, organization, site)

        def checked(key: str) -> str:
            """Recheck ownership without relying on the first site response."""
            if key != site or self._references(msp, organization, site) != initial:
                raise AccessDenied
            return key

        discovery = DerivedTemplateDiscovery(
            lambda key: listSiteGatewayTemplatesDerived(self.session, key),
            lambda key: listSiteNetworkTemplatesDerived(self.session, checked(key)),
            lambda key: listSiteSiteTemplatesDerived(self.session, checked(key)),
        )
        inventory = discovery.read(site, organization)
        checked(site)
        return TemplateEvidence(initial, inventory)

    def _references(self, msp: str, organization: str, site: str) -> SiteTemplateReferences:
        """Require both a current site list entry and matching site detail identifiers."""
        if site not in dict(self.sites(msp, organization).entries):
            raise AccessDenied
        LOGGER.info("Reading the selected site template assignments.")
        detail = getSiteInfo(self.session, site)
        if detail.status_code != 200 or detail.proxy_error is not False or detail.next:
            raise AccessDenied
        refs = SiteTemplateReferenceProjector().project(detail.data, site, organization)
        LOGGER.debug("Checked %d site template fields.", len(refs.references))
        return refs
