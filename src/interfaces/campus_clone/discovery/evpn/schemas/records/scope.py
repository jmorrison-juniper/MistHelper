"""Hold the topology scope and the caller-supplied site ownership evidence."""

from __future__ import annotations

from dataclasses import dataclass

from ..checks.identifiers import IdentifierRules
from ..foundation.errors import EvpnDiscoveryError
from .topology import EvpnTopologySummary


@dataclass(frozen=True)
class EvpnTopologyScope:
    """The scope of one topology. It decides which GET endpoint serves the detail read."""

    org_id: str  # Organization that owns the topology, checked as a UUID
    topology_id: str  # Topology to read, checked as a UUID
    for_site: bool  # True routes to the site endpoint, and False routes to the organization endpoint
    site_id: str | None  # Site that owns the topology, required when for_site is True and absent otherwise

    def __post_init__(self) -> None:
        """Reject a scope whose identifiers, flag, or site identity are missing or inconsistent."""
        IdentifierRules.require_uuid("org_id", self.org_id)  # Check the organization before any use
        IdentifierRules.require_uuid("topology_id", self.topology_id)  # Check the topology before any use
        if not isinstance(self.for_site, bool):  # A missing scope flag must never pick an endpoint
            raise EvpnDiscoveryError("topology scope flag for_site must be a boolean")
        if self.for_site:  # A site-scoped topology must name its site
            IdentifierRules.require_uuid("site_id", self.site_id)
        elif self.site_id is not None:  # An organization-scoped topology must not name a site
            raise EvpnDiscoveryError("organization-scoped topology must not name a site")

    @classmethod
    def from_summary(cls, summary: EvpnTopologySummary, org_id: str) -> EvpnTopologyScope:
        """Return the scope of one list summary. Reject a summary that names another organization."""
        IdentifierRules.require_uuid("org_id", org_id)  # Check the requested organization first
        if not isinstance(summary, EvpnTopologySummary):  # Attributes are read only from the summary record
            raise EvpnDiscoveryError("topology summary must be an EvpnTopologySummary record")
        if summary.org_id.lower() != org_id.lower():  # The summary must belong to the requested organization
            raise EvpnDiscoveryError("topology summary names a different organization")
        if summary.for_site is None:  # A summary without the scope flag cannot choose an endpoint
            raise EvpnDiscoveryError("topology summary has no for_site flag, so its scope is unknown")
        return cls(
            org_id=org_id,
            topology_id=summary.topology_id,
            for_site=summary.for_site,
            site_id=summary.site_id,
        )


@dataclass(frozen=True)
class EvpnSiteOwnership:
    """Caller-supplied evidence that a site belongs to an organization. The caller must supply it."""

    site_id: str  # Site that the evidence covers
    org_id: str  # Organization that the evidence says owns the site

    def __post_init__(self) -> None:
        """Reject evidence whose identifiers are not UUIDs."""
        IdentifierRules.require_uuid("ownership site_id", self.site_id)  # Check the site identifier
        IdentifierRules.require_uuid("ownership org_id", self.org_id)  # Check the organization identifier
