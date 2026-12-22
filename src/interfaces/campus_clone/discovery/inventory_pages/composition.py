"""Connect read-only organization inventories to the Mist SDK."""

from __future__ import annotations

import logging
from collections.abc import Callable

from mistapi import APISession
from mistapi.api.v1.orgs import networks as network_api
from mistapi.api.v1.orgs.services import listOrgServices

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
        """Refuse a partial list because another page could contain a conflicting name."""
        LOGGER.info("Reading the source services for %d gateway references.", len(names))
        response = listOrgServices(self._session, scope.org_id, limit=1000, page=1)
        identifiers = DerivedTemplateDiscovery.validate_response(response, scope.site_id, scope.org_id)
        if not DerivedTemplatePage.has_metadata(response.headers) or len(identifiers) > 1000:
            raise ValueError("The source service list lacks complete page evidence.")
        records = self._select(response.data, names)
        LOGGER.debug("Selected %d services from %d source records.", len(records), len(identifiers))
        return records

    @staticmethod
    def _select(rows: list[dict[str, object]], names: tuple[str, ...]) -> list[dict[str, object]]:
        """Require exact spelling and reject a second normalized match."""
        required = {TemplateNames.key(name) for name in names}
        selected: dict[str, dict[str, object]] = {}
        for row in rows:
            name = row.get("name")
            if not isinstance(name, str) or not NetworkReferenceNames.label(name):
                raise ValueError("A source service has an invalid name.")
            if TemplateNames.key(name) not in required:
                continue
            if name not in names or name in selected:
                raise ValueError("A gateway service name is ambiguous.")
            selected[name] = row
        if len(selected) != len(names):
            raise ValueError("A gateway service is missing.")
        return [selected[name] for name in names]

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
