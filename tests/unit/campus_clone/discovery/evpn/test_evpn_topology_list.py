"""Behavior tests for read-only EVPN topology list discovery with injected fake SDK responses."""

from dataclasses import dataclass, field
from typing import Any

import pytest
import requests

from src.interfaces.campus_clone.discovery.evpn.discovery import EvpnTopologyDiscovery
from src.interfaces.campus_clone.discovery.evpn.factory import EvpnDiscoveryFactory
from src.interfaces.campus_clone.discovery.evpn.schemas.checks.bounds import EvpnDiscoveryBounds
from src.interfaces.campus_clone.discovery.evpn.schemas.foundation.errors import EvpnDiscoveryError
from src.interfaces.campus_clone.discovery.evpn.schemas.foundation.limits import MAX_PAGE_SIZE, MAX_PAGES
from src.interfaces.campus_clone.discovery.evpn.schemas.records.topology import EvpnListResult

ORG_ID = "11111111-2222-4333-8444-555555555555"  # Organization ID that every request uses
OTHER_ORG_ID = "99999999-2222-4333-8444-555555555555"  # Organization ID that entries must not name
SECRET_TEXT = "SECRET-TOKEN-VALUE-123"  # Canary text that must never reach an error message
SESSION: Any = object()  # Stand-in session, because the fake read functions never use it


def topology_uuid(index: int) -> str:
    """Return a valid, unique topology UUID for the given index."""
    return f"00000000-0000-4000-8000-{index:012x}"  # Fixed prefix, index in the last group


def topology_entry(index: int, **overrides: Any) -> dict[str, Any]:
    """Build one valid list entry with keyword overrides for the case under test."""
    entry: dict[str, Any] = {"id": topology_uuid(index), "org_id": ORG_ID, "name": f"topology-{index}"}
    entry.update(overrides)  # Apply the case-specific fields
    return entry


@dataclass
class FakeResponse:
    """Stand-in for the SDK response with the attributes that the validator reads."""

    status_code: Any = 200  # HTTP status that the fake response reports
    data: Any = field(default_factory=list)  # Body that the fake response reports


class FakeListFunction:
    """Read function fake that serves scripted pages and records each keyword argument set."""

    def __init__(self, pages: dict[int, Any]) -> None:
        """Store the scripted pages. A value that is an exception is raised instead of returned."""
        self._pages = pages  # Scripted response or exception for each page number
        self.calls: list[dict[str, Any]] = []  # Keyword arguments of each call, in call order

    def __call__(
        self,
        mist_session: Any,
        org_id: str,
        for_site: str | None = None,
        limit: int | None = None,
        page: int | None = None,
    ) -> Any:
        """Return the scripted page, or raise the scripted exception, and record the call."""
        self.calls.append({"org_id": org_id, "for_site": for_site, "limit": limit, "page": page})  # Keep the call
        scripted = self._pages.get(page if page is not None else 0, FakeResponse())  # Default to an empty page
        if isinstance(scripted, Exception):  # A scripted failure is raised as the SDK would raise it
            raise scripted
        return scripted


def build_discovery(pages: dict[int, Any]) -> tuple[EvpnTopologyDiscovery, FakeListFunction]:
    """Build a discovery with the fake list function and a get function that must never be called."""
    fake_list = FakeListFunction(pages)  # Scripted list pages with call recording
    discovery = EvpnDiscoveryFactory.build(fake_list, _forbidden_get, _forbidden_site_get)  # Inject the reads
    return discovery, fake_list


def _forbidden_get(mist_session: Any, org_id: str, evpn_topology_id: str) -> Any:
    """Fail the test when a list discovery calls the organization detail read."""
    raise AssertionError("list discovery must not call the detail read")


def _forbidden_site_get(mist_session: Any, site_id: str, evpn_topology_id: str) -> Any:
    """Fail the test when a list discovery calls the site detail read."""
    raise AssertionError("list discovery must not call the site detail read")


