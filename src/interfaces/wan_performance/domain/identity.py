"""Validate WAN entity identities before a caller uses their route values."""

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass


class IdentityValidator:
    """Validate opaque source identifiers without changing their values."""

    class IncompleteRowError(ValueError):
        """Report a source row with a missing required field, so the caller can exclude and expose it."""

    class AbsentRowError(LookupError):
        """Report a selected row that the current Mist window did not return, without naming its values."""

    IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    PEER_MAC_PATTERN = re.compile(r"^(?:(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}|[0-9A-Fa-f]{12})$")

    @classmethod
    def identifier(cls, value: str, field_name: str) -> str:
        """Reject empty, unsafe, or oversized opaque source identifiers."""
        if not isinstance(value, str) or not cls.IDENTIFIER_PATTERN.fullmatch(value):
            raise ValueError(f"{field_name} must contain 1 through 128 safe characters.")
        if value in {".", ".."}:
            raise ValueError(f"{field_name} cannot be a path component.")
        return value

    @classmethod
    def peer_mac(cls, value: str) -> str:
        """Validate compact or colon-separated MACs without changing source values."""
        if not isinstance(value, str) or not cls.PEER_MAC_PATTERN.fullmatch(value):
            raise ValueError("peer_mac must use 12 hexadecimal digits or six colon-separated hexadecimal octets.")
        return value

    @staticmethod
    def is_missing(value: object) -> bool:
        """Treat an absent or blank source value as missing, which is distinct from an invalid value."""
        return value is None or (isinstance(value, str) and not value.strip())  # Blank text counts as absent.


@dataclass(frozen=True, slots=True)
class SiteIdentity:
    """Keep organization and site values together as one site identity."""

    org_id: str
    site_id: str

    def __post_init__(self) -> None:
        """Validate both parent values before constructing a site identity."""
        IdentityValidator.identifier(self.org_id, "org_id")
        IdentityValidator.identifier(self.site_id, "site_id")

    @property
    def natural_key(self) -> tuple[str, str]:
        """Return the source identity without adding a generated key."""
        return self.org_id, self.site_id

    def to_dict(self) -> dict[str, str]:
        """Return JSON-compatible source identity values."""
        return {"org_id": self.org_id, "site_id": self.site_id}


@dataclass(frozen=True, slots=True)
class GatewayIdentity:
    """Keep an opaque gateway value within its verified site context."""

    site: SiteIdentity
    gateway_id: str

    def __post_init__(self) -> None:
        """Validate the gateway value before route or storage use."""
        IdentityValidator.identifier(self.gateway_id, "gateway_id")

    @property
    def natural_key(self) -> tuple[str, str, str]:
        """Return the organization, site, and original gateway values."""
        return (*self.site.natural_key, self.gateway_id)

    def to_dict(self) -> dict[str, str]:
        """Return JSON-compatible identity values with their parent context."""
        return {**self.site.to_dict(), "gateway_id": self.gateway_id}

    @classmethod
    def from_stats_row(cls, row: Mapping[str, object], org_id: str) -> GatewayIdentity:
        """Build a gateway identity from verified organization-stat fields."""
        if IdentityValidator.is_missing(row.get("org_id")):  # No tenant, no record.
            raise IdentityValidator.IncompleteRowError(  # Exclude the row instead of guessing.
                "WAN row organization is missing."
            )
        if row.get("org_id") != org_id:  # A present foreign tenant must stay fatal.
            raise ValueError("WAN row organization does not match the selected organization.")
        site_id, gateway_id = row.get("site_id"), row.get("mac")  # Read the gateway fields once.
        if IdentityValidator.is_missing(site_id) or IdentityValidator.is_missing(gateway_id):  # Missing gateway fields.
            raise IdentityValidator.IncompleteRowError(  # Exclude the row.
                "WAN gateway stats require site_id and mac values."
            )
        if not isinstance(site_id, str) or not isinstance(gateway_id, str):  # Reject malformed present values.
            raise ValueError("WAN gateway stats require site_id and mac strings.")
        return cls(SiteIdentity(org_id, site_id), gateway_id)  # Build the verified gateway identity.


