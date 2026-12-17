"""Check each privilege entry and keep the MSP grants that the response reports."""

from collections.abc import Mapping  # Accept one privilege entry as a read-only mapping

from src.interfaces.campus_clone.discovery.identity.schema.check_protocols import UuidCheck
from src.interfaces.campus_clone.discovery.identity.schema.errors import IdentityDiscoveryError
from src.interfaces.campus_clone.discovery.identity.schema.records import MspGrant

ROLES = frozenset({"admin", "helpdesk", "installer", "read", "write"})  # Roles that the identity API can report
SCOPES = frozenset({"msp", "org", "orggroup", "site", "sitegroup"})  # Scopes that the identity API can report


class PrivilegeRules:
    """Validate each privilege entry and keep the MSP grants without guessing a name or a role."""

    def __init__(self, identifiers: UuidCheck) -> None:
        """Store the UUID check that validates each MSP ID."""
        self._identifiers = identifiers  # Shared UUID check for each MSP ID

    def grants(self, privileges: list[object]) -> tuple[MspGrant, ...]:
        """Return validated MSP grants and reject malformed privilege entries."""
        grants: list[MspGrant] = []  # Validated MSP grants in response order
        seen: set[tuple[str, str]] = set()  # Pairs of MSP ID and role that already appeared
        for privilege in privileges:  # Check each privilege entry in response order
            if not isinstance(privilege, Mapping):  # Reject an entry that is not an object
                raise IdentityDiscoveryError("Mist identity has an invalid privilege")
            scope = privilege.get("scope")  # Scope decides whether the entry is an MSP grant
            role = privilege.get("role")  # Role must be one accepted name
            if not isinstance(scope, str) or scope not in SCOPES or not isinstance(role, str) or role not in ROLES:
                raise IdentityDiscoveryError("Mist identity has an invalid privilege")
            if scope != "msp":  # Skip organization and site scopes, which this reader does not use
                continue
            grant = self._grant(privilege)  # Validate the MSP ID, role, and name of this grant
            key = (grant.msp_id.lower(), grant.role)  # Case-insensitive key for the duplicate check
            if key in seen:  # Reject a repeated grant rather than guess which one applies
                raise IdentityDiscoveryError("Mist identity has a duplicate MSP grant")
            seen.add(key)  # Remember this pair for the duplicate check
            grants.append(grant)  # Keep the validated grant in the result
        return tuple(grants)

    def _grant(self, privilege: Mapping[object, object]) -> MspGrant:
        """Validate one MSP grant without guessing its name or role."""
        msp_id = self._identifiers.uuid(privilege.get("msp_id"), "MSP ID")  # Validate the MSP UUID
        role = privilege.get("role")  # Role is read again because this method checks it alone
        if not isinstance(role, str) or role not in ROLES:  # Reject a role that is not accepted
            raise IdentityDiscoveryError("Mist identity has an invalid MSP role")
        name = privilege.get("msp_name")  # Name is optional, so None means the response omits it
        if name is not None and (not isinstance(name, str) or not name.strip() or not name.isprintable()):
            raise IdentityDiscoveryError("Mist identity has an invalid MSP name")  # Reject blank or control text
        return MspGrant(msp_id=msp_id, role=role, name=name)  # Build the validated grant record
