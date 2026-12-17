"""Validate gateway BGP values and neighbor addresses without adding schema defaults."""

import ipaddress
from typing import ClassVar

from src.interfaces.campus_clone.planning.routing.gateway.errors import GatewayBgpError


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
        MAX_NAME_LENGTH: ClassVar[int] = 256  # Bound each policy or network name to a reviewable length
        MAX_LIST_ITEMS: ClassVar[int] = 10000  # Bound each network list to a reviewable size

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
        if kind == "label":  # Check one policy name
            return cls.label(value)
        if kind == "labels":  # Check one bounded list of names
            return cls.labels(value)
        if kind == "network_labels":  # Check one bounded list of network names without IP text
            return cls.network_labels(value)
        if not isinstance(value, int) or isinstance(value, bool):  # Reject strings, which can be unresolved variables
            return False
        minimum, maximum = cls.Limits.BOUNDS[kind]  # Read the documented range for this numeric kind
        return minimum <= value <= maximum

    @staticmethod
    def label(value: object) -> bool:
        """Accept only a bounded, printable, unpadded name without a variable marker."""
        return (
            isinstance(value, str)  # Require text, because a number is not a name
            and 0 < len(value) <= GatewayBgpValue.Limits.MAX_NAME_LENGTH  # Reject empty and oversized names
            and value == value.strip()  # Reject padding that changes the name
            and value.isprintable()  # Reject control characters in the name
            and "{{" not in value  # Reject an unresolved variable opening marker
            and "}}" not in value  # Reject an unresolved variable closing marker
        )

    @classmethod
    def labels(cls, value: object) -> bool:
        """Accept only a bounded list of valid names."""
        if not isinstance(value, list) or len(value) > cls.Limits.MAX_LIST_ITEMS:  # Bound the name list
            return False
        return all(cls.label(item) for item in value)  # Check each name in the list

    @classmethod
    def network_labels(cls, value: object) -> bool:
        """Accept only network names. Reject IP addresses and prefixes that this preview cannot translate."""
        if not isinstance(value, list) or not cls.labels(value):  # Reject a malformed list before inspecting its items
            return False
        return not any(GatewayAddress.is_ip_text(item) for item in value)  # Reject any IP text in the list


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

    @classmethod
    def is_ip_text(cls, value: str) -> bool:
        """Detect an IP address or a prefix. A slash marks a prefix, and a prefix is never translated here."""
        return "/" in value or cls.parse(value) is not None  # Treat any slash or parseable address as IP text
