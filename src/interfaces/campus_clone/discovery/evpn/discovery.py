"""Discover EVPN topologies of one organization with bounded, read-only requests.

The module calls three read functions that the caller injects, and each one is a GET. The list
function sends GET /api/v1/orgs/{org_id}/evpn_topologies with the `for_site`, `limit`, and `page`
query parameters. The organization detail function sends GET
/api/v1/orgs/{org_id}/evpn_topologies/{evpn_topology_id}, and the site detail function sends GET
/api/v1/sites/{site_id}/evpn_topologies/{evpn_topology_id}. A detail read routes by the scope of its
topology: a site-scoped topology uses only the site function, and an organization-scoped topology
uses only the organization function. A failed read never falls back to the other function. The
module never calls a write function, and it never follows a `next` value that the server supplies.

The module imports no validator. The caller injects each validation function, so the response
checks stay in their own module. Request and scope inputs are checked by the schemas in the
`schemas` package before any call runs. A site-scoped read needs injected ownership evidence.

The list endpoint documents no paging total, so the module ends the list only when a page holds
fewer entries than the requested page size. A list that does not end within the page bound raises
`EvpnDiscoveryError`. The module never truncates a result.

A successful result proves only that the listed pages returned HTTP 200 with valid bodies. It never
claims a complete inventory, a consistent snapshot, write authorization, or permission for a
destination change. Each result lists those limits in `not_proven`.
"""

from __future__ import annotations

import logging  # Record each discovery step for operators
from collections.abc import Callable  # Describe the injected read and validation functions
from typing import Final

import requests  # Transport error types that the Mist SDK raises when a request fails
from mistapi import APISession  # Session type that the Mist SDK read functions accept

from .schemas.checks.bounds import EvpnDiscoveryBounds
from .schemas.foundation.errors import EvpnDiscoveryError
from .schemas.interfaces import (
    DetailValidation,
    EvpnGetFunction,
    EvpnListFunction,
    EvpnSiteGetFunction,
    ListPageValidation,
)
from .schemas.records.inputs import EvpnDetailRequest, EvpnListRequest
from .schemas.records.scope import EvpnSiteOwnership, EvpnTopologyScope
from .schemas.records.topology import EvpnListResult, EvpnTopologyDetail, EvpnTopologySummary

LOGGER = logging.getLogger(__name__)  # Module logger for discovery progress
DEFAULT_BOUNDS: Final = EvpnDiscoveryBounds()  # Shared immutable default so no call sits in an argument default


