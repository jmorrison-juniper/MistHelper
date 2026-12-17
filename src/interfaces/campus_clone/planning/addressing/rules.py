"""Define the planning errors and the shared rules that schemas and the rebuilder both apply.

The rules fail closed. Each message names a field label or a rule, and it never echoes the rejected value.
The module imports no sibling, so schemas and the rebuilder depend on the rules and not on each other.
"""

from __future__ import annotations

import ipaddress
from typing import TypeVar

MAX_PROTECTED_PREFIXES = 10_000
ItemT = TypeVar("ItemT")


class AddressPlanningError(ValueError):
    """Report invalid planning input or a pool that cannot hold the source prefix."""


class AddressPoolExhaustedError(AddressPlanningError):
    """Report a pool with no free candidate of the requested prefix length."""


class SchemaRules:
    """Check CIDR text, routing scope keys, and protected inventories."""

    @classmethod
    def parse_canonical_cidr(cls, cidr: object, label: str) -> ipaddress.IPv4Network | ipaddress.IPv6Network:
        """Return the parsed network for a canonical CIDR, or raise a value-free AddressPlanningError."""
        if not isinstance(cidr, str):
            raise AddressPlanningError(f"{label} must be text")
        if "%" in cidr:
            raise AddressPlanningError(f"{label} must not carry an IPv6 scope")
        if "/" not in cidr:
            raise AddressPlanningError(f"{label} must include a prefix length")
        network = cls._try_parse_network(cidr)  # Parse outside any except block so no chain is created
        if network is None:
            raise AddressPlanningError(f"{label} is not a valid CIDR")
        if str(network) != cidr:
            raise AddressPlanningError(f"{label} is not canonical")
        return network

    @staticmethod
    def validate_collision_domain(collision_domain: object) -> str:
        """Return the collision domain key when it is exact, printable, nonblank text."""
        if not isinstance(collision_domain, str) or not collision_domain.strip():
            raise AddressPlanningError("Collision domain must be nonblank text")
        if not collision_domain.isprintable():
            raise AddressPlanningError("Collision domain must contain printable text")
        if collision_domain != collision_domain.strip():  # Keep the key exact for routing scope matching
            raise AddressPlanningError("Collision domain must not have surrounding spaces")
        return collision_domain

    @staticmethod
    def require_protected_items(value: object, item_type: type[ItemT]) -> tuple[ItemT, ...]:
        """Return the inventory as a tuple, or raise when it is not an explicit, bounded collection."""
        if not isinstance(value, (list, tuple)):  # Missing inventory is never inferred as empty
            raise AddressPlanningError("Protected prefixes must be an explicit list or tuple, use () for none")
        if len(value) > MAX_PROTECTED_PREFIXES:
            raise AddressPlanningError(f"Protected prefix count {len(value)} exceeds {MAX_PROTECTED_PREFIXES}")
        for item in value:
            if not isinstance(item, item_type):
                raise AddressPlanningError(f"Protected prefixes must be {item_type.__name__} values")
        return tuple(value)

    @staticmethod
    def _try_parse_network(cidr: str) -> ipaddress.IPv4Network | ipaddress.IPv6Network | None:
        """Return the strict network, or None. The parser message is dropped because it can echo input."""
        try:
            return ipaddress.ip_network(cidr, strict=True)
        except ValueError:
            return None  # Return no value so no parser exception can chain into a traceback
