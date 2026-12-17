"""Field checks for the MSP ID, the organization IDs, the names, and the group IDs."""

import re  # Check identifier formats before an identifier reaches a URL path

from src.interfaces.campus_clone.discovery.msp_orgs.schema.errors import MspOrgDiscoveryError

UUID_PATTERN = re.compile(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")  # Mist ID format: 8-4-4-4-12 hex


class FieldRules:
    """Check one field from the request or the response. Each check raises MspOrgDiscoveryError."""

    @staticmethod
    def require_uuid(field_name: str, value: object) -> str:
        """Return the value when it is a UUID string. Field names are safe to show to operators."""
        if not isinstance(value, str):  # Reject every value that is not text
            raise MspOrgDiscoveryError(f"{field_name} must be a string")
        if UUID_PATTERN.fullmatch(value) is None:  # Reject text that is not a UUID
            raise MspOrgDiscoveryError(f"{field_name} must be a UUID")
        return value

    @staticmethod
    def require_text(field_name: str, value: object) -> str:
        """Return the value when it is a nonblank string of printable characters."""
        if not isinstance(value, str):  # Reject every value that is not text
            raise MspOrgDiscoveryError(f"{field_name} must be a string")
        if not value.strip() or not value.isprintable():  # Reject blank text and control characters
            raise MspOrgDiscoveryError(f"{field_name} must be nonblank printable text")
        return value
