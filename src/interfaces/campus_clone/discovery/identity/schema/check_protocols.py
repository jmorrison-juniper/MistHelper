"""Protocols for each check that the reader, the validator, and the rules call."""

from typing import Protocol  # Describe each injectable check without naming its class

from src.interfaces.campus_clone.discovery.identity.schema.records import IdentityResult, MspGrant


class UuidCheck(Protocol):
    """Check one UUID value from the response or the request."""

    def uuid(self, value: object, label: str) -> str:
        """Return the value when it is a UUID string. Raise IdentityDiscoveryError otherwise."""


class PrivilegeCheck(Protocol):
    """Check the privilege list and return the MSP grants that it reports."""

    def grants(self, privileges: list[object]) -> tuple[MspGrant, ...]:
        """Return validated MSP grants. Raise IdentityDiscoveryError for a malformed entry."""


class IdentityResponseCheck(Protocol):
    """Validate one identity response and convert it into a result."""

    def parse(self, response: object) -> IdentityResult:
        """Return the identity result. Raise IdentityDiscoveryError when required evidence is absent."""
