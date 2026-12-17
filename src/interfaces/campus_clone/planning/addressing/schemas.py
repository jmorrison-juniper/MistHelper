"""Define the immutable records that pass between address planning modules.

ProtectedPrefix and LabAddressRequest validate their fields when they are built, using the shared
rules in the rules module. LabAddressCandidate, ScopedNetwork, and PlanningInputs perform no
validation. The rebuilder checks the request and protected prefix text again at each allocation.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Sequence
from dataclasses import dataclass

from src.interfaces.campus_clone.planning.addressing.rules import SchemaRules


@dataclass(frozen=True, repr=False)
class ProtectedPrefix:
    """One existing or protected destination prefix that belongs to one collision domain."""

    cidr: str
    collision_domain: str

    def __post_init__(self) -> None:
        """Validate the text fields when the record is built."""
        SchemaRules.parse_canonical_cidr(self.cidr, "Protected prefix")
        SchemaRules.validate_collision_domain(self.collision_domain)


@dataclass(frozen=True, repr=False)
class LabAddressRequest:
    """Input for one candidate: a source prefix, a destination pool, and the protected inventory."""

    source_prefix: str
    pool_prefix: str
    collision_domain: str
    protected_prefixes: Sequence[ProtectedPrefix]

    def __post_init__(self) -> None:
        """Validate every field and freeze the inventory as a tuple when the request is built."""
        SchemaRules.parse_canonical_cidr(self.source_prefix, "Source prefix")
        SchemaRules.parse_canonical_cidr(self.pool_prefix, "Pool prefix")
        SchemaRules.validate_collision_domain(self.collision_domain)
        protected = SchemaRules.require_protected_items(self.protected_prefixes, ProtectedPrefix)
        object.__setattr__(self, "protected_prefixes", protected)


@dataclass(frozen=True, repr=False)
class LabAddressCandidate:
    """A planned destination prefix. It is a proposal only, and no system uses it yet."""

    prefix: str
    source_prefix: str
    pool_prefix: str
    collision_domain: str


@dataclass(frozen=True, repr=False)
class ScopedNetwork:
    """A protected network rebuilt for one allocation, with its collision domain."""

    collision_domain: str
    network: ipaddress.IPv4Network | ipaddress.IPv6Network


@dataclass(frozen=True, repr=False)
class PlanningInputs:
    """Networks rebuilt from text for one allocation. Each call builds a new instance."""

    source_prefix: str
    pool_prefix: str
    collision_domain: str
    source_network: ipaddress.IPv4Network | ipaddress.IPv6Network
    pool_network: ipaddress.IPv4Network | ipaddress.IPv6Network
    protected: tuple[ScopedNetwork, ...]