@dataclass(frozen=True, slots=True)
class CircuitIdentity:
    """Keep the exact WAN port name under its gateway identity."""

    gateway: GatewayIdentity
    port_name: str

    def __post_init__(self) -> None:
        """Validate the port name while retaining its slash separators."""
        if not isinstance(self.port_name, str) or not self.port_name.strip():
            raise ValueError("port_name must contain a non-empty source value.")
        if len(self.port_name) > 128 or any(ord(character) < 32 for character in self.port_name):
            raise ValueError("port_name must contain at most 128 printable characters.")
        if any(part in {".", ".."} for part in self.port_name.split("/")):
            raise ValueError("port_name cannot contain a path traversal component.")

    @property
    def natural_key(self) -> tuple[str, str, str, str]:
        """Return the full parent path and exact port name."""
        return (*self.gateway.natural_key, self.port_name)

    def to_dict(self) -> dict[str, str]:
        """Return JSON-compatible identity values with their parent context."""
        return {**self.gateway.to_dict(), "port_name": self.port_name}


@dataclass(frozen=True, slots=True)
class PeerPathIdentity:
    """Keep peer paths separate by their explicit tunnel identity."""

    gateway: GatewayIdentity
    port_name: str
    peer_port_id: str
    peer_mac: str
    tunnel_identity: str

    def __post_init__(self) -> None:
        """Validate peer fields without deriving an unverified tunnel key."""
        CircuitIdentity(self.gateway, self.port_name)
        CircuitIdentity(self.gateway, self.peer_port_id)
        IdentityValidator.peer_mac(self.peer_mac)
        IdentityValidator.identifier(self.tunnel_identity, "tunnel_identity")

    @property
    def natural_key(self) -> tuple[str, str, str, str, str, str, str]:
        """Return each parent and peer-path identity value."""
        return (
            *self.gateway.natural_key,
            self.port_name,
            self.peer_port_id,
            self.peer_mac,
            self.tunnel_identity,
        )

    def to_dict(self) -> dict[str, str]:
        """Return JSON-compatible identity values with their parent context."""
        return {
            **self.gateway.to_dict(),
            "port_name": self.port_name,
            "peer_port_id": self.peer_port_id,
            "peer_mac": self.peer_mac,
            "tunnel_identity": self.tunnel_identity,
        }

    @classmethod
    def from_stats_row(cls, row: Mapping[str, object], org_id: str) -> PeerPathIdentity:
        """Build a full path key from the fields every returned peer row carries.

        The optional remote site is not part of the key, because the API does not guarantee it.
        """
        gateway = GatewayIdentity.from_stats_row(row, org_id)  # Validate the gateway fields before the path fields.
        path_fields = [row.get(name) for name in ("peer_port_id", "type")]  # Read the remote path fields.
        port_name = row.get("port_id")  # Local port that carries this peer path.
        peer_port_id = row.get("peer_port_id")  # Remote port of this peer path.
        peer_mac = row.get("peer_mac")  # Remote router MAC of this peer path.
        required = (*path_fields, port_name, peer_mac)  # Every field that the path identity needs.
        if any(IdentityValidator.is_missing(value) for value in required):  # Exclude a row with a missing field.
            raise IdentityValidator.IncompleteRowError(  # Mark the row incomplete.
                "WAN peer path requires peer_port_id, type, port_id, and peer_mac."
            )
        if not all(isinstance(value, str) for value in path_fields):  # Reject malformed remote path values.
            raise ValueError("WAN peer path fields must be strings.")
        if not isinstance(port_name, str) or not isinstance(peer_port_id, str):  # Narrow the ports.
            raise ValueError("WAN peer stats require port_id and peer_port_id strings.")
        if not isinstance(peer_mac, str):  # Narrow the peer MAC before the identity is built.
            raise ValueError("WAN peer stats require a peer_mac string.")
        return cls(  # Build the identity with a hash of the remote path fields as the tunnel key.
            gateway,
            port_name,
            peer_port_id,
            peer_mac,
            hashlib.sha256(json.dumps(path_fields).encode()).hexdigest(),
        )

    @classmethod
    def try_from_stats_row(cls, row: Mapping[str, object], org_id: str) -> PeerPathIdentity | None:
        """Return the full path key, or None when the source row lacks a required field."""
        try:  # Attempt the strict identity build first.
            return cls.from_stats_row(row, org_id)
        except IdentityValidator.IncompleteRowError:  # Only a missing field becomes None. Other errors stay fatal.
            return None