def small_bounds(page_size: int = 2, max_pages: int = 5, max_topologies: int = 50) -> EvpnDiscoveryBounds:
    """Return bounds that keep each case small while staying inside the fixed ceilings."""
    return EvpnDiscoveryBounds(page_size=page_size, max_pages=max_pages, max_topologies=max_topologies)


class TestListHappyPath:
    """Valid pages produce one ordered result that never claims completeness."""

    def test_two_pages_are_merged_in_order_and_marked_incomplete(self) -> None:
        """A short final page ends the list, and the result keeps page order with no completeness claim."""
        pages = {
            1: FakeResponse(data=[topology_entry(1), topology_entry(2)]),  # Full page of the requested size
            2: FakeResponse(data=[topology_entry(3, name=None)]),  # Short page marks the end of the list
        }
        discovery, fake_list = build_discovery(pages)  # Inject the scripted pages
        result = discovery.discover(SESSION, ORG_ID, bounds=small_bounds())  # Run the bounded discovery

        assert [t.topology_id for t in result.topologies] == [topology_uuid(i) for i in (1, 2, 3)]  # Order kept
        assert result.page_count == 2  # Both pages were read
        assert result.complete is False  # The list endpoint proves no completeness
        assert "complete inventory" in result.not_proven  # The limit is named for the caller
        assert result.topologies[2].name is None  # A missing name stays None

    def test_every_request_passes_scope_and_paging_in_sdk_order(self) -> None:
        """Each list call passes the scope, the page size, and the page number in the SDK order."""
        pages = {1: FakeResponse(data=[])}  # One empty page ends the list at once
        discovery, fake_list = build_discovery(pages)  # Inject the scripted page
        discovery.discover(SESSION, ORG_ID, for_site="false", bounds=small_bounds(page_size=5))  # Scope the read

        assert fake_list.calls == [{"org_id": ORG_ID, "for_site": "false", "limit": 5, "page": 1}]  # Exact call

    def test_empty_organization_returns_no_topologies(self) -> None:
        """An empty first page is a valid empty list, and the result still makes no completeness claim."""
        discovery, _ = build_discovery({1: FakeResponse(data=[])})  # Empty first page
        result = discovery.discover(SESSION, ORG_ID, bounds=small_bounds())  # Run the discovery

        assert isinstance(result, EvpnListResult)  # The result type is the list record
        assert result.topologies == ()  # No entries were returned
        assert result.complete is False  # Empty still does not prove completeness


class TestListBounds:
    """Discovery rejects, rather than truncates, any list that exceeds its bounds."""

    def test_full_last_page_at_the_page_bound_is_rejected(self) -> None:
        """A list that still has a full page at the last allowed page is not truncated silently."""
        pages = {
            1: FakeResponse(data=[topology_entry(1), topology_entry(2)]),  # Full page
            2: FakeResponse(data=[topology_entry(3), topology_entry(4)]),  # Full page at the bound
        }
        discovery, _ = build_discovery(pages)  # Inject the scripted pages
        with pytest.raises(EvpnDiscoveryError, match="did not end within 2 pages"):  # Bound reached
            discovery.discover(SESSION, ORG_ID, bounds=small_bounds(max_pages=2))

    def test_collection_above_max_topologies_is_rejected(self) -> None:
        """More topologies than the bound allows raise an error instead of a partial result."""
        pages = {
            1: FakeResponse(data=[topology_entry(1), topology_entry(2)]),
            2: FakeResponse(data=[topology_entry(3)]),
        }
        discovery, _ = build_discovery(pages)  # Inject three topologies across two pages
        with pytest.raises(EvpnDiscoveryError, match="more than 2 EVPN topologies"):  # Count bound exceeded
            discovery.discover(SESSION, ORG_ID, bounds=small_bounds(max_topologies=2))

    def test_page_with_more_entries_than_requested_is_rejected(self) -> None:
        """A server that returns more entries than the page size allowed is inconsistent."""
        pages = {1: FakeResponse(data=[topology_entry(1), topology_entry(2), topology_entry(3)])}
        discovery, _ = build_discovery(pages)  # Page holds three entries for a page size of two
        with pytest.raises(EvpnDiscoveryError, match="above the requested page size of 2"):  # Excess entries
            discovery.discover(SESSION, ORG_ID, bounds=small_bounds(page_size=2))

    @pytest.mark.parametrize(
        ("field_name", "kwargs"),
        [
            ("page_size", {"page_size": 0}),  # Below the minimum
            ("page_size", {"page_size": MAX_PAGE_SIZE + 1}),  # Above the ceiling
            ("max_pages", {"max_pages": MAX_PAGES + 1}),  # Above the page ceiling
            ("max_topologies", {"max_topologies": True}),  # bool is not an integer bound
        ],
    )
    def test_invalid_bounds_are_rejected_before_any_request(self, field_name: str, kwargs: dict[str, Any]) -> None:
        """A bound outside its range fails when the bounds are built, so no request can run."""
        with pytest.raises(EvpnDiscoveryError, match=field_name):  # Name the bad bound in the error
            EvpnDiscoveryBounds(**kwargs)


