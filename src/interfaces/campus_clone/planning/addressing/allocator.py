"""Coordinate lab address allocation from injected collaborators.

The allocator reads no network, calls no API, and writes no file. It does not authorize any write.
Log lines carry counts and status only, because prefixes and routing domains are sensitive.
"""

from __future__ import annotations

import ipaddress
import logging
from typing import Protocol

from src.interfaces.campus_clone.planning.addressing.rules import AddressPlanningError
from src.interfaces.campus_clone.planning.addressing.schemas import (
    LabAddressCandidate,
    LabAddressRequest,
    PlanningInputs,
)

logger = logging.getLogger(__name__)  # Counts and status only, never configuration values


class PlanningInputSource(Protocol):
    """Rebuild validated planning inputs from a request."""

    def build(self, request: LabAddressRequest) -> PlanningInputs:
        """Return the networks for one allocation."""
        ...


class CandidatePlacer(Protocol):
    """Choose and verify one free candidate for rebuilt planning inputs."""

    def place(self, inputs: PlanningInputs) -> ipaddress.IPv4Network | ipaddress.IPv6Network:
        """Return the verified candidate, or raise when no candidate is free."""
        ...


class LabAddressAllocator:
    """Return the lowest free destination prefix that has the same length as the source prefix."""

    def __init__(self, input_source: PlanningInputSource, placer: CandidatePlacer) -> None:
        """Store the injected collaborators that rebuild inputs and place candidates."""
        self._input_source = input_source
        self._placer = placer

    def allocate(self, request: object) -> LabAddressCandidate:
        """Return the lowest free candidate, or raise when the pool has no free candidate."""
        if not isinstance(request, LabAddressRequest):
            raise AddressPlanningError("Request must be a LabAddressRequest")
        inputs = self._input_source.build(request)
        logger.info("Planning lab candidate from %d protected prefixes", len(inputs.protected))
        candidate = self._placer.place(inputs)
        result = LabAddressCandidate(
            prefix=str(candidate),
            source_prefix=inputs.source_prefix,
            pool_prefix=inputs.pool_prefix,
            collision_domain=inputs.collision_domain,
        )
        logger.debug("Allocated one lab candidate of the requested prefix length")
        return result
