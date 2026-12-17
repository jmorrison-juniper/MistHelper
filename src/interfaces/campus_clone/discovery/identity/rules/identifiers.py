"""Check UUID text without exposing a rejected value."""

import re  # Match the strict UUID text layout

from src.interfaces.campus_clone.discovery.identity.schema.errors import IdentityDiscoveryError

UUID_PATTERN = re.compile(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")  # Canonical 8-4-4-4-12 UUID layout


class IdentifierRules:
    """Validate UUID strings for the administrator ID and each MSP ID."""

    def uuid(self, value: object, label: str) -> str:
        """Return a UUID without exposing a rejected value."""
        if not isinstance(value, str) or UUID_PATTERN.fullmatch(value) is None:  # Reject a non-string or a bad layout
            raise IdentityDiscoveryError(f"Mist identity has an invalid {label}")  # Name the field, not its value
        return value