class TestListResponseValidation:
    """Each invalid status, body, or entry raises an error that names the field."""

    @pytest.mark.parametrize(
        ("response", "message"),
        [
            (FakeResponse(status_code=401), "authorization is missing"),  # Token lacks the right
            (FakeResponse(status_code=403), "authorization is missing"),  # Token lacks the right
            (FakeResponse(status_code=500), "HTTP 500"),  # Server error
            (FakeResponse(status_code=True), "integer HTTP status"),  # bool is not a status
            (FakeResponse(status_code=204), "unexpected HTTP status 204"),  # Not the success status
            (FakeResponse(data={"id": topology_uuid(1)}), "must be a list"),  # Object instead of an array
            (FakeResponse(data=["not-an-object"]), "topology entry 1 must be an object"),  # Scalar entry
            (FakeResponse(data=[topology_entry(1, org_id=OTHER_ORG_ID)]), "different organization"),  # Foreign org
            (FakeResponse(data=[topology_entry(1, org_id=None)]), "org_id must be a string"),  # Org is required
            (FakeResponse(data=[topology_entry(1, id="not-a-uuid")]), "must be a UUID"),  # Bad identifier
            (FakeResponse(data=[topology_entry(1, for_site="yes")]), "for_site must be a boolean"),  # Bad flag
        ],
    )
    def test_invalid_response_raises_named_error(self, response: FakeResponse, message: str) -> None:
        """Each invalid response fails closed and names the problem without reading the body."""
        discovery, _ = build_discovery({1: response})  # Inject the invalid response for page 1
        with pytest.raises(EvpnDiscoveryError, match=message):  # The error names the field or status
            discovery.discover(SESSION, ORG_ID, bounds=small_bounds())

    def test_missing_status_is_never_treated_as_success(self) -> None:
        """A response object without a status code raises an error."""
        discovery, _ = build_discovery({1: object()})  # Response object with no attributes at all
        with pytest.raises(EvpnDiscoveryError, match="no integer HTTP status code"):  # Missing status
            discovery.discover(SESSION, ORG_ID, bounds=small_bounds())

    def test_identifier_repeated_across_pages_is_rejected(self) -> None:
        """The same topology identifier on two pages is ambiguous and raises an error."""
        pages = {
            1: FakeResponse(data=[topology_entry(1), topology_entry(2)]),  # Full first page
            2: FakeResponse(data=[topology_entry(2)]),  # Repeats topology 2 from page 1
        }
        discovery, _ = build_discovery(pages)  # Inject the repeated identifier
        with pytest.raises(EvpnDiscoveryError, match="repeat one identifier"):  # Duplicate detected
            discovery.discover(SESSION, ORG_ID, bounds=small_bounds())

    def test_invalid_scope_is_rejected_before_any_request(self) -> None:
        """A scope value outside the enum raises before the list function is called."""
        discovery, fake_list = build_discovery({1: FakeResponse()})  # Scripted page that must never be read
        with pytest.raises(EvpnDiscoveryError, match="for_site must be one of"):  # Bad scope
            discovery.discover(SESSION, ORG_ID, for_site="all", bounds=small_bounds())
        assert fake_list.calls == []  # No request was sent


