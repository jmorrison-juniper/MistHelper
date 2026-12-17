"""Operator identity read from the Mist ``/api/v1/self`` response.

The identity is the only source of operator authority. A browser cookie never
carries it, so the portal builds it here from a verified Mist payload.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from src.mist.access.auth.operator.identity.errors import OperatorAuthenticationError  # Shared error type

SESSION_EXPIRY_MIN_MINUTES = 10  # Verified Mist admin schema minimum, in minutes (session_expiry)
SESSION_EXPIRY_MAX_MINUTES = 20160  # Verified Mist admin schema maximum, in minutes (session_expiry)
SESSION_LIFETIME_MIN_SECONDS = SESSION_EXPIRY_MIN_MINUTES * 60  # Same lower bound after conversion to seconds
SESSION_LIFETIME_MAX_SECONDS = SESSION_EXPIRY_MAX_MINUTES * 60  # Same upper bound after conversion to seconds


@dataclass(frozen=True)
class OperatorIdentity:
    """Verified Mist account of one operator and the organizations it may reach."""

    mist_user_id: str  # Stable Mist user UUID, the key for audit and ownership
    email: str  # Login email reported by Mist, shown to the operator
    org_roles: dict[str, str] = field(default_factory=dict)  # Maps each permitted org_id to its role
    msp_operator: bool = False  # True only when Mist reports an MSP-scoped privilege for this account
    session_lifetime_seconds: int | None = None  # Profile lifetime in seconds, None when Mist reports none

    def has_org(self, org_id: str) -> bool:
        """Return True when the verified privileges include ``org_id``."""
        return org_id in self.org_roles  # Membership test against the verified privilege list


def _is_whole_number(value: Any) -> bool:
    """Return True for an integer that is not a bool, because a bool is an int in Python."""
    return isinstance(value, int) and not isinstance(value, bool)  # Bool is excluded on purpose


def session_lifetime_from_profile(payload: dict[str, Any]) -> int | None:
    """Return the profile session lifetime in seconds. None when absent. Raise when present and malformed.

    Mist reports ``session_expiry`` in minutes (admin schema, minimum 10, maximum 20160). It is converted once here.
    """
    if "session_expiry" not in payload:  # Absent means the configured TTL applies
        return None  # No profile cap
    minutes = payload["session_expiry"]  # Present value, which must be a whole number of minutes
    if not _is_whole_number(minutes) or not SESSION_EXPIRY_MIN_MINUTES <= minutes <= SESSION_EXPIRY_MAX_MINUTES:
        raise OperatorAuthenticationError("Mist self session_expiry is outside the verified range")  # No value echoed
    return int(minutes) * 60  # Convert the verified minutes to seconds


def validated_session_lifetime_seconds(value: Any) -> int:
    """Check a lifetime already in seconds, as the worker reply carries it. Raise when it is out of range."""
    if not _is_whole_number(value) or not SESSION_LIFETIME_MIN_SECONDS <= value <= SESSION_LIFETIME_MAX_SECONDS:
        raise OperatorAuthenticationError("Operator session lifetime is outside the verified range")  # No value echoed
    return int(value)  # A whole number of seconds inside the verified range


def identity_from_self_payload(payload: dict[str, Any]) -> OperatorIdentity:
    """Build an identity from a Mist self payload and reject an incomplete one."""
    user_id = payload.get("id")  # Mist user UUID, required for every audit record
    if not isinstance(user_id, str) or not user_id.strip():  # Reject a missing or blank id
        raise OperatorAuthenticationError("Mist self response has no user id")  # Fail closed
    email = payload.get("email")  # Login email, required to label the operator session
    if not isinstance(email, str) or not email.strip():  # Reject a missing or blank email
        raise OperatorAuthenticationError("Mist self response has no email")  # Fail closed
    privileges = payload.get("privileges", [])  # Org privileges; an absent list grants no org
    if not isinstance(privileges, list):  # Reject a malformed list rather than guess
        raise OperatorAuthenticationError("Mist self privileges are not a list")  # Fail closed
    return OperatorIdentity(
        mist_user_id=user_id.strip(),  # Trim stray whitespace from the id
        email=email.strip(),  # Trim stray whitespace from the email
        org_roles=_collect_org_roles(privileges),  # Keep only the usable org entries
        msp_operator=_has_msp_scope(privileges),  # MSP evidence, false unless Mist reports it
        session_lifetime_seconds=session_lifetime_from_profile(payload),  # Malformed profile value refuses here
    )


def _has_msp_scope(privileges: list[Any]) -> bool:
    """Return True when a privilege has scope "msp" and a non-blank msp_id, as the Mist admin schema requires."""
    return any(
        isinstance(entry, dict)
        and entry.get("scope") == "msp"
        and isinstance(entry.get("msp_id"), str)
        and bool(entry["msp_id"].strip())
        for entry in privileges
    )  # One complete MSP entry is enough


def _collect_org_roles(privileges: list[Any]) -> dict[str, str]:
    """Map each organization grant to its role. Only entries with scope "org" name an organization."""
    org_roles: dict[str, str] = {}  # Result map, filled from valid entries only
    for entry in privileges:  # Visit each privilege record once
        if not isinstance(entry, dict):  # Skip a record that is not an object
            continue  # Ignore the malformed entry
        if entry.get("scope") != "org":  # MSP, site, and group scopes do not name one organization
            continue  # Ignored, so these scopes grant no org read here (fail closed)
        org_id = entry.get("org_id")  # Organization UUID the privilege applies to
        if not isinstance(org_id, str) or not org_id:  # Skip entries without a usable org id
            continue  # Ignore the entry, so it grants nothing
        role = entry.get("role")  # Mist role name, kept for later write checks
        org_roles[org_id] = role if isinstance(role, str) else ""  # Store an empty role when absent
    return org_roles  # Verified org-to-role map
