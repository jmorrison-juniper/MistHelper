"""Behavior tests for read-only MSP organization discovery with injected fake responses."""

import traceback
from dataclasses import dataclass, field
from typing import Any

import pytest
import requests

from src.interfaces.campus_clone.discovery.msp_orgs import (
    MspOrgDiscovery,
    MspOrgDiscoveryError,
    MspOrgDiscoveryResult,
)

MSP_ID = "11111111-2222-4333-8444-555555555555"  # Valid MSP ID that every test request uses
ORG_A = "aaaaaaaa-0000-4000-8000-000000000001"  # First organization ID in the fake responses
ORG_B = "aaaaaaaa-0000-4000-8000-000000000002"  # Second organization ID in the fake responses
GROUP_ID = "bbbbbbbb-0000-4000-8000-000000000003"  # Organization group ID in the fake responses
SESSION = object()  # Stand-in session object that the tests check is passed through unchanged


@dataclass
class FakeResponse:
    """Stand-in for the SDK response with the attributes that the validator reads."""

    status_code: Any = 200  # HTTP status that the fake response reports
    data: Any = field(default_factory=list)  # Body that the fake response reports
    next: Any = None  # Next-page marker that the fake response reports


class RecordingListFunction:
    """Fake read function that records each call and returns a canned response or raises a canned error."""

    def __init__(self, outcome: object) -> None:
        """Store the response or the exception that each call returns or raises."""
        self.outcome = outcome  # Canned response or exception object
        self.calls: list[tuple[object, str]] = []  # Every (session, msp_id) pair that the discovery sent

    def __call__(self, mist_session: object, msp_id: str) -> object:
        """Record the call, then raise the canned exception or return the canned response."""
        self.calls.append((mist_session, msp_id))  # Keep the arguments for the assertions
        if isinstance(self.outcome, Exception):  # Simulate a transport or SDK failure
            raise self.outcome
        return self.outcome


def discover_with(outcome: object) -> tuple[MspOrgDiscoveryResult, RecordingListFunction]:
    """Run one discovery against a canned outcome and return the result with its recorded calls."""
    fake = RecordingListFunction(outcome)  # Build the fake read function
    result = MspOrgDiscovery(list_function=fake).discover(SESSION, MSP_ID)  # Run the discovery once
    return result, fake


def org_entry(**overrides: Any) -> dict[str, Any]:
    """Build one valid organization entry, with keyword overrides for the case under test."""
    entry: dict[str, Any] = {"id": ORG_A, "name": "Org Alpha", "msp_id": MSP_ID, "orggroup_ids": [GROUP_ID]}
    entry.update(overrides)  # Apply the case-specific fields
    return entry


def test_success_returns_records_with_one_read_call() -> None:
    """A valid 200 response returns each organization and sends exactly one read call."""
    response = FakeResponse(data=[org_entry(), org_entry(id=ORG_B, name="Org Beta")])
    result, fake = discover_with(response)
    assert [org.org_id for org in result.orgs] == [ORG_A, ORG_B]
    assert result.orgs[0].msp_id_reported is True
    assert result.orgs[0].orggroup_ids == (GROUP_ID,)
    assert fake.calls == [(SESSION, MSP_ID)]


def test_result_lists_unproven_claims() -> None:
    """The result names the claims that one response cannot prove."""
    result, _ = discover_with(FakeResponse(data=[org_entry()]))
    assert "pagination completeness" in result.not_proven
    assert "source and destination membership" in result.not_proven


def test_missing_metadata_is_recorded_as_missing() -> None:
    """An entry without owner or group metadata gets None and False, not a guessed value."""
    entry = {"id": ORG_A, "name": "Org Alpha"}
    result, _ = discover_with(FakeResponse(data=[entry]))
    assert result.orgs[0].msp_id_reported is False
    assert result.orgs[0].orggroup_ids is None


def test_empty_valid_response_returns_no_orgs() -> None:
    """An empty JSON array is a valid result with zero organizations."""
    result, _ = discover_with(FakeResponse(data=[]))
    assert result.orgs == ()


@pytest.mark.parametrize("bad_msp_id", ["", "   ", "not-a-uuid", "11111111/2222", None])
def test_invalid_msp_id_is_rejected_before_any_call(bad_msp_id: Any) -> None:
    """A malformed MSP ID fails before the read function runs."""
    fake = RecordingListFunction(FakeResponse(data=[]))
    with pytest.raises(MspOrgDiscoveryError, match="msp_id"):
        MspOrgDiscovery(list_function=fake).discover(SESSION, bad_msp_id)
    assert fake.calls == []


