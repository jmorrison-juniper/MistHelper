"""Verify an operator against Mist without prompting and without writing.

The SDK method ``APISession._getself`` calls ``input()`` when authentication fails.
A web request must not block on stdin. The named SDK operation ``getSelf`` performs only a
``mist_get`` on ``/api/v1/self`` with no prompt, so this module calls it instead of the
private method.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from mistapi.api.v1.self.self import getSelf  # SDK operation that reads /api/v1/self without prompting

from src.mist.access.auth.operator.identity.errors import OperatorAuthenticationError  # Shared error type
from src.mist.access.auth.operator.identity.identity import (
    OperatorIdentity,
    identity_from_self_payload,
)  # Identity builder

logger = logging.getLogger(__name__)  # Module logger, named after this file

SELF_URI = "/api/v1/self"  # Read-only Mist endpoint that names the caller and its privileges
SELF_FETCH_ERROR = "Mist self request did not return a valid response"  # Message for a failed read


def normalize_operator_token(raw_token: str) -> str:
    """Return one API token, or raise when the input holds a list or whitespace."""
    token = raw_token.strip()  # Remove the surrounding spaces a paste can add
    if not token:  # An empty token cannot authenticate anything
        raise OperatorAuthenticationError("API token is empty")  # Fail before any Mist call
    if "," in token or any(character.isspace() for character in token):  # A list or an embedded space is unsafe
        raise OperatorAuthenticationError("API token must be one token without commas or spaces")  # Reject the list
    return token  # One token, safe to bind to one session


def build_self_fetcher(api_session: Any) -> Callable[[], Any]:
    """Return a zero-argument callable that performs the read-only self request."""

    def fetch_self() -> Any:  # Closure over one session, so no shared state is used
        logger.info("Requesting the operator identity from %s", SELF_URI)  # Log before the Mist call
        response = getSelf(api_session)  # SDK read of /api/v1/self, GET only, no prompt
        logger.debug("Mist self request returned status %s", response.status_code)  # Log the outcome
        return response  # Hand the raw response to the verifier

    return fetch_self  # Caller passes this to OperatorVerifier


class OperatorVerifier:  # pylint: disable=too-few-public-methods  # One entry point by design. The checks are private helpers.
    """Turn a Mist self response into a verified ``OperatorIdentity``."""

    def __init__(self, fetch_self: Callable[[], Any]) -> None:
        """Store the callable that performs the read-only self request."""
        self._fetch_self = fetch_self  # Injected so tests can replace the Mist call

    def verify(self, require_two_factor: bool = False) -> OperatorIdentity:
        """Return the verified identity, or raise ``OperatorAuthenticationError``."""
        response = self._fetch_self()  # One read-only request per login
        self._reject_failed_response(response)  # Stop on any transport or status failure
        self._reject_pending_two_factor(response.data)  # A two-factor challenge must be passed first
        if require_two_factor and response.data.get("two_factor_passed") is not True:  # Require proof
            raise OperatorAuthenticationError("Two-factor authentication was not confirmed")  # Fail closed
        identity = identity_from_self_payload(response.data)  # Build the identity from verified data
        logger.info(
            "Verified operator %s with %d organization grants", identity.mist_user_id, len(identity.org_roles)
        )  # Log the result
        return identity  # Caller stores this identity in the session

    @staticmethod
    def _reject_failed_response(response: Any) -> None:
        """Raise when the proxy failed, the status is not 200, or the body is not an object."""
        if response.proxy_error:  # A proxy failure means Mist was never reached
            raise OperatorAuthenticationError("Proxy error while reaching Mist")  # Fail closed
        if response.status_code != 200:  # Any status other than 200 is not a verified login
            raise OperatorAuthenticationError(
                f"{SELF_FETCH_ERROR}: status {response.status_code}"
            )  # Include the code only
        if not isinstance(response.data, dict):  # A list or text body cannot describe an operator
            raise OperatorAuthenticationError(SELF_FETCH_ERROR)  # Fail closed

    @staticmethod
    def _reject_pending_two_factor(payload: dict[str, Any]) -> None:
        """Raise when Mist requires a two-factor code that this login did not pass."""
        required = payload.get("two_factor_required") is True  # Mist asks for a second factor
        passed = payload.get("two_factor_passed") is True  # Mist confirms the second factor was passed
        if required and not passed:  # The challenge is open, so the token is not yet an operator login
            raise OperatorAuthenticationError("Two-factor authentication is required for this account")  # Fail closed
