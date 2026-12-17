"""Connect address allocation to a read-only mapping record."""

from __future__ import annotations

import ipaddress
import logging
from typing import Protocol

from src.interfaces.campus_clone.domain.addressing.mapping import AddressMapping, MappingError, MappingProvenance
from src.interfaces.campus_clone.planning.addressing.rules import AddressPlanningError
from src.interfaces.campus_clone.planning.addressing.schemas import LabAddressCandidate, LabAddressRequest

LOGGER = logging.getLogger(__name__)


class CandidateAllocating(Protocol):
    """Return one lab candidate for a validated request. The planner depends on this contract only."""

    def allocate(self, request: LabAddressRequest) -> LabAddressCandidate:
        """Return the candidate, or raise AddressPlanningError when no candidate is free."""
        ...


class AddressMappingPlanner:
    """Build a proposed mapping from the supplied pool and protected inventory."""

    def __init__(self, allocator: CandidateAllocating) -> None:
        """Store the injected allocator that chooses each candidate."""
        self._allocator = allocator

    def plan(self, request: LabAddressRequest, evidence: str) -> AddressMapping:
        """Allocate one candidate and preserve the applicable caller-supplied evidence."""
        LOGGER.info("Planning an address mapping")
        try:
            mapping = self._plan(request, evidence)
        except (AddressPlanningError, MappingError):
            LOGGER.error("Address mapping failed validation")
            raise
        LOGGER.debug("Planned one address mapping with %d applicable exclusions", len(mapping.provenance.exclusions))
        return mapping

    def _plan(self, request: LabAddressRequest, evidence: str) -> AddressMapping:
        """Allocate and record a candidate without assuming that evidence is verified."""
        candidate = self._allocator.allocate(request)
        family = ipaddress.ip_network(candidate.pool_prefix).version
        exclusions = tuple(
            item.cidr
            for item in request.protected_prefixes
            if item.collision_domain == candidate.collision_domain and ipaddress.ip_network(item.cidr).version == family
        )
        provenance = MappingProvenance(candidate.pool_prefix, exclusions, evidence)
        return AddressMapping(candidate.source_prefix, candidate.prefix, candidate.collision_domain, provenance)
