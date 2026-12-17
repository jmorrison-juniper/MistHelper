"""Validate gateway BGP values and neighbor addresses without adding schema defaults."""

import ipaddress
from typing import ClassVar

from src.interfaces.campus_clone.planning.routing.gateway.errors import GatewayBgpError
from src.interfaces.campus_clone.planning.routing.schema import NetworkReferenceNames


class GatewayBgpValue:
    """Validate the supported gateway BGP values against the documented Mist limits."""

    class Limits:
        """Keep the documented value bounds separate from validation behavior."""

        BOUNDS: ClassVar[dict[str, tuple[int, int]]] = {
            "local_as": (1, 4294967295),  # Mist local AS range for via=lan
            "asn": (1, 4294967294),  # Mist neighbor AS range
            "hold": (0, 65535),  # Mist hold time range in seconds, where 0 disables keepalives
            "graceful": (0, 4095),  # Mist graceful restart range, where 0 disables restart
            "bfd": (1, 255000),  # Mist BFD minimum interval range in milliseconds
            "multiplier": (1, 255),  # Mist BFD multiplier range
            "ttl": (0, 255),  # Mist multihop TTL range, where 0 means directly connected
        }
        NULLABLE: ClassVar[frozenset[str]] = frozenset({"bfd", "multiplier"})  # Only these BFD values allow null

    @classmethod
    def valid(cls, value: object, kind: str) -> bool:
        """Check one supported value against its kind and documented limits."""
        if value is None:  # Null means unset, which the schema allows for BFD values only
            return kind in cls.Limits.NULLABLE
        if kind == "bool":  # Require a real boolean, because an integer is not a valid flag
            return isinstance(value, bool)
        if kind == "via":  # Support only the LAN transport in this preview
            return value == "lan"
        if kind == "type":  # Use the two session types that the schema defines
            return value in ("internal", "external")
        name_checks = {
            "label": NetworkReferenceNames.label,
            "labels": NetworkReferenceNames.labels,
            "network_labels": NetworkReferenceNames.network_labels,
        }
        if kind in name_checks:
            return name_checks[kind](value)
        if not isinstance(value, int) or isinstance(value, bool):  # Reject strings, which can be unresolved variables
            return False
        minimum, maximum = cls.Limits.BOUNDS[kind]  # Read the documented range for this numeric kind
        return minimum <= value <= maximum


class GatewayAddress:
    """Parse and validate gateway BGP neighbor address text."""

    @staticmethod
    def parse(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
        """Parse address text and return None so no parser exception keeps source context."""
        try:
            return ipaddress.ip_address(value)  # Parse the address with the standard library
        except ValueError:
            return None  # Signal a malformed address to the caller without keeping the exception

    @classmethod
    def address(cls, value: object) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
        """Accept only canonical, unscoped address text."""
        if not isinstance(value, str) or "%" in value:  # Reject a non-text key and a scoped address
            raise GatewayBgpError.reject("Invalid gateway BGP neighbor address.")
        parsed = cls.parse(value)  # Parse the text without raising here
        if parsed is None or str(parsed) != value:  # Reject malformed and non-canonical text
            raise GatewayBgpError.reject("Invalid gateway BGP neighbor address.")
        return parsed
