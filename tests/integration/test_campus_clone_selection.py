"""Verify read-only CLI selection through the installed SDK and discovery records."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests
from mistapi import APISession

from src.interfaces.campus_clone.cli.models import CloneSelection, ScopeChoice, SelectionStatus
from src.interfaces.campus_clone.composition import ReadOnlySelection

ADMIN = "11111111-1111-1111-1111-111111111111"
MSP = "22222222-2222-2222-2222-222222222222"
SOURCE_ORG = "33333333-3333-3333-3333-333333333333"
DEST_ORG = "44444444-4444-4444-4444-444444444444"
SOURCE_SITE = "55555555-5555-5555-5555-555555555555"
DEST_SITE = "66666666-6666-6666-6666-666666666666"
DEVICE_ID = "77777777-7777-4777-8777-777777777777"
EXPECTED_SELECTION = CloneSelection(
    msp=ScopeChoice(MSP, "[Name not reported]"),
    source_org=ScopeChoice(SOURCE_ORG, "Source"),
    source_site=ScopeChoice(SOURCE_SITE, "Source site"),
    destination_org=ScopeChoice(DEST_ORG, "Destination"),
    destination_site=ScopeChoice(DEST_SITE, "[Name not reported]"),
)


class Console:
    """Provide deterministic input and record operator messages."""

    def __init__(self) -> None:
        """Store the choices and start an empty output record."""
        self.answers = iter(["1", "1", "1", "2", "1", "type:switch", "1,5,6"])
        self.lines: list[str] = []

    def ask(self, prompt: str) -> str:
        """Return the next selection."""
        return next(self.answers)

    def show(self, text: str) -> None:
        """Keep the text for assertions."""
        self.lines.append(text)


def sdk_response(uri: str, query: dict[str, str]) -> SimpleNamespace:
    """Return one response for each read in the selection."""
    if uri == "/api/v1/self":
        data = {"admin_id": ADMIN, "privileges": [{"scope": "msp", "msp_id": MSP, "role": "read"}]}
    elif uri == f"/api/v1/msps/{MSP}/orgs":
        data = [{"id": SOURCE_ORG, "name": "Source"}, {"id": DEST_ORG, "name": "Destination"}]
    elif uri == f"/api/v1/orgs/{SOURCE_ORG}/sites":
        data = [{"id": SOURCE_SITE, "org_id": SOURCE_ORG, "name": "Source site"}]
    elif uri == f"/api/v1/orgs/{DEST_ORG}/sites":
        data = [{"id": DEST_SITE, "org_id": DEST_ORG, "name": None}]
    elif uri == f"/api/v1/sites/{SOURCE_SITE}":
        data = {"id": SOURCE_SITE, "org_id": SOURCE_ORG}
    elif uri == f"/api/v1/sites/{DEST_SITE}":
        data = {"id": DEST_SITE, "org_id": DEST_ORG}
    elif uri == f"/api/v1/sites/{SOURCE_SITE}/devices":
        assert query["type"] == "all"
        data = [{"id": DEVICE_ID, "site_id": SOURCE_SITE, "type": "switch"}]
    else:
        raise AssertionError("Unexpected SDK request")
    total = len(data) if isinstance(data, list) else 1  # Match the returned list to its paging evidence.
    headers = {"X-Page-Total": str(total), "X-Page-Limit": "100", "X-Page-Page": "1"}
    return SimpleNamespace(status_code=200, data=data, headers=headers, next=None)


def test_selects_scopes_from_real_discovery_records() -> None:
    """Adapt both discovery schemas while preserving missing names and write denial."""
    session = Mock(spec=APISession)
    session.mist_get.side_effect = sdk_response
    console = Console()
    outcome = ReadOnlySelection(session, console).run()
    assert outcome.status is SelectionStatus.SELECTED
    assert outcome.selection == EXPECTED_SELECTION
    assert outcome.write_authorized is False
    assert outcome.selected_devices == (DEVICE_ID,)
    assert outcome.selected_components == ("fabric_topology", "networks", "routing")
    assert [call.kwargs["uri"] for call in session.mist_get.call_args_list] == [
        "/api/v1/self",
        f"/api/v1/msps/{MSP}/orgs",
        f"/api/v1/orgs/{SOURCE_ORG}/sites",
        f"/api/v1/orgs/{DEST_ORG}/sites",
        f"/api/v1/sites/{SOURCE_SITE}",
        f"/api/v1/sites/{DEST_SITE}",
        f"/api/v1/sites/{SOURCE_SITE}/devices",
    ]
    assert [call[0] for call in session.method_calls] == ["mist_get"] * 7
    assert any("Cloning is not available" in line for line in console.lines)


def test_final_selection_summary_identifies_scope_and_requests() -> None:
    """Show the complete selection without presenting it as an approved plan."""
    session = Mock(spec=APISession)
    session.mist_get.side_effect = sdk_response
    console = Console()
    outcome = ReadOnlySelection(session, console).run()
    assert outcome.status is SelectionStatus.SELECTED
    summary = "\n".join(console.lines[console.lines.index("Selection summary:") :])
    assert f"Source organization: Source ({SOURCE_ORG})" in summary
    assert f"Source site: Source site ({SOURCE_SITE})" in summary
    assert f"Destination organization: Destination ({DEST_ORG})" in summary
    assert f"Destination site: [Name not reported] ({DEST_SITE})" in summary
    assert f"Selected device: {DEVICE_ID}" in summary
    assert "Requested components: fabric_topology, networks, routing" in summary
    assert "This selection is not a clone plan and does not authorize writes." in summary
    assert all(call[0] == "mist_get" for call in session.method_calls)


def test_component_cancellation_discards_scope_and_devices() -> None:
    """A cancelled component request does not return a partial selection."""
    session = Mock(spec=APISession)
    session.mist_get.side_effect = sdk_response
    console = Console()
    console.answers = iter(["1", "1", "1", "2", "1", "type:switch", "q"])
    outcome = ReadOnlySelection(session, console).run()
    assert outcome.status is SelectionStatus.CANCELLED
    assert outcome.selection is None
    assert outcome.selected_devices == ()
    assert outcome.selected_components == ()
    assert outcome.write_authorized is False
    assert "Selection summary:" not in console.lines
    assert all(call[0] == "mist_get" for call in session.method_calls)


@pytest.mark.parametrize("failed_site", [SOURCE_SITE, DEST_SITE])
@pytest.mark.parametrize("status", [200, 403, 503])
def test_unverified_site_rejects_the_selection(failed_site: str, status: int) -> None:
    """Reject mismatched or unavailable ownership evidence without making writes."""
    session = Mock(spec=APISession)
    console = Console()

    def read(uri: str, query: dict[str, str]) -> SimpleNamespace:
        """Return a foreign organization or a failed response for the selected site."""
        result = sdk_response(uri, query)
        if uri == f"/api/v1/sites/{failed_site}":
            result.status_code = status
            result.data["org_id"] = MSP
        return result

    session.mist_get.side_effect = read
    outcome = ReadOnlySelection(session, console).run()
    assert outcome.status is SelectionStatus.FAILED
    assert outcome.selection is None
    assert outcome.write_authorized is False
    assert any("ownership could not be verified" in line for line in console.lines)
    assert all(call[0] == "mist_get" for call in session.method_calls)
    if failed_site == SOURCE_SITE:
        assert all(call.kwargs["uri"] != f"/api/v1/sites/{DEST_SITE}" for call in session.mist_get.call_args_list)
    assert all(call.kwargs["uri"] != f"/api/v1/sites/{SOURCE_SITE}/devices" for call in session.mist_get.call_args_list)


@pytest.mark.parametrize("status", [403, 503])
def test_device_inventory_failure_rejects_the_selection(status: int) -> None:
    """A denied or failed source inventory does not produce a selection."""
    session = Mock(spec=APISession)
    console = Console()

    def read(uri: str, query: dict[str, str]) -> SimpleNamespace:
        """Return a failed device response after both site checks."""
        result = sdk_response(uri, query)
        if uri == f"/api/v1/sites/{SOURCE_SITE}/devices":
            result.status_code = status
        return result

    session.mist_get.side_effect = read
    outcome = ReadOnlySelection(session, console).run()
    assert outcome.status is SelectionStatus.FAILED
    assert outcome.selection is None
    assert outcome.write_authorized is False
    assert any("device inventory could not be read" in line for line in console.lines)
    assert all(call[0] == "mist_get" for call in session.method_calls)


def test_exhausted_device_choices_are_reported_without_writes() -> None:
    """Five invalid device choices end the composed selection with a visible reason."""
    session = Mock(spec=APISession)
    session.mist_get.side_effect = sdk_response
    console = Console()
    console.answers = iter(["1", "1", "1", "2", "1", "0", "0", "0", "0", "0"])
    outcome = ReadOnlySelection(session, console).run()
    assert outcome.status is SelectionStatus.FAILED
    assert outcome.selection is None
    assert outcome.selected_devices == ()
    assert outcome.write_authorized is False
    assert console.lines[-1] == "Too many invalid device selections. No selection was accepted."
    assert all(call[0] == "mist_get" for call in session.method_calls)


@pytest.mark.parametrize("failure", [requests.ConnectionError, requests.Timeout])
def test_failed_identity_read_stops_before_scope_discovery(failure: type[Exception]) -> None:
    """A failed identity read makes no organization or site request."""
    session = Mock(spec=APISession)
    session.mist_get.side_effect = failure("private transport detail")
    outcome = ReadOnlySelection(session, Console()).run()
    assert outcome.status is SelectionStatus.FAILED
    assert outcome.write_authorized is False
    assert "private transport detail" not in outcome.reason
    assert session.mist_get.call_count == 1


def test_duplicate_msp_roles_produce_one_choice() -> None:
    """Multiple roles for one MSP do not create duplicate menu choices."""
    session = Mock(spec=APISession)

    def read(uri: str, query: dict[str, str]) -> SimpleNamespace:
        """Return two compatible MSP grants and the normal discovery data."""
        result = sdk_response(uri, query)
        if uri == "/api/v1/self":
            result.data["privileges"].append({"scope": "msp", "msp_id": MSP, "role": "write", "msp_name": "MSP"})
        return result

    session.mist_get.side_effect = read
    outcome = ReadOnlySelection(session, Console()).run()
    assert outcome.status is SelectionStatus.SELECTED
    assert outcome.selection == CloneSelection(
        msp=ScopeChoice(MSP, "MSP"),
        source_org=ScopeChoice(SOURCE_ORG, "Source"),
        source_site=ScopeChoice(SOURCE_SITE, "Source site"),
        destination_org=ScopeChoice(DEST_ORG, "Destination"),
        destination_site=ScopeChoice(DEST_SITE, "[Name not reported]"),
    )
    assert outcome.write_authorized is False


def test_selected_msp_limits_organization_choices() -> None:
    """Do not offer another MSP's organization as a destination."""
    other_msp = "88888888-8888-8888-8888-888888888888"
    session = Mock(spec=APISession)
    console = Console()
    console.answers = iter(["2", "1", "1", "2", "q"])

    def read(uri: str, query: dict[str, str]) -> SimpleNamespace:
        """Return one organization for the selected MSP."""
        if uri == f"/api/v1/msps/{other_msp}/orgs":
            headers = {"X-Page-Total": "1", "X-Page-Limit": "100", "X-Page-Page": "1"}
            return SimpleNamespace(
                status_code=200, data=[{"id": SOURCE_ORG, "name": "Source"}], next=None, headers=headers
            )
        result = sdk_response(uri, query)
        if uri == "/api/v1/self":
            result.data["privileges"].append({"scope": "msp", "msp_id": other_msp, "role": "read"})
        return result

    session.mist_get.side_effect = read
    outcome = ReadOnlySelection(session, console).run()
    assert outcome.status is SelectionStatus.CANCELLED
    assert outcome.selection is None
    assert outcome.write_authorized is False
    assert [call.kwargs["uri"] for call in session.mist_get.call_args_list] == [
        "/api/v1/self",
        f"/api/v1/msps/{other_msp}/orgs",
        f"/api/v1/orgs/{SOURCE_ORG}/sites",
    ]
    assert all(call[0] == "mist_get" for call in session.method_calls)


