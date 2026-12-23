"""Verify the identity reader against the installed Mist SDK without network access."""

from types import SimpleNamespace

import pytest
import requests

from src.interfaces.campus_clone.discovery.identity.composition import IdentityDiscoveryComposition
from src.interfaces.campus_clone.discovery.identity.schema.errors import IdentityDiscoveryError

ADMIN_ID = "11111111-1111-1111-1111-111111111111"
MSP_ID = "22222222-2222-2222-2222-222222222222"


class ReadOnlySession:
    """Provide only the SDK GET method and record the request."""

    def __init__(self, status: int) -> None:
        """Store the status and start an empty request record."""
        self.status = status
        self.requests: list[tuple[str, dict[str, str]]] = []

    def mist_get(self, uri: str, query: dict[str, str]) -> SimpleNamespace:
        """Record the GET and return an SDK-shaped response."""
        self.requests.append((uri, query))
        data = {"admin_id": ADMIN_ID, "privileges": [{"scope": "msp", "msp_id": MSP_ID, "role": "read"}]}
        return SimpleNamespace(status_code=self.status, data=data)


def test_installed_sdk_uses_only_the_self_read_endpoint() -> None:
    """The actual SDK reader sends one GET and returns the reported identity."""
    session = ReadOnlySession(200)
    result = IdentityDiscoveryComposition().discovery().discover(session)
    assert session.requests == [("/api/v1/self", {})]
    assert result.admin_id == ADMIN_ID
    assert result.grants[0].msp_id == MSP_ID
    assert "destination authorization" in result.not_proven


@pytest.mark.parametrize("status", [401, 403, 429, 500])
def test_installed_sdk_failure_does_not_authorize_an_identity(status: int) -> None:
    """A failed SDK response raises instead of returning identity evidence."""
    session = ReadOnlySession(status)
    with pytest.raises(IdentityDiscoveryError, match="HTTP 200"):
        IdentityDiscoveryComposition().discovery().discover(session)
    assert session.requests == [("/api/v1/self", {})]


@pytest.mark.parametrize("failure", [requests.ConnectionError, requests.Timeout])
def test_installed_sdk_transport_failure_is_redacted(failure: type[Exception]) -> None:
    """A transport failure through the actual SDK does not expose its private text."""

    class FailedSession:
        """Raise the selected transport failure when the SDK makes a GET."""

        def mist_get(self, uri: str, query: dict[str, str]) -> SimpleNamespace:
            """Raise an error that represents a failed network request."""
            raise failure("private transport detail")

    with pytest.raises(IdentityDiscoveryError) as captured:
        IdentityDiscoveryComposition().discovery().discover(FailedSession())
    assert "private transport detail" not in str(captured.value)
    assert captured.value.__context__ is None
