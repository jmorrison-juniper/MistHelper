"""Field checks for one site request or response value. Each check raises SiteDiscoveryError."""

import re  # Check identifier and name formats before any value is used

from src.interfaces.campus_clone.discovery.site.site_list.schema.errors import SiteDiscoveryError

UUID_PATTERN = re.compile(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")  # Mist ID format: 8-4-4-4-12 hex


class FieldRules:
    """Check one value from the request or the response. Each check raises SiteDiscoveryError."""

    @staticmethod
    def require_uuid(field_name: str, value: object) -> str:
        """Return the value when it is a UUID string. Field names are safe to show to operators."""
        if not isinstance(value, str):
            raise SiteDiscoveryError(f"{field_name} must be a string")
        if UUID_PATTERN.fullmatch(value) is None:  # Reject text that is not a UUID
            raise SiteDiscoveryError(f"{field_name} must be a UUID")
        return value

    @staticmethod
    def optional_text(field_name: str, value: object) -> str | None:
        """Return None for a missing name, or the name when it is printable text."""
        if value is None:  # A site name is optional, so a missing name stays None
            return None
        if not isinstance(value, str) or not value.isprintable():  # Reject a name that is not printable text
            raise SiteDiscoveryError(f"{field_name} must be printable text when present")
        return value
