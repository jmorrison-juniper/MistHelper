"""Connect read-only organization inventories to the Mist SDK."""

from __future__ import annotations

import logging
from collections.abc import Callable

from mistapi import APISession
from mistapi.api.v1.orgs import networks as network_api
from mistapi.api.v1.orgs.services import listOrgServices
from mistapi.api.v1.sites.services import listSiteServicesDerived

from src.interfaces.campus_clone.discovery.inventory_pages.resources.network import NetworkInventory
from src.interfaces.campus_clone.discovery.site.derived_templates import DerivedTemplateDiscovery, DerivedTemplatePage
from src.interfaces.campus_clone.discovery.site.site_list.rules.paging.headers import HeaderRules
from src.interfaces.campus_clone.domain.selection import SiteScope
from src.interfaces.campus_clone.planning.composition.names import TemplateNames
from src.interfaces.campus_clone.planning.routing.network import NetworkFields
from src.interfaces.campus_clone.planning.routing.network_source import NetworkSourceProjector
from src.interfaces.campus_clone.planning.routing.schema import NetworkReferenceNames

LOGGER = logging.getLogger(__name__)


class NetworkInventoryComposition:
    """Build bounded network and service readers without authorizing destination writes."""

    def __init__(self, session: APISession) -> None:
        """Store the caller's authenticated session for network reads."""
        self._session = session

    def services(self, scope: SiteScope, names: tuple[str, ...]) -> list[dict[str, object]]:
        """Require a single exact definition for each referenced source match."""
        index = self.service_index(scope, names)
        records: list[dict[str, object]] = []
        for name in names:
            matches = index[TemplateNames.key(name)]
            if len(matches) != 1 or matches[0]["name"] != name:
                raise ValueError("A gateway service is missing or ambiguous.")
            records.append(matches[0])
        return records

    def service_index(self, scope: SiteScope, names: tuple[str, ...]) -> dict[str, list[dict[str, object]]]:
        """Refuse a partial list because another page could contain a conflicting name."""
        LOGGER.info("Reading organization services for %d gateway references.", len(names))
        response = listOrgServices(self._session, scope.org_id, limit=1000, page=1)
        identifiers = DerivedTemplateDiscovery.validate_response(response, scope.site_id, scope.org_id)
        if not DerivedTemplatePage.has_metadata(response.headers) or len(identifiers) > 1000:
            raise ValueError("The organization service list lacks complete page evidence.")
        LOGGER.debug("Read %d organization service records.", len(identifiers))
        return self._index(response.data, names)

    def derived_services(self, scope: SiteScope, names: tuple[str, ...]) -> dict[str, list[dict[str, object]]]:
        """Check the selected site's resolved services independently of the organization list."""
        LOGGER.info("Checking derived services for %d gateway references.", len(names))
        response = listSiteServicesDerived(self._session, scope.site_id, resolve=True)
        identifiers = DerivedTemplateDiscovery.validate_response(response, scope.site_id, scope.org_id)
        LOGGER.debug("Read %d derived service records.", len(identifiers))
        return self._index(response.data, names)

    @staticmethod
    def _index(rows: list[dict[str, object]], names: tuple[str, ...]) -> dict[str, list[dict[str, object]]]:
        """Keep spelling collisions visible in both independent inventories."""
        index: dict[str, list[dict[str, object]]] = {TemplateNames.key(name): [] for name in names}
        for row in rows:
            name = row.get("name")
            if not isinstance(name, str) or not NetworkReferenceNames.label(name):
                raise ValueError("An organization service has an invalid name.")
            key = TemplateNames.key(name)
            if key in index:
                index[key].append(row)
        LOGGER.debug("Checked %d service names in %d records.", len(index), len(rows))
        return index

    def discovery(self, authorize: Callable[[str], None] | None = None) -> NetworkInventory:
        """Connect the SDK GET, source projector, and paging validator."""

        def read_page(org_id: str, page_size: int, page: int) -> object:
            """Repeat the caller's scope check before each GET, including later pages."""
            if authorize is not None:
                authorize(org_id)
            response = network_api.listOrgNetworks(self._session, org_id, limit=page_size, page=page)
            if getattr(response, "proxy_error", None) is not False:
                raise ValueError("Cannot verify the network response.")
            return response

        projector = NetworkSourceProjector(NetworkFields.validate)
        return NetworkInventory(read_page, projector.project, HeaderRules.read_metadata)
