"""Choose lab address candidates that avoid protected destination prefixes.

The planner compares integer address intervals. It never enumerates the subnets of a large pool.
It does not read the network, call the Mist API, or write any file. It does not check concurrent
changes, and it does not authorize any write. An operator must review each candidate before use.

The planner stores only validated text. It rebuilds every network object at the start of each
allocation, so a caller cannot change a cached network and alter the result. Log lines carry counts
and status only, because source prefixes, pool prefixes, and routing domains are sensitive configuration.
"""

from __future__ import annotations

import ipaddress
import logging
from collections.abc import Sequence
from dataclasses import dataclass

logger = logging.getLogger(__name__)  # Module logger for counts and status, never configuration values

IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network
MAX_PROTECTED_PREFIXES = 10_000  # Bound the protected input before the planner sorts it


class AddressPlanningError(ValueError):
    """Report invalid planning input or a pool that cannot hold the source prefix."""


class AddressPoolExhaustedError(AddressPlanningError):
    """Report a pool with no free candidate of the requested prefix length."""


def _try_parse_network(cidr: str) -> IPNetwork | None:
    """Return the strict network, or None. The parser message is dropped because it can echo input."""
    try:
        return ipaddress.ip_network(cidr, strict=True)  # Reject host bits in the address
    except ValueError:
        return None  # Return no value so no parser exception can chain into a traceback


def _parse_canonical_cidr(cidr: object, label: str) -> IPNetwork:
    """Return the parsed network for a canonical CIDR, or raise a value-free AddressPlanningError."""
    if not isinstance(cidr, str):  # Reject non-text input before any parsing
        raise AddressPlanningError(f"{label} must be text")
    if "%" in cidr:  # Reject IPv6 zone identifiers such as fe80::1%eth0
        raise AddressPlanningError(f"{label} must not carry an IPv6 scope")
    if "/" not in cidr:  # Reject bare addresses, which have no explicit prefix length
        raise AddressPlanningError(f"{label} must include a prefix length")
    network = _try_parse_network(cidr)  # Parse outside any except block so no chain is created
    if network is None:  # Report the malformed input without echoing it
        raise AddressPlanningError(f"{label} is not a valid CIDR")
    if str(network) != cidr:  # Reject leading zeros and uppercase IPv6 spellings
        raise AddressPlanningError(f"{label} is not canonical")
    return network


def _validate_collision_domain(collision_domain: object) -> str:
    """Return the collision domain key when it is exact, printable, nonblank text."""
    if not isinstance(collision_domain, str) or not collision_domain.strip():  # Require a nonblank key
        raise AddressPlanningError("Collision domain must be nonblank text")
    if not collision_domain.isprintable():  # Reject control characters in the key
        raise AddressPlanningError("Collision domain must contain printable text")
    if collision_domain != collision_domain.strip():  # Keep the key exact for routing scope matching
        raise AddressPlanningError("Collision domain must not have surrounding spaces")
    return collision_domain


@dataclass(frozen=True, repr=False)
class ProtectedPrefix:
    """One existing or protected destination prefix that belongs to one collision domain."""

    cidr: str
    collision_domain: str

    def __post_init__(self) -> None:
        """Validate the text fields. The planner parses them again on every allocation."""
        _parse_canonical_cidr(self.cidr, "Protected prefix")  # Check the CIDR text
        _validate_collision_domain(self.collision_domain)  # Check the routing scope key


def _require_protected_collection(value: object) -> tuple[ProtectedPrefix, ...]:
    """Return the protected inventory as a tuple, or raise when it is not an explicit collection."""
    if not isinstance(value, (list, tuple)):  # Missing inventory is never inferred as empty
        raise AddressPlanningError("Protected prefixes must be an explicit list or tuple, use () for none")
    if len(value) > MAX_PROTECTED_PREFIXES:  # Bound the work for one planning call
        raise AddressPlanningError(f"Protected prefix count {len(value)} exceeds {MAX_PROTECTED_PREFIXES}")
    for item in value:  # Each item must be a validated ProtectedPrefix value
        if not isinstance(item, ProtectedPrefix):
            raise AddressPlanningError("Protected prefixes must be ProtectedPrefix values")
    return tuple(value)


