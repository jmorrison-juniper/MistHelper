"""Typed records for the identity read result and the MSP grants."""

from __future__ import annotations

from dataclasses import dataclass  # Freeze each record after validation

from src.interfaces.campus_clone.discovery.identity.schema.errors import IdentityDiscoveryError


@dataclass(frozen=True)
class MspGrant:
    """Record an MSP scope and role without asserting destination access."""

    msp_id: str  # Validated UUID of the MSP that the grant names
    role: str  # Role name from the accepted role list
    name: str | None  # MSP name as reported, or None when the response omits it

    @staticmethod
    def names(grants: tuple[MspGrant, ...]) -> dict[str, str | None]:
        """Group roles in discovery order without choosing between conflicting MSP names."""
        names: dict[str, str | None] = {}
        for grant in grants:
            key = grant.msp_id.lower()
            previous = names.get(key)
            if previous is not None and grant.name is not None and previous != grant.name:
                raise IdentityDiscoveryError("Mist identity has conflicting MSP names")
            names[key] = previous if previous is not None else grant.name
        return names


@dataclass(frozen=True)
class IdentityResult:
    """Record the identity and grants reported by one response."""

    admin_id: str  # Validated administrator UUID from the response
    grants: tuple[MspGrant, ...]  # Validated MSP grants from the privilege list
    not_proven: tuple[str, ...] = (  # Limits that one identity response cannot prove
        "operator session binding",
        "inventory completeness",
        "destination authorization",
        "write safety",
    )
