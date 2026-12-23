"""Check identifiers and the scope filter that the EVPN request and response schemas carry."""

from __future__ import annotations

from ..foundation.codes import FOR_SITE_VALUES, UUID_PATTERN
from ..foundation.errors import EvpnDiscoveryError


class IdentifierRules:
    """Check identifiers and the scope filter. Each check raises EvpnDiscoveryError on failure."""

    @staticmethod
    def require_uuid(field_name: str, value: object) -> str:
        """Return the value when it is a UUID string. Field names are safe to show to operators."""
        if not isinstance(value, str):  # Reject every value that is not text, including a missing value
            raise EvpnDiscoveryError(f"{field_name} must be a string")
        if UUID_PATTERN.fullmatch(value) is None:  # Reject text that is not a UUID
            raise EvpnDiscoveryError(f"{field_name} must be a UUID")
        return value

    @staticmethod
    def require_scope(value: object) -> str:
        """Return the scope filter when it is one of the values that the list endpoint accepts."""
        if not isinstance(value, str) or value not in FOR_SITE_VALUES:  # Reject every value outside the enum
            raise EvpnDiscoveryError("for_site must be one of any, false, or true")
        return value
