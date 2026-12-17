"""Validate network reference names without assuming their dependencies exist."""

import ipaddress


class NetworkReferenceNames:
    """Validate bounded names and reject addresses that need translation."""

    @staticmethod
    def label(value: object) -> bool:
        """Accept a printable, unpadded name without a variable marker."""
        return (
            isinstance(value, str)
            and 0 < len(value) <= 256
            and value == value.strip()
            and value.isprintable()
            and "{{" not in value
            and "}}" not in value
        )

    @classmethod
    def labels(cls, value: object) -> bool:
        """Accept a bounded list of valid names."""
        return isinstance(value, list) and len(value) <= 10000 and all(cls.label(item) for item in value)

    @classmethod
    def network_labels(cls, value: object) -> bool:
        """Reject addresses and prefixes that this reference list cannot translate."""
        if not isinstance(value, list) or not cls.labels(value):
            return False
        return not any(cls._is_address(item) for item in value)

    @staticmethod
    def _is_address(value: str) -> bool:
        """Treat prefixes and parseable addresses as address-bearing values."""
        if "/" in value:
            return True
        try:
            ipaddress.ip_address(value)
        except ValueError:
            return False
        return True


class NetworkAccessFields:
    """Validate only address-free access settings for incomplete previews."""

    @staticmethod
    def valid(source: dict[str, object]) -> bool:
        """Reject unknown fields and implicit conversions in access objects."""
        allowed = {
            "internal_access": {"enabled"},
            "internet_access": {"enabled", "restricted", "create_simple_service_policy"},
        }
        for key, fields in allowed.items():
            if key not in source:
                continue
            value = source[key]
            if not isinstance(value, dict) or set(value) - fields:
                return False
            if any(type(setting) is not bool for setting in value.values()):
                return False
        return True