@dataclass(frozen=True, repr=False)
class LabAddressRequest:
    """Input for one candidate: a source prefix, a destination pool, and the protected inventory."""

    source_prefix: str
    pool_prefix: str
    collision_domain: str
    protected_prefixes: Sequence[ProtectedPrefix]

    def __post_init__(self) -> None:
        """Validate every field before the allocator reads it."""
        _parse_canonical_cidr(self.source_prefix, "Source prefix")  # Check the source CIDR text
        _parse_canonical_cidr(self.pool_prefix, "Pool prefix")  # Check the destination pool text
        _validate_collision_domain(self.collision_domain)  # Check the routing scope key
        protected = _require_protected_collection(self.protected_prefixes)  # Check the inventory
        object.__setattr__(self, "protected_prefixes", protected)  # Freeze the inventory as a tuple


@dataclass(frozen=True, repr=False)
class LabAddressCandidate:
    """A planned destination prefix. It is a proposal only, and no system uses it yet."""

    prefix: str
    source_prefix: str
    pool_prefix: str
    collision_domain: str


@dataclass(frozen=True, repr=False)
class _ScopedNetwork:
    """A protected network rebuilt for one allocation, with its collision domain."""

    collision_domain: str
    network: IPNetwork


@dataclass(frozen=True, repr=False)
class _PlanningInputs:
    """Networks rebuilt from text for one allocation. Each call builds a new instance."""

    source_prefix: str
    pool_prefix: str
    collision_domain: str
    source_network: IPNetwork
    pool_network: IPNetwork
    protected: tuple[_ScopedNetwork, ...]


def _rebuild_inputs(request: LabAddressRequest) -> _PlanningInputs:
    """Parse every text field again so no cached network object can change the plan."""
    protected = tuple(
        _ScopedNetwork(
            collision_domain=_validate_collision_domain(item.collision_domain),  # Recheck the domain key
            network=_parse_canonical_cidr(item.cidr, "Protected prefix"),  # Rebuild the network from text
        )
        for item in _require_protected_collection(request.protected_prefixes)  # Recheck the inventory
    )
    return _PlanningInputs(
        source_prefix=request.source_prefix,  # Keep the validated source text for the result
        pool_prefix=request.pool_prefix,  # Keep the validated pool text for the result
        collision_domain=_validate_collision_domain(request.collision_domain),  # Recheck the routing key
        source_network=_parse_canonical_cidr(request.source_prefix, "Source prefix"),  # Rebuild the source
        pool_network=_parse_canonical_cidr(request.pool_prefix, "Pool prefix"),  # Rebuild the pool
        protected=protected,
    )