@pytest.mark.parametrize("status", [400, 403, 429, 500, 503])
def test_http_error_status_is_rejected_without_body_text(status: int) -> None:
    """A 4xx or 5xx status fails and the message names only the status code."""
    response = FakeResponse(status_code=status, data={"detail": "tenant-secret-text"})
    with pytest.raises(MspOrgDiscoveryError, match=f"HTTP {status}") as info:
        discover_with(response)
    assert "tenant-secret-text" not in str(info.value)


@pytest.mark.parametrize("status", [None, True, "200", 204])
def test_missing_or_non_200_status_is_rejected(status: Any) -> None:
    """A missing, non-integer, or non-200 status never counts as success."""
    with pytest.raises(MspOrgDiscoveryError, match="status"):
        discover_with(FakeResponse(status_code=status, data=[org_entry()]))


@pytest.mark.parametrize("body", [{}, None, "text"])
def test_non_list_body_is_rejected(body: Any) -> None:
    """A body that is not a JSON array fails instead of becoming an empty list."""
    with pytest.raises(MspOrgDiscoveryError, match="list of organizations"):
        discover_with(FakeResponse(data=body))


def test_next_page_marker_is_rejected() -> None:
    """A response that names a next page fails because one page is not the whole list."""
    with pytest.raises(MspOrgDiscoveryError, match="next page"):
        discover_with(FakeResponse(data=[org_entry()], next="https://example.invalid/next"))


def test_transport_error_is_converted_without_its_text_or_chain() -> None:
    """A transport failure raises the safe error with no cause, no context, and no secret in the traceback."""
    secret = "token-value-123"  # Fake credential that the SDK message might contain
    with pytest.raises(MspOrgDiscoveryError, match="before a response") as info:
        discover_with(requests.ConnectionError(f"https://api.example.invalid?token={secret}"))
    assert info.value.__cause__ is None
    assert info.value.__context__ is None
    assert secret not in "".join(traceback.format_exception(info.value))


def test_connection_timeout_is_converted_without_its_text_or_chain() -> None:
    """A connection timeout raises the safe error with no cause, no context, and no secret in the traceback."""
    secret = "timeout-token-value-456"  # Fake credential that a timeout message might contain
    fake = RecordingListFunction(requests.exceptions.Timeout(f"https://api.example.invalid?token={secret}"))
    with pytest.raises(MspOrgDiscoveryError, match="before a response") as info:
        MspOrgDiscovery(list_function=fake).discover(SESSION, MSP_ID)
    assert info.value.__cause__ is None
    assert info.value.__context__ is None
    assert secret not in "".join(traceback.format_exception(info.value))
    assert fake.calls == [(SESSION, MSP_ID)]  # The timeout ends the discovery after one call


def test_non_transport_exception_is_not_swallowed() -> None:
    """An error that is not a transport failure propagates unchanged instead of becoming a safe error."""
    with pytest.raises(RuntimeError, match="unexpected"):
        discover_with(RuntimeError("unexpected parser failure"))


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ("not-an-object", "must be an object"),
        (org_entry(id="not-a-uuid"), "entry 1 id must be a UUID"),
        (org_entry(name="   "), "entry 1 name must be nonblank"),
        (org_entry(msp_id=True), "entry 1 msp_id must be a string"),
        (org_entry(msp_id="33333333-2222-4333-8444-555555555555"), "different MSP owner"),
        (org_entry(orggroup_ids="not-a-list"), "orggroup_ids must be a list"),
        (org_entry(orggroup_ids=["bad-group"]), "orggroup id must be a UUID"),
    ],
)
def test_malformed_entry_is_rejected(entry: Any, message: str) -> None:
    """Each malformed or mismatched organization entry fails with a message that names the field."""
    with pytest.raises(MspOrgDiscoveryError, match=message):
        discover_with(FakeResponse(data=[entry]))


def test_duplicate_org_id_is_rejected_case_insensitively() -> None:
    """A repeated organization ID fails, even when only the letter case differs."""
    entries = [org_entry(), org_entry(id=ORG_A.upper())]
    with pytest.raises(MspOrgDiscoveryError, match="entry 2 repeats an earlier organization ID"):
        discover_with(FakeResponse(data=entries))
