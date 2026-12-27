"""Check read-only identity discovery and its fail-closed boundaries."""

from types import SimpleNamespace

import pytest
import requests

from src.interfaces.campus_clone.discovery.identity.behavior.reader import IdentityDiscovery
from src.interfaces.campus_clone.discovery.identity.composition import IdentityDiscoveryComposition
from src.interfaces.campus_clone.discovery.identity.schema.errors import IdentityDiscoveryError
from src.interfaces.campus_clone.discovery.identity.schema.read_protocols import SelfReader
from src.interfaces.campus_clone.discovery.identity.schema.records import MspGrant

ADMIN_ID = "11111111-1111-1111-1111-111111111111"
MSP_ID = "abcdefab-2222-2222-2222-222222222222"


def response(data: object, status: object = 200) -> SimpleNamespace:
    """Build an SDK-shaped response for the injected reader."""
    return SimpleNamespace(status_code=status, data=data)


def build(reader: SelfReader) -> IdentityDiscovery:
    """Compose the identity reader around one injected read function."""
    return IdentityDiscoveryComposition(reader).discovery()


def test_reads_identity_and_preserves_only_reported_msp_grants() -> None:
    """Return one MSP grant and do not claim approval or session binding."""
    session = object()
    calls: list[object] = []

    def read(given: object) -> object:
        """Record the session and return an identity response."""
        calls.append(given)
        return response(
            {
                "admin_id": ADMIN_ID,
                "privileges": [
                    {"scope": "org", "role": "read"},
                    {"scope": "msp", "msp_id": MSP_ID, "role": "read", "msp_name": None},
                ],
            }
        )

    result = build(read).discover(session)
    assert calls == [session]
    assert result.admin_id == ADMIN_ID
    assert result.grants == (MspGrant(MSP_ID, "read", None),)
    assert "operator session binding" in result.not_proven
    assert "destination authorization" in result.not_proven
    assert "write safety" in result.not_proven


@pytest.mark.parametrize("status", [401, 403, 429, 500, True, None])
def test_rejects_non_success_status(status: object) -> None:
    """Do not interpret a failed or invalid HTTP status as an identity."""
    with pytest.raises(IdentityDiscoveryError, match="HTTP 200"):
        build(lambda _: response({}, status)).discover(object())


@pytest.mark.parametrize(
    "data",
    [
        None,
        {},
        {"admin_id": ADMIN_ID},
        {"admin_id": ADMIN_ID, "privileges": [None]},
        {"admin_id": ADMIN_ID, "privileges": [{"scope": "unknown", "role": "read", "msp_id": MSP_ID}]},
        {"admin_id": ADMIN_ID, "privileges": [{"scope": "org"}]},
        {"admin_id": ADMIN_ID, "privileges": [{"scope": "msp", "msp_id": MSP_ID}]},
        {"admin_id": ADMIN_ID, "privileges": [{"scope": "msp", "msp_id": "bad", "role": "read"}]},
        {"admin_id": ADMIN_ID, "privileges": [{"scope": "msp", "msp_id": MSP_ID, "role": "read", "msp_name": ""}]},
    ],
)
def test_rejects_missing_or_malformed_identity(data: object) -> None:
    """Reject missing identity evidence and malformed MSP grants."""
    with pytest.raises(IdentityDiscoveryError):
        build(lambda _: response(data)).discover(object())


def test_rejects_duplicate_grants_without_case_dependence() -> None:
    """Reject duplicate MSP and role pairs rather than guessing which grant applies."""
    grant = {"scope": "msp", "msp_id": MSP_ID, "role": "read"}
    duplicate = {"scope": "msp", "msp_id": MSP_ID.upper(), "role": "read"}
    identity = {"admin_id": ADMIN_ID, "privileges": [grant, duplicate]}
    with pytest.raises(IdentityDiscoveryError, match="duplicate"):
        build(lambda _: response(identity)).discover(object())


def test_empty_privileges_are_not_a_failed_read() -> None:
    """Keep an explicitly empty privilege list distinct from a missing list."""
    result = build(lambda _: response({"admin_id": ADMIN_ID, "privileges": []})).discover(object())
    assert result.grants == ()


@pytest.mark.parametrize("failure", [OSError, requests.ConnectionError, requests.Timeout])
def test_transport_error_does_not_expose_exception_context(failure: type[Exception]) -> None:
    """Keep private transport details out of the error and its exception chain."""

    def read(_: object) -> object:
        """Simulate a transport error containing private details."""
        raise failure("private transport detail")

    with pytest.raises(IdentityDiscoveryError) as captured:
        build(read).discover(object())
    assert "private transport detail" not in str(captured.value)
    assert captured.value.__context__ is None
    assert captured.value.__cause__ is None


def test_missing_session_does_not_call_reader() -> None:
    """Stop before a request when no session exists."""
    calls: list[object] = []
    with pytest.raises(IdentityDiscoveryError, match="session is missing"):
        build(lambda session: calls.append(session)).discover(None)
    assert calls == []
