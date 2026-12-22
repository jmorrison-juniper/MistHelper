"""Connect the read-only network inventory to the Mist SDK."""

from __future__ import annotations

from collections.abc import Callable

from mistapi import APISession
from mistapi.api.v1.orgs import networks as network_api

from src.interfaces.campus_clone.discovery.inventory_pages.resources.network import NetworkInventory
from src.interfaces.campus_clone.discovery.site.site_list.rules.paging.headers import HeaderRules
from src.interfaces.campus_clone.planning.routing.network import NetworkFields
from src.interfaces.campus_clone.planning.routing.network_source import NetworkSourceProjector


class NetworkInventoryComposition:
    """Build a bounded network reader without authorizing destination writes."""

    def __init__(self, session: APISession) -> None:
        """Store the caller's authenticated session for network reads."""
        self._session = session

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
