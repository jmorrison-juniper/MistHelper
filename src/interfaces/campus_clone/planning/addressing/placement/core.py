"""Place a candidate on an aligned slot of a pool, then verify it before it is returned.

A slot is one integer index of an equal-size block inside the pool. A protected prefix blocks each
slot range that it overlaps. The placer reads the rebuilt inputs and never changes them.
"""

from __future__ import annotations

import ipaddress
import logging

from src.interfaces.campus_clone.planning.addressing.placement.network import NetworkType
from src.interfaces.campus_clone.planning.addressing.rules import AddressPlanningError, AddressPoolExhaustedError
from src.interfaces.campus_clone.planning.addressing.schemas import PlanningInputs, ScopedNetwork

logger = logging.getLogger(__name__)  # Slot numbers only, never configuration values


class PlacementPreconditions:
    """Reject inputs whose source and pool cannot produce a candidate."""

    def require(self, inputs: PlanningInputs) -> None:
        """Raise when the source and pool use different families or the source is wider than the pool."""
        self._require_same_family(inputs)
        self._require_source_fits_pool(inputs)

    @staticmethod
    def _require_same_family(inputs: PlanningInputs) -> None:
        """Raise when the source and the pool use different IP versions."""
        if inputs.source_network.version != inputs.pool_network.version:
            raise AddressPlanningError("Source prefix and pool prefix must use the same IP family")

    @staticmethod
    def _require_source_fits_pool(inputs: PlanningInputs) -> None:
        """Raise when the source prefix is shorter than the pool prefix."""
        if inputs.source_network.prefixlen < inputs.pool_network.prefixlen:
            raise AddressPoolExhaustedError("The source prefix is larger than the pool prefix")


class SlotLayout:
    """Map protected prefixes onto aligned slots and find the lowest free slot."""

    def geometry(self, inputs: PlanningInputs) -> tuple[int, int]:
        """Return the count of candidate slots and the address count of each slot."""
        width = inputs.source_network.max_prefixlen  # 32 for IPv4 and 128 for IPv6
        block_size = 2 ** (width - inputs.source_network.prefixlen)
        slot_count = 2 ** (inputs.source_network.prefixlen - inputs.pool_network.prefixlen)
        return slot_count, block_size

    def blocked_ranges(self, inputs: PlanningInputs, block_size: int) -> list[tuple[int, int]]:
        """Return sorted inclusive slot index ranges that a protected prefix blocks."""
        ranges: list[tuple[int, int]] = []
        for scoped in inputs.protected:
            blocked = self._blocked_range(inputs, scoped, block_size)
            if blocked is not None:
                ranges.append(blocked)
        ranges.sort()  # Sorted ranges let the gap search run in one pass
        return ranges

    def first_free(self, ranges: list[tuple[int, int]], slot_count: int) -> int | None:
        """Return the lowest slot index that no blocked range covers, or None."""
        cursor = 0
        for low, high in ranges:
            if low > cursor:
                break
            cursor = max(cursor, high + 1)
        return cursor if cursor < slot_count else None

    def candidate_network(self, inputs: PlanningInputs, slot: int, block_size: int) -> NetworkType:
        """Return the network at the chosen slot with the source prefix length."""
        start = int(inputs.pool_network.network_address) + slot * block_size
        prefixlen = inputs.source_network.prefixlen
        if inputs.pool_network.version == 4:
            return ipaddress.IPv4Network((start, prefixlen))
        return ipaddress.IPv6Network((start, prefixlen))

    @staticmethod
    def _blocked_range(
        inputs: PlanningInputs,
        scoped: ScopedNetwork,
        block_size: int,
    ) -> tuple[int, int] | None:
        """Return the inclusive slot range that one protected prefix blocks, or None when it does not block."""
        if scoped.collision_domain != inputs.collision_domain:  # Other routing scopes do not conflict
            return None
        if scoped.network.version != inputs.pool_network.version:  # Other families do not overlap
            return None
        pool_start = int(inputs.pool_network.network_address)
        pool_end = int(inputs.pool_network.broadcast_address)
        low = max(int(scoped.network.network_address), pool_start)
        high = min(int(scoped.network.broadcast_address), pool_end)
        if low > high:
            return None
        return ((low - pool_start) // block_size, (high - pool_start) // block_size)


class CandidateVerifier:
    """Fail closed when a chosen candidate leaves the pool or overlaps a protected prefix."""

    def verify(self, inputs: PlanningInputs, candidate: NetworkType) -> None:
        """Raise when the candidate is outside the pool or overlaps a protected prefix in its domain."""
        self._require_inside_pool(inputs, candidate)
        for scoped in inputs.protected:
            if self._conflicts(inputs, scoped, candidate):
                raise AddressPlanningError("Internal check failed: candidate overlaps a protected prefix")

    @staticmethod
    def _require_inside_pool(inputs: PlanningInputs, candidate: NetworkType) -> None:
        """Raise when the candidate leaves the pool or changes the IP family."""
        candidate_low = int(candidate.network_address)
        candidate_high = int(candidate.broadcast_address)
        pool_low = int(inputs.pool_network.network_address)
        pool_high = int(inputs.pool_network.broadcast_address)
        same_version = candidate.version == inputs.pool_network.version
        inside_range = pool_low <= candidate_low and candidate_high <= pool_high
        if not (same_version and inside_range):  # Fail closed if the candidate escapes the pool
            raise AddressPlanningError("Internal check failed: candidate is outside the pool")

    @staticmethod
    def _conflicts(inputs: PlanningInputs, scoped: ScopedNetwork, candidate: NetworkType) -> bool:
        """Return True when the protected prefix blocks the candidate in the same routing scope."""
        same_scope = scoped.collision_domain == inputs.collision_domain
        same_family = scoped.network.version == candidate.version
        protected_low = int(scoped.network.network_address)
        protected_high = int(scoped.network.broadcast_address)
        candidate_low = int(candidate.network_address)
        candidate_high = int(candidate.broadcast_address)
        overlaps = candidate_low <= protected_high and protected_low <= candidate_high
        return same_scope and same_family and overlaps


class SlotPlacer:
    """Coordinate the precondition, layout, and verification collaborators for one placement."""

    def __init__(
        self,
        preconditions: PlacementPreconditions,
        layout: SlotLayout,
        verifier: CandidateVerifier,
    ) -> None:
        """Store the injected collaborators that check, lay out, and verify each placement."""
        self._preconditions = preconditions
        self._layout = layout
        self._verifier = verifier

    def place(self, inputs: PlanningInputs) -> NetworkType:
        """Return the lowest free candidate, or raise when the pool has no free candidate."""
        self._preconditions.require(inputs)
        slot_count, block_size = self._layout.geometry(inputs)
        blocked = self._layout.blocked_ranges(inputs, block_size)
        slot = self._layout.first_free(blocked, slot_count)
        if slot is None:
            raise AddressPoolExhaustedError(
                "The pool has no free candidate of the requested prefix length in this collision domain"
            )
        candidate = self._layout.candidate_network(inputs, slot, block_size)
        self._verifier.verify(inputs, candidate)
        logger.debug("Planned lab candidate from slot %d of %d", slot, slot_count)
        return candidate
