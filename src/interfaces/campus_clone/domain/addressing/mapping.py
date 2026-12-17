"""Represent a proposed address mapping without proving evidence or authorizing changes."""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field


class MappingError(ValueError):
    """Report an invalid mapping without exposing address values."""


def _network(value: object) -> ipaddress.IPv4Network | ipaddress.IPv6Network:
    """Accept only canonical CIDR text without a scoped IPv6 address."""
    if not isinstance(value, str) or "/" not in value or "%" in value:
        raise MappingError("An address must be canonical CIDR text")
    network: ipaddress.IPv4Network | ipaddress.IPv6Network | None
    try:
        network = ipaddress.ip_network(value, strict=True)
    except ValueError:
        network = None
    if network is None or str(network) != value:
        raise MappingError("An address must be canonical CIDR text")
    return network


def _require_label(value: object) -> None:
    """Reject missing, padded, or nonprintable evidence and routing identifiers."""
    if not isinstance(value, str) or not value.strip() or value != value.strip() or not value.isprintable():
        raise MappingError("An identifier must be nonblank printable text without surrounding spaces")


@dataclass(frozen=True)
class MappingProvenance:
    """Record the supplied pool, exclusions, and evidence reference without validating their authority."""

    pool: str = field(repr=False)
    exclusions: tuple[str, ...] = field(repr=False)
    evidence: str = field(repr=False)

    def __post_init__(self) -> None:
        """Validate immutable provenance before a mapping can use it."""
        pool = _network(self.pool)
        _require_label(self.evidence)
        if not isinstance(self.exclusions, tuple) or len(self.exclusions) > 10_000:
            raise MappingError("Exclusions must be an explicit tuple of at most 10000 entries")
        for exclusion in self.exclusions:
            if _network(exclusion).version != pool.version:
                raise MappingError("An exclusion must use the pool address family")


@dataclass(frozen=True)
class AddressMapping:
    """Record a proposed prefix translation and its caller-supplied provenance."""

    source: str = field(repr=False)
    destination: str = field(repr=False)
    collision_domain: str = field(repr=False)
    provenance: MappingProvenance = field(repr=False)

    def __post_init__(self) -> None:
        """Reject mappings that cannot preserve prefix size or avoid the supplied exclusions."""
        source = _network(self.source)
        destination = _network(self.destination)
        _require_label(self.collision_domain)
        if not isinstance(self.provenance, MappingProvenance):
            raise MappingError("Mapping provenance is required")
        pool = _network(self.provenance.pool)
        if source.version != destination.version or source.prefixlen != destination.prefixlen:
            raise MappingError("Source and destination must use the same address family and prefix length")
        if destination.version != pool.version:
            raise MappingError("Destination must be contained in the supplied pool")
        if int(destination.network_address) < int(pool.network_address) or int(destination.broadcast_address) > int(
            pool.broadcast_address
        ):
            raise MappingError("Destination must be contained in the supplied pool")
        if any(destination.overlaps(_network(exclusion)) for exclusion in self.provenance.exclusions):
            raise MappingError("Destination overlaps a supplied exclusion")

    @property
    def write_authorized(self) -> bool:
        """Deny writes because the record does not verify its provenance."""
        return False
