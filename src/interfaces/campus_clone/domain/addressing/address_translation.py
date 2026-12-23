"""Translate production IP addresses and subnets into lab prefixes.

A mapping pairs one source prefix with one destination prefix of the same
IP version and the same prefix length. A translation keeps the host offset
or the subnet offset unchanged. The module allocates no address, writes no
state, and never guesses a mapping.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


class AddressTranslationError(ValueError):
    """Raised when an input or a prefix mapping breaks a translation rule."""


def _reject_scope(text: str) -> None:
    """Reject an IPv6 zone identifier because a zone is local to one host."""
    if "%" in text:  # A zone index such as "%eth0" cannot map to a lab prefix
        raise AddressTranslationError("scoped IPv6 input is not supported")


def _parse_canonical_address(text: str) -> IPAddress:
    """Parse one IPv4 or IPv6 address that already uses canonical text."""
    if not isinstance(text, str):  # Only text input is accepted, so no guessing of types
        raise AddressTranslationError(f"address must be a string, got {type(text).__name__}")
    _reject_scope(text)  # Scoped IPv6 is rejected before parsing
    address: IPAddress | None
    try:
        address = ipaddress.ip_address(text)  # Parse the text as IPv4 or IPv6
    except ValueError:
        address = None
    if address is None:
        raise AddressTranslationError("malformed address")
    if str(address) != text:  # Reject uppercase hex, zero padding, and other non-canonical forms
        raise AddressTranslationError("address is not canonical")
    return address


def _parse_canonical_network(text: str) -> IPNetwork:
    """Parse one IPv4 or IPv6 prefix that already uses canonical text."""
    if not isinstance(text, str):  # Only text input is accepted, so no guessing of types
        raise AddressTranslationError(f"network must be a string, got {type(text).__name__}")
    _reject_scope(text)  # Scoped IPv6 is rejected before parsing
    network: IPNetwork | None
    try:
        network = ipaddress.ip_network(text, strict=True)  # Reject host bits set below the prefix
    except ValueError:
        network = None
    if network is None:
        raise AddressTranslationError("malformed or host-bit network")
    if str(network) != text:  # Reject dotted masks, uppercase hex, and other non-canonical forms
        raise AddressTranslationError("network is not canonical")
    return network


@dataclass(frozen=True, repr=False)
class AddressTranslation:
    """Immutable mapping from one source prefix to one destination prefix."""

    source_prefix: str
    destination_prefix: str

    def __post_init__(self) -> None:
        """Validate the types, the IP version, and the prefix length of both prefixes."""
        source = _parse_canonical_network(self.source_prefix)
        destination = _parse_canonical_network(self.destination_prefix)
        if source.version != destination.version:  # Cross-family mapping is not allowed
            raise AddressTranslationError("source and destination use different IP versions")
        if source.prefixlen != destination.prefixlen:  # Sizes must match for a 1-to-1 offset
            raise AddressTranslationError(f"prefix lengths differ: /{source.prefixlen} and /{destination.prefixlen}")

    def translate_address(self, address: str) -> str:
        """Translate one canonical address that lies inside the source prefix."""
        parsed = _parse_canonical_address(address)  # Validate the text before any arithmetic
        source = _parse_canonical_network(self.source_prefix)
        destination = _parse_canonical_network(self.destination_prefix)
        if parsed.version != source.version:  # Reject an address from the other IP family
            raise AddressTranslationError("address does not match the mapping IP version")
        if parsed not in source:  # Reject any address outside the source prefix
            raise AddressTranslationError("address is outside source prefix")
        offset = int(parsed) - int(source.network_address)  # Host offset inside the source prefix
        return str(destination.network_address + offset)  # Apply the same offset to the lab prefix

    def translate_subnet(self, subnet: str) -> str:
        """Translate one canonical subnet that lies wholly inside the source prefix."""
        parsed = _parse_canonical_network(subnet)  # Validate the subnet text before any arithmetic
        source = _parse_canonical_network(self.source_prefix)
        destination = _parse_canonical_network(self.destination_prefix)
        # Narrow both networks to one family so subnet_of receives a matching type
        if isinstance(parsed, ipaddress.IPv4Network) and isinstance(source, ipaddress.IPv4Network):
            is_inside = parsed.subnet_of(source)  # True when the IPv4 subnet lies wholly in the source
        elif isinstance(parsed, ipaddress.IPv6Network) and isinstance(source, ipaddress.IPv6Network):
            is_inside = parsed.subnet_of(source)  # True when the IPv6 subnet lies wholly in the source
        else:  # Reject a subnet from the other IP family
            raise AddressTranslationError("subnet does not match the mapping IP version")
        if parsed.prefixlen < source.prefixlen:  # A larger subnet cannot fit in the source prefix
            raise AddressTranslationError("subnet is larger than source prefix")
        if not is_inside:  # Reject a subnet that is outside the source prefix
            raise AddressTranslationError("subnet is outside source prefix")
        offset = int(parsed.network_address) - int(source.network_address)  # Offset of the subnet base
        translated_base = destination.network_address + offset  # Same offset in the lab prefix
        return str(ipaddress.ip_network(f"{translated_base}/{parsed.prefixlen}", strict=True))  # Keep the subnet length
