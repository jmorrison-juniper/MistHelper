"""Connect address allocation to a read-only mapping record."""

from __future__ import annotations

import ipaddress
import logging

from src.interfaces.campus_clone.domain.addressing.mapping import AddressMapping, MappingError, MappingProvenance
from src.interfaces.campus_clone.planning.addressing import AddressPlanningError, LabAddressAllocator, LabAddressRequest

LOGGER = logging.getLogger(__name__)


class AddressMappingPlanner:
    """Build a proposed mapping from the supplied pool and protected inventory."""

    @staticmethod
    def validate_destinations(mappings: tuple[AddressMapping, ...]) -> None:
        """Reject overlapping proposals in the same destination routing domain."""
        LOGGER.info("Checking proposed destination prefixes for overlap")
        if not isinstance(mappings, tuple) or len(mappings) > 10_000:
            LOGGER.error("Invalid proposed address mapping collection")
            raise MappingError("Mappings must be a tuple of at most 10000 entries")
        if any(not isinstance(mapping, AddressMapping) for mapping in mappings):
            LOGGER.error("Invalid proposed address mapping record")
            raise MappingError("Every mapping must be an AddressMapping")
        intervals = sorted(
            (
                mapping.collision_domain,
                ipaddress.ip_network(mapping.destination).version,
                int(ipaddress.ip_network(mapping.destination).network_address),
                int(ipaddress.ip_network(mapping.destination).broadcast_address),
            )
            for mapping in mappings
        )
        for previous, current in zip(intervals, intervals[1:], strict=False):
            if previous[:2] == current[:2] and current[2] <= previous[3]:
                LOGGER.error("Proposed destination prefixes overlap")
                raise MappingError("Proposed destinations overlap in the same collision domain")
        LOGGER.debug("Checked %d proposed destination prefixes", len(mappings))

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

    @staticmethod
    def _plan(request: LabAddressRequest, evidence: str) -> AddressMapping:
        """Allocate and record a candidate without assuming that evidence is verified."""
        candidate = LabAddressAllocator().allocate(request)
        family = ipaddress.ip_network(candidate.pool_prefix).version
        exclusions = tuple(
            item.cidr
            for item in request.protected_prefixes
            if item.collision_domain == candidate.collision_domain and ipaddress.ip_network(item.cidr).version == family
        )
        provenance = MappingProvenance(candidate.pool_prefix, exclusions, evidence)
        return AddressMapping(candidate.source_prefix, candidate.prefix, candidate.collision_domain, provenance)
