"""Unit tests for operator identity parsing, Mist verification, and token handling."""

from __future__ import annotations

from typing import Any

import pytest

from src.mist.access.auth.operator import (
    OperatorAuthenticationError,
    OperatorVerifier,
    build_self_fetcher,
    identity_from_self_payload,
    normalize_operator_token,
)

ORG_A = "11111111-1111-1111-1111-111111111111"  # Organization the operator may reach
ORG_B = "22222222-2222-2222-2222-222222222222"  # Organization outside the operator grants


class FakeResponse:
    """Minimal stand-in for ``mistapi`` APIResponse."""

    def __init__(self, status_code: int = 200, data: Any = None, proxy_error: bool = False) -> None:
        """Store the status, body, and proxy flag the verifier reads."""
        self.status_code = status_code  # HTTP status the fake returns
        self.data = data if data is not None else {}  # Parsed body the fake returns
        self.proxy_error = proxy_error  # Proxy flag the fake returns


class FakeApiSession:
    """Records each GET so a test can prove the SDK ``getSelf`` request was used."""

    def __init__(self, response: FakeResponse) -> None:
        """Store the response that ``mist_get`` will return."""
        self.response = response  # Canned Mist reply
        self.get_uris: list[str] = []  # Every URI requested through mist_get
        self.get_queries: list[dict[str, str] | None] = []  # Preserve an omitted query for the regression check.

    def mist_get(self, uri: str, query: dict[str, str] | None = None) -> FakeResponse:
        """Record the URI and query, then return the canned reply, as the SDK signature does."""
        self.get_uris.append(uri)  # Track the read for the assertion
        self.get_queries.append(query)  # Distinguish the SDK query from the previous direct transport call.
        return self.response  # Canned reply


def _self_payload(**overrides: Any) -> dict[str, Any]:
    """Return a valid Mist self payload, with optional field overrides."""
    payload: dict[str, Any] = {
        "id": "aaaaaaaa-0000-0000-0000-000000000001",  # Operator user id
        "email": "operator@example.com",  # Operator login email
        "privileges": [{"org_id": ORG_A, "role": "admin", "scope": "org"}],  # One org grant
    }
    payload.update(overrides)  # Apply the test-specific change
    return payload


def test_identity_collects_org_roles_and_skips_malformed_entries() -> None:
    """Valid org grants are kept while malformed privilege entries grant nothing."""
    payload = _self_payload(
        privileges=[
            {"org_id": ORG_A, "role": "admin", "scope": "org"},
            "junk",
            {"org_id": "", "scope": "org"},
            {"role": "x", "scope": "org"},
        ]
    )  # Mixed list
    identity = identity_from_self_payload(payload)  # Parse the mixed list
    assert identity.org_roles == {ORG_A: "admin"}  # Only the valid grant survives


@pytest.mark.parametrize(
    "override",
    [{"id": ""}, {"id": None}, {"email": "   "}, {"privileges": "not-a-list"}],
)
def test_identity_rejects_incomplete_self_payload(override: dict[str, Any]) -> None:
    """A missing id, a blank email, or a non-list privilege field fails closed."""
    with pytest.raises(OperatorAuthenticationError):  # Each override is an invalid identity
        identity_from_self_payload(_self_payload(**override))  # Attempt to parse it


def test_verifier_builds_identity_using_sdk_get_self() -> None:
    """A successful read yields an identity and issues one SDK getSelf GET to /api/v1/self."""
    api_session = FakeApiSession(FakeResponse(200, _self_payload()))  # Successful Mist reply
    identity = OperatorVerifier(build_self_fetcher(api_session)).verify()  # Verify through the real fetcher
    assert identity.email == "operator@example.com"  # Identity came from the payload
    assert api_session.get_uris == ["/api/v1/self"]  # Only the read-only endpoint was called
    assert api_session.get_queries == [{}]  # getSelf sends an empty query, as the SDK does


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (FakeResponse(401, _self_payload()), "non-200 status"),
        (FakeResponse(200, _self_payload(), proxy_error=True), "proxy error"),
        (FakeResponse(200, ["not", "a", "dict"]), "non-dict body"),
        (FakeResponse(200, _self_payload(two_factor_required=True, two_factor_passed=False)), "open two-factor"),
    ],
)
def test_verifier_rejects_unverified_responses(response: FakeResponse, reason: str) -> None:
    """Each failed Mist reply stops the login before any identity exists. Reason: %s"""
    with pytest.raises(OperatorAuthenticationError):  # The login must fail closed
        OperatorVerifier(lambda: response).verify()  # Verify the failed reply


def test_verifier_accepts_two_factor_once_passed() -> None:
    """A two-factor account that passed the challenge still verifies."""
    response = FakeResponse(200, _self_payload(two_factor_required=True, two_factor_passed=True))  # Challenge done
    assert OperatorVerifier(lambda: response).verify().mist_user_id.startswith("aaaaaaaa")  # Login succeeds


@pytest.mark.parametrize("raw", ["", "   ", "abc,def", "ab cd"])
def test_normalize_operator_token_rejects_lists_and_spaces(raw: str) -> None:
    """A blank token, a comma-separated list, or an embedded space is rejected."""
    with pytest.raises(OperatorAuthenticationError):  # Each input is unsafe for one session
        normalize_operator_token(raw)  # Attempt the normalization


def test_normalize_operator_token_trims_one_token() -> None:
    """Surrounding whitespace is removed from a single token."""
    assert normalize_operator_token("  token-123  ") == "token-123"  # One clean token