class LabAddressAllocator:
    """Choose the lowest free destination prefix that has the same length as the source prefix."""

    def allocate(self, request: object) -> LabAddressCandidate:
        """Return the lowest free candidate, or raise when the pool has no free candidate."""
        if not isinstance(request, LabAddressRequest):  # Reject input that skipped request validation
            raise AddressPlanningError("Request must be a LabAddressRequest")
        inputs = _rebuild_inputs(request)  # Rebuild every network from its validated text
        logger.info("Planning lab candidate from %d protected prefixes", len(inputs.protected))  # Count only
        self._require_same_family(inputs)  # Reject a source and pool from different families
        self._require_source_fits_pool(inputs)  # Reject a source wider than the pool
        slot_count, block_size = self._slot_geometry(inputs)  # Count the candidate slots
        blocked = self._blocked_slot_ranges(inputs, block_size)  # Map protected prefixes to slots
        slot = self._first_free_slot(blocked, slot_count)  # Find the lowest unblocked slot
        if slot is None:  # Report exhaustion without guessing another prefix
            raise AddressPoolExhaustedError(
                "The pool has no free candidate of the requested prefix length in this collision domain"
            )
        candidate = self._candidate_network(inputs, slot, block_size)  # Build the chosen prefix
        self._verify_candidate(inputs, candidate)  # Re-check the result before returning it
        logger.debug("Planned lab candidate from slot %d of %d", slot, slot_count)  # Slot numbers only
        return LabAddressCandidate(
            prefix=str(candidate),
            source_prefix=inputs.source_prefix,
            pool_prefix=inputs.pool_prefix,
            collision_domain=inputs.collision_domain,
        )

    @staticmethod
    def _require_same_family(inputs: _PlanningInputs) -> None:
        """Raise when the source and the pool use different IP versions."""
        if inputs.source_network.version != inputs.pool_network.version:  # Mixed families cannot map
            raise AddressPlanningError("Source prefix and pool prefix must use the same IP family")

    @staticmethod
    def _require_source_fits_pool(inputs: _PlanningInputs) -> None:
        """Raise when the source prefix is shorter than the pool prefix."""
        if inputs.source_network.prefixlen < inputs.pool_network.prefixlen:  # Source is wider than pool
            raise AddressPoolExhaustedError("The source prefix is larger than the pool prefix")

    @staticmethod
    def _slot_geometry(inputs: _PlanningInputs) -> tuple[int, int]:
        """Return the count of candidate slots and the address count of each slot."""
        width = inputs.source_network.max_prefixlen  # 32 for IPv4 and 128 for IPv6
        block_size = 2 ** (width - inputs.source_network.prefixlen)  # Addresses in one candidate
        slot_count = 2 ** (inputs.source_network.prefixlen - inputs.pool_network.prefixlen)  # Aligned slots
        return slot_count, block_size

    @staticmethod
    def _blocked_slot_ranges(inputs: _PlanningInputs, block_size: int) -> list[tuple[int, int]]:
        """Return sorted inclusive slot index ranges that a protected prefix blocks."""
        pool_start = int(inputs.pool_network.network_address)  # First address of the pool
        pool_end = int(inputs.pool_network.broadcast_address)  # Last address of the pool
        ranges: list[tuple[int, int]] = []
        for scoped in inputs.protected:  # Scan only the supplied inventory
            if scoped.collision_domain != inputs.collision_domain:  # Other routing scopes do not conflict
                continue
            if scoped.network.version != inputs.pool_network.version:  # Other families do not overlap
                continue
            low = max(int(scoped.network.network_address), pool_start)  # Clip the start to the pool
            high = min(int(scoped.network.broadcast_address), pool_end)  # Clip the end to the pool
            if low > high:  # The protected prefix lies outside the pool
                continue
            ranges.append(((low - pool_start) // block_size, (high - pool_start) // block_size))
        ranges.sort()  # Sorted ranges let the gap search run in one pass
        return ranges

    @staticmethod
    def _first_free_slot(ranges: list[tuple[int, int]], slot_count: int) -> int | None:
        """Return the lowest slot index that no blocked range covers, or None."""
        cursor = 0  # Lowest slot index not yet proven blocked
        for low, high in ranges:  # Walk the ranges in address order
            if low > cursor:  # A gap before this range is free
                break
            cursor = max(cursor, high + 1)  # Skip past the blocked range
        return cursor if cursor < slot_count else None  # Return None when every slot is blocked

    @staticmethod
    def _candidate_network(inputs: _PlanningInputs, slot: int, block_size: int) -> IPNetwork:
        """Return the network at the chosen slot with the source prefix length."""
        start = int(inputs.pool_network.network_address) + slot * block_size  # Aligned start address
        prefixlen = inputs.source_network.prefixlen  # Keep the source prefix length
        if inputs.pool_network.version == 4:  # Build the IPv4 network from its integer start
            return ipaddress.IPv4Network((start, prefixlen))
        return ipaddress.IPv6Network((start, prefixlen))  # Build the IPv6 network from its integer start

    @staticmethod
    def _verify_candidate(inputs: _PlanningInputs, candidate: IPNetwork) -> None:
        """Raise when the candidate leaves the pool or overlaps a protected prefix in its domain."""
        candidate_low = int(candidate.network_address)  # First address of the candidate as an integer
        candidate_high = int(candidate.broadcast_address)  # Last address of the candidate as an integer
        pool_low = int(inputs.pool_network.network_address)  # First address of the pool as an integer
        pool_high = int(inputs.pool_network.broadcast_address)  # Last address of the pool as an integer
        same_version = candidate.version == inputs.pool_network.version  # Pool and candidate share a family
        inside_range = pool_low <= candidate_low and candidate_high <= pool_high  # Candidate bounds sit in the pool
        if not (same_version and inside_range):  # Fail closed if the candidate escapes the pool
            raise AddressPlanningError("Internal check failed: candidate is outside the pool")
        for scoped in inputs.protected:  # Re-check the whole rebuilt inventory before returning
            same_scope = scoped.collision_domain == inputs.collision_domain  # Other domains never conflict
            same_family = scoped.network.version == candidate.version  # Other families never overlap
            protected_low = int(scoped.network.network_address)  # First address of the protected prefix
            protected_high = int(scoped.network.broadcast_address)  # Last address of the protected prefix
            overlaps = candidate_low <= protected_high and protected_low <= candidate_high  # Interval overlap
            if same_scope and same_family and overlaps:  # Fail closed on any overlap
                raise AddressPlanningError("Internal check failed: candidate overlaps a protected prefix")