class EvpnTopologyDiscovery:
    """Run bounded, read-only EVPN topology reads for one organization and validate every response."""

    def __init__(
        self,
        list_function: EvpnListFunction,
        get_function: EvpnGetFunction,
        get_site_function: EvpnSiteGetFunction,
        validate_list_page: ListPageValidation,
        validate_detail: DetailValidation,
    ) -> None:
        """Store the injected read and validation functions. Each one must be supplied by the caller."""
        self._list_function = list_function  # Read-only function that performs one list page request
        self._get_function = get_function  # Read-only organization-scoped detail request
        self._get_site_function = get_site_function  # Read-only site-scoped detail request
        self._validate_list_page = validate_list_page  # Check that one list page is valid before use
        self._validate_detail = validate_detail  # Check that one detail response is valid before use

    def discover(
        self,
        mist_session: APISession,
        org_id: str,
        for_site: str = "any",
        bounds: EvpnDiscoveryBounds = DEFAULT_BOUNDS,
    ) -> EvpnListResult:
        """Return validated topology summaries. Raise when the list does not end within the bounds."""
        request = EvpnListRequest(org_id=org_id, for_site=for_site, bounds=bounds)  # Reject bad input first
        LOGGER.info("Discovering EVPN topologies for organization %s with scope %s", request.org_id, request.for_site)
        collected: list[EvpnTopologySummary] = []  # Summaries in page order, filled one page at a time
        for page_number in range(1, bounds.max_pages + 1):  # Read pages only up to the page bound
            summaries = self._fetch_list_page(mist_session, request, page_number)
            collected.extend(summaries)  # Keep the summaries from this page in order
            EvpnListRules.require_within_limit(len(collected), bounds)  # Reject excess instead of truncating
            if len(summaries) < bounds.page_size:  # A short page is the only end marker that this endpoint gives
                return EvpnListRules.build_result(request, page_number, collected)
        raise EvpnDiscoveryError(
            f"EVPN topology list did not end within {bounds.max_pages} pages, so the result would be incomplete"
        )

    def read_detail(
        self,
        mist_session: APISession,
        scope: EvpnTopologyScope,
        ownership: EvpnSiteOwnership | None = None,
    ) -> EvpnTopologyDetail:
        """Read one topology through the endpoint of its scope. Raise before any call when evidence is missing."""
        request = EvpnDetailRequest(scope=scope, ownership=ownership)  # Missing or foreign evidence fails here
        LOGGER.info("Reading EVPN topology %s with scope for_site=%s", scope.topology_id, scope.for_site)  # Log it
        if scope.for_site:  # A site-scoped topology is read only through the site endpoint
            response = self._run_read(
                "getSiteEvpnTopology",
                lambda: self._get_site_function(mist_session, str(scope.site_id), scope.topology_id),
            )  # Send one site-scoped read request
        else:  # An organization-scoped topology is read only through the organization endpoint
            response = self._run_read(
                "getOrgEvpnTopology",
                lambda: self._get_function(mist_session, scope.org_id, scope.topology_id),
            )  # Send one organization-scoped read request
        detail = self._validate_detail(response, request.scope)  # Check identity and ownership before use
        LOGGER.debug("Read %d switch members for EVPN topology %s", len(detail.switches), scope.topology_id)
        return detail

    def _fetch_list_page(
        self,
        mist_session: APISession,
        request: EvpnListRequest,
        page_number: int,
    ) -> tuple[EvpnTopologySummary, ...]:
        """Request one list page and validate it before the caller uses any value from it."""
        LOGGER.info("Requesting EVPN topology list page %d for organization %s", page_number, request.org_id)
        page_size = request.bounds.page_size  # Page size comes from the validated request
        response = self._run_read(
            "listOrgEvpnTopologies",
            lambda: self._list_function(mist_session, request.org_id, request.for_site, page_size, page_number),
        )  # Send one list request in the SDK's positional order: session, organization, scope, limit, page
        summaries = self._validate_list_page(response, request.org_id, page_number, page_size)  # Check first
        LOGGER.debug("EVPN topology list page %d validated with %d entries", page_number, len(summaries))
        return summaries

    @staticmethod
    def _run_read(operation: str, call: Callable[[], object]) -> object:
        """Run one read call. Convert only transport failures, and drop the SDK message text and context."""
        try:
            return call()  # Perform the single read request
        except (requests.RequestException, OSError) as error:  # Catch only transport failures
            LOGGER.error("%s transport failure with error type %s", operation, type(error).__name__)  # Type only
        # Raise after the handler ends. No exception is active here, so the SDK error is not chained.
        raise EvpnDiscoveryError(f"{operation} failed before a response") from None


class EvpnListRules:
    """Check that the collected topology list stays within its bounds."""

    @staticmethod
    def require_within_limit(collected_count: int, bounds: EvpnDiscoveryBounds) -> None:
        """Reject a collection that grows past the topology bound."""
        if collected_count > bounds.max_topologies:  # Too many topologies means that the result would be incomplete
            raise EvpnDiscoveryError(f"organization holds more than {bounds.max_topologies} EVPN topologies")

    @staticmethod
    def build_result(
        request: EvpnListRequest,
        page_count: int,
        collected: list[EvpnTopologySummary],
    ) -> EvpnListResult:
        """Check that each identifier is unique, then return the result."""
        seen: set[str] = set()  # Track each normalized identifier that appeared so far
        for summary in collected:  # Check the summaries in page order
            key = summary.topology_id.lower()  # Normalize the identifier before the comparison
            if key in seen:  # A repeated identifier means that two entries claim one topology
                raise EvpnDiscoveryError("two EVPN topology entries repeat one identifier")
            seen.add(key)  # Remember this identifier for the entries that follow
        return EvpnListResult(
            org_id=request.org_id,
            for_site=request.for_site,
            page_count=page_count,
            topologies=tuple(collected),
        )
