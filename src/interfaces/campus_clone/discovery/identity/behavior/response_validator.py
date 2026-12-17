"""Validate the status, the administrator ID, and the privilege list of one identity response."""

from collections.abc import Mapping  # Read the response data as a mapping without a concrete type

from src.interfaces.campus_clone.discovery.identity.schema.check_protocols import PrivilegeCheck, UuidCheck
from src.interfaces.campus_clone.discovery.identity.schema.errors import IdentityDiscoveryError
from src.interfaces.campus_clone.discovery.identity.schema.records import IdentityResult


class IdentityResponseValidator:
    """Validate one identity response before any identity is reported."""

    def __init__(self, privileges: PrivilegeCheck, identifiers: UuidCheck) -> None:
        """Store the injected privilege check and the UUID check."""
        self._privileges = privileges  # Check that converts the privilege list into MSP grants
        self._identifiers = identifiers  # Check that validates the administrator UUID

    def parse(self, response: object) -> IdentityResult:
        """Validate status, administrator ID, and the privilege list."""
        status = getattr(response, "status_code", None)  # Read the HTTP status without trusting the type
        if isinstance(status, bool) or not isinstance(status, int) or status != 200:  # Require exactly HTTP 200
            raise IdentityDiscoveryError("Mist identity request did not return HTTP 200")
        data = getattr(response, "data", None)  # Read the response body without trusting the type
        if not isinstance(data, Mapping):  # Reject a body that is not an object
            raise IdentityDiscoveryError("Mist identity response must be an object")
        admin_id = self._identifiers.uuid(data.get("admin_id"), "administrator ID")  # Validate the administrator UUID
        privileges = data.get("privileges")  # Privilege list decides which MSP grants the response reports
        if not isinstance(privileges, list):  # Reject a missing or non-list privilege field
            raise IdentityDiscoveryError("Mist identity privileges must be a list")
        return IdentityResult(admin_id=admin_id, grants=self._privileges.grants(privileges))
