"""Contract tests for admin privilege entries, following the Mist admin schema in the OpenAPI file.

The schema says each privilege has a scope. An org grant needs scope "org" and org_id.
An MSP grant needs scope "msp" and msp_id. Any other scope grants no org here.
"""

from __future__ import annotations

from typing import Any

import pytest

from src.mist.access.auth.operator.identity.errors import OperatorAuthenticationError
from src.mist.access.auth.operator.identity.identity import identity_from_self_payload

USER = "aaaaaaaa-0000-0000-0000-00000000000a"  # Synthetic operator id
ORG = "11111111-1111-1111-1111-111111111111"  # Synthetic organization id
MSP = "dddddddd-0000-0000-0000-00000000000d"  # Synthetic MSP id


def _payload(privileges: list[dict[str, Any]]) -> dict[str, Any]:
    """Return a self payload with the given privileges."""
    return {"id": USER, "email": "operator@example.com", "privileges": privileges}  # Synthetic self response


def test_org_scoped_privilege_grants_its_organization() -> None:
    """A privilege with scope org and org_id is the only org grant."""
    identity = identity_from_self_payload(_payload([{"scope": "org", "org_id": ORG, "role": "read"}]))
    assert identity.org_roles == {ORG: "read"}  # The organization is granted with its role


@pytest.mark.parametrize(
    "privilege",
    [
        {"scope": "site", "org_id": ORG, "site_id": "s1", "role": "read"},  # Site scope names a site, not the org
        {"scope": "sitegroup", "org_id": ORG, "role": "read"},  # Site group scope grants no whole org here
        {"org_id": ORG, "role": "read"},  # No scope, so the schema is not met
    ],
)
def test_non_org_scopes_grant_no_organization(privilege: dict[str, Any]) -> None:
    """A privilege that is not scope org never grants an organization read."""
    identity = identity_from_self_payload(_payload([privilege]))
    assert identity.org_roles == {}  # Fail closed: no org read is granted


def test_empty_privilege_list_grants_no_organization_and_no_msp() -> None:
    """An operator with no privilege entries gets no org read and no MSP evidence."""
    identity = identity_from_self_payload(_payload([]))  # No privilege entries at all
    assert identity.org_roles == {}  # Nothing is granted to any organization
    assert identity.msp_operator is False  # No MSP evidence without a privilege entry


@pytest.mark.parametrize(
    "privilege",
    [
        {"scope": "org", "org_id": "", "role": "read"},  # Empty organization ID names no organization
        {"scope": "msp", "msp_id": "", "role": "admin"},  # Empty MSP ID is not MSP evidence
    ],
)
def test_empty_identifiers_in_a_privilege_grant_nothing(privilege: dict[str, Any]) -> None:
    """An empty ID in an otherwise valid privilege grants no organization and no MSP evidence."""
    identity = identity_from_self_payload(_payload([privilege]))  # Valid scope, empty identifier
    assert identity.org_roles == {}  # No organization is named
    assert identity.msp_operator is False  # No MSP evidence from an empty ID


def test_msp_privilege_with_msp_id_is_msp_evidence() -> None:
    """Scope msp with a non-empty msp_id is the MSP evidence the campus clone requires."""
    identity = identity_from_self_payload(_payload([{"scope": "msp", "msp_id": MSP, "role": "admin"}]))
    assert identity.msp_operator is True  # MSP evidence is present
    assert identity.org_roles == {}  # The MSP grant names no single organization


@pytest.mark.parametrize("msp_id", [None, "", "   "])
def test_msp_privilege_without_msp_id_is_not_evidence(msp_id: Any) -> None:
    """Scope msp without a usable msp_id does not count as MSP evidence."""
    identity = identity_from_self_payload(_payload([{"scope": "msp", "msp_id": msp_id, "role": "admin"}]))
    assert identity.msp_operator is False  # Fail closed: no MSP evidence


def test_an_empty_self_payload_is_refused_before_any_grant() -> None:
    """A self response with no fields has no user id, so it is refused and no grant is made."""
    with pytest.raises(OperatorAuthenticationError, match="no user id"):  # Fail closed on the missing id
        identity_from_self_payload({})  # Empty self payload at the public boundary