@pytest.mark.parametrize("second_status", [200, 503])
def test_msp_paging_uses_sdk_get_and_discards_failed_selection(second_status: int) -> None:
    """Follow a checked continuation and stop before sites if the second page fails."""
    session = Mock(spec=APISession)
    next_uri = f"/api/v1/msps/{MSP}/orgs?page=2"

    def read(uri: str, query: dict[str, str] | None = None) -> SimpleNamespace:
        """Return two synthetic pages while keeping other reads on the normal fixture."""
        if uri == f"/api/v1/msps/{MSP}/orgs":
            headers = {"X-Page-Total": "2", "X-Page-Limit": "1", "X-Page-Page": "1"}
            return SimpleNamespace(
                status_code=200, data=[{"id": SOURCE_ORG, "name": "Source"}], next=next_uri, headers=headers
            )
        if uri == next_uri:
            headers = {"X-Page-Total": "2", "X-Page-Limit": "1", "X-Page-Page": "2"}
            return SimpleNamespace(
                status_code=second_status, data=[{"id": DEST_ORG, "name": "Destination"}], next=None, headers=headers
            )
        return sdk_response(uri, query or {})

    session.mist_get.side_effect = read
    outcome = ReadOnlySelection(session, Console()).run()
    assert outcome.write_authorized is False
    assert all(call[0] == "mist_get" for call in session.method_calls)
    assert any(call.args == (next_uri,) for call in session.mist_get.call_args_list)
    if second_status == 200:
        assert outcome.status is SelectionStatus.SELECTED
        assert outcome.selection == EXPECTED_SELECTION  # Both pages must resolve the same sites as one complete page.
    else:
        assert outcome.status is SelectionStatus.FAILED
        assert outcome.selection is None
        assert session.mist_get.call_count == 3