class TestListTransportFailures:
    """Transport failures raise a safe error that carries no SDK text and no cause."""

    def test_transport_error_text_is_not_exposed(self) -> None:
        """A request exception with secret text raises a safe error with the cause removed."""
        failure = requests.ConnectionError(f"connection refused with token {SECRET_TEXT}")  # Text with a secret
        discovery, _ = build_discovery({1: failure})  # Inject the transport failure
        with pytest.raises(EvpnDiscoveryError) as caught:  # Capture the safe error
            discovery.discover(SESSION, ORG_ID, bounds=small_bounds())

        assert SECRET_TEXT not in str(caught.value)  # The message never repeats the SDK text
        assert caught.value.__cause__ is None  # The cause chain is removed
        assert caught.value.__suppress_context__ is True  # Implicit context is suppressed too
        assert "listOrgEvpnTopologies failed before a response" in str(caught.value)  # Safe operation name

    def test_oserror_is_treated_as_transport_failure(self) -> None:
        """An OS-level socket failure is also a transport failure and raises the safe error."""
        discovery, _ = build_discovery({1: OSError("network unreachable")})  # OS failure on page 1
        with pytest.raises(EvpnDiscoveryError, match="before a response"):  # Safe error for transport
            discovery.discover(SESSION, ORG_ID, bounds=small_bounds())

    def test_timeout_text_is_not_exposed(self) -> None:
        """A request timeout with secret text raises a safe error with the cause removed."""
        failure = requests.Timeout(f"timed out with token {SECRET_TEXT}")  # Timeout text with a secret
        discovery, _ = build_discovery({1: failure})  # Inject the timeout on page 1
        with pytest.raises(EvpnDiscoveryError) as caught:  # Capture the safe error
            discovery.discover(SESSION, ORG_ID, bounds=small_bounds())

        assert SECRET_TEXT not in str(caught.value)  # The message never repeats the SDK text
        assert caught.value.__cause__ is None  # The cause chain is removed

    def test_transport_failure_has_no_exception_context(self) -> None:
        """Regression: the safe error is raised after the handler ends, so the SDK error is not in __context__."""
        failure = requests.ConnectionError(f"connection reset with token {SECRET_TEXT}")  # Private transport text
        discovery, _ = build_discovery({1: failure})  # Inject the failure on page 1
        with pytest.raises(EvpnDiscoveryError) as caught:  # Capture the safe error
            discovery.discover(SESSION, ORG_ID, bounds=small_bounds())

        assert caught.value.__context__ is None  # The original transport error is not chained
        assert caught.value.__cause__ is None  # No explicit cause is attached either
        assert SECRET_TEXT not in str(caught.value)  # The private text never reaches the message


class TestDefaultReadWiring:
    """The factory wires the package to the Mist SDK read functions only."""

    def test_default_functions_are_the_sdk_read_calls(self) -> None:
        """The factory uses listOrgEvpnTopologies and getOrgEvpnTopology, which are both read-only."""
        from mistapi.api.v1.orgs import evpn_topologies as org_evpn_api  # Import the organization SDK module
        from mistapi.api.v1.sites import evpn_topologies as site_evpn_api  # Import the site SDK module under test

        discovery = EvpnDiscoveryFactory.build_read_only()  # Build with the production SDK read functions
        assert discovery._list_function is org_evpn_api.listOrgEvpnTopologies  # Default list read
        assert discovery._get_function is org_evpn_api.getOrgEvpnTopology  # Default organization detail read
        assert discovery._get_site_function is site_evpn_api.getSiteEvpnTopology  # Default site detail read
