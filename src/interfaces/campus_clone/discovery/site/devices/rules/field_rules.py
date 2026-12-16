"""Field checks for identifiers and device types. Each check raises SiteDeviceInventoryError on failure."""

import re  # Check identifier and type formats before any value is used

from src.interfaces.campus_clone.discovery.site.devices.schema.errors import SiteDeviceInventoryError

UUID_PATTERN = re.compile(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")  # Mist ID format: 8-4-4-4-12 hex
TYPE_PATTERN = re.compile(r"[a-z][a-z0-9_-]{0,31}")  # Device type: lowercase word, at most 32 characters


class FieldRules:
    """Check one value from the request or the response. Field names are safe to show to operators."""

    @staticmethod
    def require_uuid(field_name: str, value: object) -> str:
        """Return the value when it is a UUID string."""
        if not isinstance(value, str):  # Reject every value that is not text, including a missing value
            raise SiteDeviceInventoryError(f"{field_name} must be a string")
        if UUID_PATTERN.fullmatch(value) is None:  # Reject text that is not a UUID
            raise SiteDeviceInventoryError(f"{field_name} must be a UUID")
        return value

    @staticmethod
    def require_device_type(field_name: str, value: object) -> str:
        """Return the value when it is a lowercase device type token."""
        if not isinstance(value, str) or TYPE_PATTERN.fullmatch(value) is None:  # Reject any other form
            raise SiteDeviceInventoryError(f"{field_name} must be a lowercase device type token")
        return value