def test_conflicting_msp_names_stop_selection() -> None:
    """Conflicting MSP names stop the selection before an organization request."""
    session = Mock(spec=APISession)
    grants = [
        {"scope": "msp", "msp_id": MSP, "role": "read", "msp_name": "First"},
        {"scope": "msp", "msp_id": MSP, "role": "write", "msp_name": "Second"},
    ]
    session.mist_get.return_value = SimpleNamespace(status_code=200, data={"admin_id": ADMIN, "privileges": grants})
    outcome = ReadOnlySelection(session, Console()).run()
    assert outcome.status is SelectionStatus.FAILED
    assert outcome.write_authorized is False
    assert session.mist_get.call_count == 1


def test_organization_failure_stops_before_site_discovery() -> None:
    """A failed organization read cannot produce a partial selection."""
    session = Mock(spec=APISession)

    def read(uri: str, query: dict[str, str]) -> SimpleNamespace:
        """Return identity evidence, then fail the organization request."""
        if uri != "/api/v1/self":
            raise requests.Timeout("private transport detail")
        return sdk_response(uri, query)

    session.mist_get.side_effect = read
    outcome = ReadOnlySelection(session, Console()).run()
    assert outcome.status is SelectionStatus.FAILED
    assert outcome.selection is None
    assert "private transport detail" not in outcome.reason
    assert [call.kwargs["uri"] for call in session.mist_get.call_args_list] == [
        "/api/v1/self",
        f"/api/v1/msps/{MSP}/orgs",
    ]
