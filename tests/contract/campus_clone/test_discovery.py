"""Verify that incomplete discovery cannot produce an authorized selection."""

from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import pytest
import requests
from mistapi import APISession

from src.interfaces.campus_clone.cli.models import SelectionStatus
from src.interfaces.campus_clone.composition import ReadOnlySelection

ADMIN = "11111111-1111-1111-1111-111111111111"
MSP = "22222222-2222-2222-2222-222222222222"
SOURCE_ORG = "33333333-3333-3333-3333-333333333333"
DEST_ORG = "44444444-4444-4444-4444-444444444444"
PRIVATE_DETAIL = "private response detail"


class Console:
    """Provide the selections before a site read and retain displayed output."""

    def __init__(self) -> None:
        """Store the choices and initialize the output list."""
        self.answers = iter(["1", "1"])
        self.lines: list[str] = []

    def ask(self, prompt: str) -> str:
        """Return the next choice without exposing the prompt."""
        return next(self.answers)

    def show(self, text: str) -> None:
        """Retain the operator output for the redaction check."""
        self.lines.append(text)


def response(data: object, status: int = 200, total: int = 0, page: int = 1) -> SimpleNamespace:
    """Build the SDK response shape for the requested discovery page."""
    headers = {"X-Page-Total": str(total), "X-Page-Limit": "100", "X-Page-Page": str(page)}
    return SimpleNamespace(status_code=status, data=data, headers=headers, next=None)


def initial_response(uri: str) -> SimpleNamespace:
    """Return identity and organization evidence for the source selection."""
    if uri == "/api/v1/self":
        return response({"admin_id": ADMIN, "privileges": [{"scope": "msp", "msp_id": MSP, "role": "read"}]})
    if uri == f"/api/v1/msps/{MSP}/orgs":
        return response([{"id": SOURCE_ORG, "name": "Source"}, {"id": DEST_ORG, "name": "Destination"}], total=2)
    raise AssertionError("Unexpected SDK request")


def test_identity_without_administrator_id_cannot_start_discovery() -> None:
    """A response without an administrator ID cannot authorize a selection."""
    session = Mock(spec=APISession)
    session.mist_get.return_value = response({"privileges": []})
    console = Console()
    outcome = ReadOnlySelection(session, console).run()
    assert outcome.status is SelectionStatus.FAILED
    assert outcome.selection is None
    assert outcome.write_authorized is False
    assert [call[0] for call in session.method_calls] == ["mist_get"]


@pytest.mark.parametrize("status", [401, 403, 429, 500])
def test_denied_source_inventory_cannot_authorize_selection(status: int) -> None:
    """A denied source read cannot continue to destination inventory or writes."""
    session = Mock(spec=APISession)

    def read(uri: str, query: dict[str, str]) -> SimpleNamespace:
        """Return the selected failure after the identity and organization reads."""
        if uri == f"/api/v1/orgs/{SOURCE_ORG}/sites":
            return response({"error": PRIVATE_DETAIL}, status=status)
        return initial_response(uri)

    session.mist_get.side_effect = read
    console = Console()
    outcome = ReadOnlySelection(session, console).run()
    assert outcome.status is SelectionStatus.FAILED
    assert outcome.selection is None
    assert outcome.write_authorized is False
    assert PRIVATE_DETAIL not in outcome.reason
    assert all(PRIVATE_DETAIL not in line for line in console.lines)
    assert [call[0] for call in session.method_calls] == ["mist_get"] * 3


def test_incomplete_second_page_cannot_authorize_selection(caplog: pytest.LogCaptureFixture) -> None:
    """A failed later page cannot expose partial source inventory or private errors."""
    session = Mock(spec=APISession)

    def read(uri: str, query: dict[str, str]) -> SimpleNamespace:
        """Return one full page and fail the next page without returning partial sites."""
        if uri != f"/api/v1/orgs/{SOURCE_ORG}/sites":
            return initial_response(uri)
        if query["page"] == "2":
            raise requests.Timeout(PRIVATE_DETAIL)
        sites = [{"id": str(UUID(int=index + 1)), "org_id": SOURCE_ORG} for index in range(100)]
        return response(sites, total=101)

    session.mist_get.side_effect = read
    console = Console()
    outcome = ReadOnlySelection(session, console).run()
    assert outcome.status is SelectionStatus.FAILED
    assert outcome.selection is None
    assert outcome.write_authorized is False
    assert PRIVATE_DETAIL not in outcome.reason
    assert PRIVATE_DETAIL not in caplog.text
    assert all(PRIVATE_DETAIL not in line for line in console.lines)
    assert [call[0] for call in session.method_calls] == ["mist_get"] * 4
    assert [call.kwargs["query"].get("page") for call in session.mist_get.call_args_list[2:]] == ["1", "2"]
