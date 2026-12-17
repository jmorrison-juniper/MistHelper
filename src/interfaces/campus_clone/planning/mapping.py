"""Connect address allocation to a read-only mapping record."""

from __future__ import annotations

import ipaddress
import logging
from dataclasses import replace
from typing import Protocol

from src.interfaces.campus_clone.domain.addressing.mapping import AddressMapping, MappingError, MappingProvenance
from src.interfaces.campus_clone.planning.addressing.rules import AddressPlanningError, SchemaRules
from src.interfaces.campus_clone.planning.addressing.schemas import (
    LabAddressCandidate,
    LabAddressRequest,
    ProtectedPrefix,
)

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
        request = self._exclude_source(request)  # Keep the source out of the network preview destination.
        candidate = self._allocator.allocate(request)
        family = ipaddress.ip_network(candidate.pool_prefix).version
        exclusions = tuple(
            item.cidr
            for item in request.protected_prefixes
            if item.collision_domain == candidate.collision_domain and ipaddress.ip_network(item.cidr).version == family
        )
        provenance = MappingProvenance(candidate.pool_prefix, exclusions, evidence)
        return AddressMapping(candidate.source_prefix, candidate.prefix, candidate.collision_domain, provenance)

    @staticmethod
    def _exclude_source(request: LabAddressRequest) -> LabAddressRequest:
        """Exclude an overlapping source from the destination pool without changing the caller's request."""
        if not isinstance(request, LabAddressRequest):  # Reject bad input before reading its fields.
            raise AddressPlanningError("Request must be a LabAddressRequest")
        source = SchemaRules.parse_canonical_cidr(request.source_prefix, "Source prefix")
        pool = SchemaRules.parse_canonical_cidr(request.pool_prefix, "Pool prefix")
        if source.version != pool.version or not source.overlaps(pool):  # Let the allocator check other inputs.
            return request
        protected = SchemaRules.require_protected_items(request.protected_prefixes, ProtectedPrefix)
        if any(
            item.collision_domain == request.collision_domain
            and SchemaRules.parse_canonical_cidr(item.cidr, "Protected prefix").version == source.version
            and SchemaRules.parse_canonical_cidr(item.cidr, "Protected prefix").overlaps(source)
            for item in protected
        ):  # An existing overlap already excludes the equal-size source slot.
            return request
        exclusion = ProtectedPrefix(request.source_prefix, request.collision_domain)  # Block the source slot.
        return replace(request, protected_prefixes=(*protected, exclusion))
