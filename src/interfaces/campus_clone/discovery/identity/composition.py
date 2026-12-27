"""Wire identity discovery from its concrete checks and the Mist SDK identity read.

This is the only module that names the concrete rules, validator, and reader together. The SDK read
function is the default, and a test can pass a fake read function.
"""

from mistapi.api.v1.self import self as self_api

from src.interfaces.campus_clone.discovery.identity.behavior.reader import IdentityDiscovery
from src.interfaces.campus_clone.discovery.identity.behavior.response_validator import IdentityResponseValidator
from src.interfaces.campus_clone.discovery.identity.rules.identifiers import IdentifierRules
from src.interfaces.campus_clone.discovery.identity.rules.privileges import PrivilegeRules
from src.interfaces.campus_clone.discovery.identity.schema.read_protocols import SelfReader


class IdentityDiscoveryComposition:
    """Build the identity reader from its default collaborators around one read function."""

    def __init__(self, reader: SelfReader = self_api.getSelf) -> None:
        """Store the read function that the request uses. The default is the Mist SDK call."""
        self._reader = reader  # Read-only function that sends the single GET /api/v1/self request

    def discovery(self) -> IdentityDiscovery:
        """Return an identity reader that uses freshly composed collaborators."""
        identifiers = IdentifierRules()  # Shared UUID check for the administrator ID and each MSP ID
        privileges = PrivilegeRules(identifiers)  # Privilege check that uses the shared UUID check
        validator = IdentityResponseValidator(privileges, identifiers)  # Validator for status, administrator, grants
        return IdentityDiscovery(self._reader, validator)
