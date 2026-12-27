"""Validate canonical IPv4 and IPv6 CIDR blocks and detect overlaps per collision domain.

The module uses only the standard library. It does not read the network or the Mist API.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Sequence
from dataclasses import dataclass

IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


class AddressValidationError(ValueError):
    """Report an invalid address block or an overlapping batch."""


@dataclass(frozen=True, repr=False)
class AddressBlock:
    """One canonical CIDR block bound to an explicit collision domain."""

    cidr: str
    collision_domain: str

    def __post_init__(self) -> None:
        """Validate every construction path before the block can be used."""
        cidr = self.cidr
        if not isinstance(cidr, str):
            raise AddressValidationError("CIDR must be text")
        self._require_domain(self.collision_domain)
        self._require_network(cidr)

    @staticmethod
    def _require_domain(collision_domain: str) -> None:
        """Reject ambiguous scope keys before comparing any address blocks."""
        if not isinstance(collision_domain, str) or not collision_domain.strip():
            raise AddressValidationError("Collision domain must be nonblank text")
        if not collision_domain.isprintable():
            raise AddressValidationError("Collision domain must contain printable text")
        if collision_domain != collision_domain.strip():  # Keep the domain key exact
            raise AddressValidationError("Collision domain must not have surrounding spaces")

    @staticmethod
    def _require_network(cidr: str) -> None:
        """Require an exact network boundary and canonical spelling."""
        network: ipaddress.IPv4Network | ipaddress.IPv6Network | None
        try:
            network = ipaddress.ip_network(cidr, strict=True)  # Reject host bits and bare addresses
        except ValueError:
            network = None
        if network is None:
            raise AddressValidationError("Malformed CIDR")
        if str(network) != cidr:  # Reject leading zeros, uppercase IPv6, and other spellings
            raise AddressValidationError("Noncanonical CIDR")


@dataclass(frozen=True)
class OverlapFinding:
    """Two blocks in the same collision domain that share at least one address."""

    first: AddressBlock
    second: AddressBlock


class AddressOverlapValidator:
    """Find overlapping blocks in a batch. Blocks in different domains never conflict."""

    def find_overlaps(self, blocks: Sequence[AddressBlock]) -> tuple[OverlapFinding, ...]:
        """Return every overlapping pair in batch order, including duplicates."""
        self._require_blocks(blocks)
        findings: list[OverlapFinding] = []
        for index, first in enumerate(blocks):  # Compare each block with every later block
            for second in blocks[index + 1 :]:
                if self._conflicts(first, second):
                    findings.append(OverlapFinding(first=first, second=second))
        return tuple(findings)

    def require_disjoint(self, blocks: Sequence[AddressBlock]) -> None:
        """Raise AddressValidationError when the batch holds an overlapping pair."""
        self._require_blocks(blocks)
        networks = [(block.collision_domain, ipaddress.ip_network(block.cidr)) for block in blocks]
        intervals = sorted(
            (domain, network.version, int(network.network_address), int(network.broadcast_address))
            for domain, network in networks
        )
        for previous, current in zip(intervals, intervals[1:], strict=False):
            if previous[:2] == current[:2] and current[2] <= previous[3]:
                raise AddressValidationError("Address blocks overlap in the same collision domain")

    @staticmethod
    def _require_blocks(blocks: Sequence[AddressBlock]) -> None:
        """Reject any batch item that is not a parsed AddressBlock."""
        for block in blocks:
            if not isinstance(block, AddressBlock):  # Stop on unvalidated input
                raise AddressValidationError("Batch items must be AddressBlock values")

    @staticmethod
    def _conflicts(first: AddressBlock, second: AddressBlock) -> bool:
        """Return True when two blocks share a collision domain and an address."""
        if first.collision_domain != second.collision_domain:  # Different routing scopes
            return False
        first_network = ipaddress.ip_network(first.cidr, strict=True)
        second_network = ipaddress.ip_network(second.cidr, strict=True)
        if first_network.version != second_network.version:  # IPv4 and IPv6 never overlap
            return False
        return first_network.overlaps(second_network)
