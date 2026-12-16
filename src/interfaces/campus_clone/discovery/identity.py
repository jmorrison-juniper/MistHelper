"""Read an administrator identity and MSP grants without authorizing a clone."""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

import requests
from mistapi.api.v1.self import self as self_api

LOGGER = logging.getLogger(__name__)
UUID_PATTERN = re.compile(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
ROLES = frozenset({"admin", "helpdesk", "installer", "read", "write"})
SCOPES = frozenset({"msp", "org", "orggroup", "site", "sitegroup"})


class IdentityDiscoveryError(ValueError):
    """Report a failed identity read without the response contents."""


class SelfReader(Protocol):
    """Describe the injected read-only identity request."""

    def __call__(self, mist_session: object) -> object:
        """Return one SDK response."""


@dataclass(frozen=True)
class MspGrant:
    """Record an MSP scope and role without asserting destination access."""

    msp_id: str
    role: str
    name: str | None


@dataclass(frozen=True)
class IdentityResult:
    """Record the identity and grants reported by one response."""

    admin_id: str
    grants: tuple[MspGrant, ...]
    not_proven: tuple[str, ...] = (
        "operator session binding",
        "inventory completeness",
        "destination authorization",
        "write safety",
    )


class IdentityDiscovery:
    """Validate one read-only SDK identity response."""

    def __init__(self, reader: SelfReader = self_api.getSelf) -> None:
        """Store the SDK reader or an injected test reader."""
        self._reader = reader

    def discover(self, session: object) -> IdentityResult:
        """Read the identity and fail when required evidence is absent."""
        if session is None:
            raise IdentityDiscoveryError("Mist session is missing")
        LOGGER.info("Reading the Mist identity with one read-only request")
        response = self._read(session)
        result = self._parse(response)
        LOGGER.debug("Validated an identity response with %d MSP grants", len(result.grants))
        return result

    def _read(self, session: object) -> object:
        """Hide transport details because they can contain credentials."""
        try:
            response = self._reader(session)
        except (requests.RequestException, OSError) as error:
            error_type = type(error).__name__
        else:
            LOGGER.debug("The Mist identity request returned a response")
            return response
        LOGGER.error("The Mist identity request failed with %s", error_type)
        raise IdentityDiscoveryError("Mist identity request failed before a response") from None

    def _parse(self, response: object) -> IdentityResult:
        """Validate status, administrator ID, and the privilege list."""
        status = getattr(response, "status_code", None)
        if isinstance(status, bool) or not isinstance(status, int) or status != 200:
            raise IdentityDiscoveryError("Mist identity request did not return HTTP 200")
        data = getattr(response, "data", None)
        if not isinstance(data, Mapping):
            raise IdentityDiscoveryError("Mist identity response must be an object")
        admin_id = self._uuid(data.get("admin_id"), "administrator ID")
        privileges = data.get("privileges")
        if not isinstance(privileges, list):
            raise IdentityDiscoveryError("Mist identity privileges must be a list")
        return IdentityResult(admin_id=admin_id, grants=self._grants(privileges))

    def _grants(self, privileges: list[object]) -> tuple[MspGrant, ...]:
        """Return validated MSP grants and reject malformed privilege entries."""
        grants: list[MspGrant] = []
        seen: set[tuple[str, str]] = set()
        for privilege in privileges:
            if not isinstance(privilege, Mapping):
                raise IdentityDiscoveryError("Mist identity has an invalid privilege")
            scope = privilege.get("scope")
            role = privilege.get("role")
            if not isinstance(scope, str) or scope not in SCOPES or not isinstance(role, str) or role not in ROLES:
                raise IdentityDiscoveryError("Mist identity has an invalid privilege")
            if scope != "msp":
                continue
            grant = self._grant(privilege)
            key = (grant.msp_id.lower(), grant.role)
            if key in seen:
                raise IdentityDiscoveryError("Mist identity has a duplicate MSP grant")
            seen.add(key)
            grants.append(grant)
        return tuple(grants)

    def _grant(self, privilege: Mapping[object, object]) -> MspGrant:
        """Validate one MSP grant without guessing its name or role."""
        msp_id = self._uuid(privilege.get("msp_id"), "MSP ID")
        role = privilege.get("role")
        if not isinstance(role, str) or role not in ROLES:
            raise IdentityDiscoveryError("Mist identity has an invalid MSP role")
        name = privilege.get("msp_name")
        if name is not None and (not isinstance(name, str) or not name.strip() or not name.isprintable()):
            raise IdentityDiscoveryError("Mist identity has an invalid MSP name")
        return MspGrant(msp_id=msp_id, role=role, name=name)

    @staticmethod
    def _uuid(value: object, label: str) -> str:
        """Return a UUID without exposing a rejected value."""
        if not isinstance(value, str) or UUID_PATTERN.fullmatch(value) is None:
            raise IdentityDiscoveryError(f"Mist identity has an invalid {label}")
        return value
