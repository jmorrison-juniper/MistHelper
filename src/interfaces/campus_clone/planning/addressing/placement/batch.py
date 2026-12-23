"""Plan a bounded set of address mappings without authorizing destination writes."""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Protocol

from src.interfaces.campus_clone.domain.addressing.mapping import AddressMapping, MappingError
from src.interfaces.campus_clone.planning.addressing.rules import (
    MAX_PROTECTED_PREFIXES,
    AddressPlanningError,
    SchemaRules,
)
from src.interfaces.campus_clone.planning.addressing.schemas import LabAddressRequest, ProtectedPrefix

LOGGER = logging.getLogger(__name__)
MAX_BATCH_REQUESTS = 1000


class MappingPlanner(Protocol):
    """Describe the injected single-mapping planner."""

    def plan(self, request: LabAddressRequest, evidence: str) -> AddressMapping:
        """Return one proposed mapping or report a planning failure."""
        ...


class BatchRules:
    """Validate one pool, one collision domain, and one explicit inventory."""

    @classmethod
    def validate(cls, requests: object) -> tuple[LabAddressRequest, ...]:
        """Reject ambiguous or excessive requests before allocation."""
        if not isinstance(requests, tuple) or not 1 <= len(requests) <= MAX_BATCH_REQUESTS:
            raise AddressPlanningError("The batch must be a nonempty bounded tuple")
        if any(not isinstance(request, LabAddressRequest) for request in requests):
            raise AddressPlanningError("Each batch item must be a LabAddressRequest")
        first = requests[0]
        for request in requests:
            if (
                request.pool_prefix != first.pool_prefix
                or request.collision_domain != first.collision_domain
                or request.protected_prefixes != first.protected_prefixes
            ):
                raise AddressPlanningError("Batch requests must share one pool, collision domain, and inventory")
        cls._require_disjoint_sources(requests)
        return requests

    @staticmethod
    def _require_disjoint_sources(requests: tuple[LabAddressRequest, ...]) -> None:
        """Reject mixed families, impossible prefix sizes, and ambiguous source mappings."""
        pool = SchemaRules.parse_canonical_cidr(requests[0].pool_prefix, "Pool prefix")
        ranges: list[tuple[int, int]] = []
        for request in requests:
            source = SchemaRules.parse_canonical_cidr(request.source_prefix, "Source prefix")
            if source.version != pool.version or source.prefixlen < pool.prefixlen:
                raise AddressPlanningError("Each source must fit the pool and use its address family")
            ranges.append((int(source.network_address), int(source.broadcast_address)))
        ranges.sort()
        if any(current[0] <= previous[1] for previous, current in zip(ranges, ranges[1:], strict=False)):
            raise AddressPlanningError("Source prefixes must not overlap within a batch")

    @staticmethod
    def initial_exclusions(requests: tuple[LabAddressRequest, ...]) -> tuple[ProtectedPrefix, ...]:
        """Reserve each source before the first destination is selected."""
        first = requests[0]
        entries = list(SchemaRules.require_protected_items(first.protected_prefixes, ProtectedPrefix))
        seen = {(entry.cidr, entry.collision_domain) for entry in entries}
        for request in requests:
            key = (request.source_prefix, request.collision_domain)
            if key not in seen:
                entries.append(ProtectedPrefix(*key))
                seen.add(key)
        if len(entries) + len(requests) - 1 > MAX_PROTECTED_PREFIXES:
            raise AddressPlanningError("The batch would exceed the protected prefix limit")
        return tuple(entries)


class BatchAddressMappingPlanner:
    """Plan a batch in input order without returning partial results."""

    def __init__(self, planner: MappingPlanner) -> None:
        """Store the injected planner for each individual mapping."""
        self._planner = planner

    def plan(self, requests: tuple[LabAddressRequest, ...], evidence: str) -> tuple[AddressMapping, ...]:
        """Reserve each destination before planning the next mapping."""
        LOGGER.info("Planning a batch of address mappings")
        try:
            checked = BatchRules.validate(requests)
            exclusions = BatchRules.initial_exclusions(checked)
            mappings: list[AddressMapping] = []
            for request in checked:
                current = replace(request, protected_prefixes=exclusions)
                mapping = self._planner.plan(current, evidence)
                mappings.append(mapping)
                exclusions = (*exclusions, ProtectedPrefix(mapping.destination, request.collision_domain))
        except (AddressPlanningError, MappingError):
            LOGGER.error("Address mapping batch failed validation")
            raise
        LOGGER.debug("Planned %d address mappings", len(mappings))
        return tuple(mappings)
