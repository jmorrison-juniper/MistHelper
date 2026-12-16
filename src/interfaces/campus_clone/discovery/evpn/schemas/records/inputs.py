"""Hold the validated list and detail request schemas. Each schema checks its inputs before any use."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..checks.bounds import EvpnDiscoveryBounds
from ..checks.identifiers import IdentifierRules
from ..foundation.errors import EvpnDiscoveryError
from .scope import EvpnSiteOwnership, EvpnTopologyScope


@dataclass(frozen=True)
class EvpnListRequest:
    """One validated request to list the topologies of an organization. Invalid input never reaches the SDK."""

    org_id: str  # Organization whose topologies are listed, checked as a UUID
    for_site: str = "any"  # Scope filter, checked against the fixed enum
    bounds: EvpnDiscoveryBounds = field(default_factory=EvpnDiscoveryBounds)  # Paging limits for this request

    def __post_init__(self) -> None:
        """Reject a request whose organization, scope, or bounds are invalid."""
        IdentifierRules.require_uuid("org_id", self.org_id)  # Check the organization before any use
        IdentifierRules.require_scope(self.for_site)  # Check the scope before any use
        if not isinstance(self.bounds, EvpnDiscoveryBounds):  # Bounds must come from the bounds schema
            raise EvpnDiscoveryError("bounds must be an EvpnDiscoveryBounds record")


@dataclass(frozen=True)
class EvpnDetailRequest:
    """One validated detail read. A site-scoped read needs ownership evidence that matches its scope."""

    scope: EvpnTopologyScope  # Scope that selects the GET endpoint
    ownership: EvpnSiteOwnership | None = None  # Site ownership evidence, required only for site scope

    def __post_init__(self) -> None:
        """Check the types, then reject a site read without matching evidence and an org read with evidence."""
        if not isinstance(self.scope, EvpnTopologyScope):  # Check the type before reading any attribute
            raise EvpnDiscoveryError("detail request scope must be an EvpnTopologyScope record")
        if self.ownership is not None and not isinstance(self.ownership, EvpnSiteOwnership):  # Type before use
            raise EvpnDiscoveryError("ownership must be an EvpnSiteOwnership record or None")
        if self.scope.for_site:  # Site scope needs proof that the site belongs to the organization
            self._require_matching_ownership()
        elif self.ownership is not None:  # Organization scope has no site, so evidence would be inconsistent
            raise EvpnDiscoveryError("organization-scoped read must not carry site ownership evidence")

    def _require_matching_ownership(self) -> None:
        """Require ownership evidence that names the scope's site and organization."""
        if self.ownership is None:  # Missing evidence means that site ownership is unproven
            raise EvpnDiscoveryError("site-scoped read needs injected site ownership evidence")
        if str(self.scope.site_id).lower() != self.ownership.site_id.lower():  # Evidence must cover this site
            raise EvpnDiscoveryError("site ownership evidence names a different site")
        if self.ownership.org_id.lower() != self.scope.org_id.lower():  # Evidence must name this organization
            raise EvpnDiscoveryError("site ownership evidence names a different organization")
