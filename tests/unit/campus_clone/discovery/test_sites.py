"""Behavior tests for read-only organization site discovery with injected fake responses."""

import dataclasses
import logging
from dataclasses import dataclass, field
from typing import Any

import pytest
import requests
from requests.structures import CaseInsensitiveDict

from src.interfaces.campus_clone.discovery.site.site_list.composition import SiteDiscoveryComposition
from src.interfaces.campus_clone.discovery.site.site_list.schema.errors import SiteDiscoveryError
from src.interfaces.campus_clone.discovery.site.site_list.schema.inputs import DiscoveryBounds
from src.interfaces.campus_clone.discovery.site.site_list.schema.records import SiteDiscoveryResult

ORG_ID = "11111111-2222-4333-8444-555555555555"  # Valid organization ID that every request uses
OTHER_ORG_ID = "99999999-2222-4333-8444-555555555555"  # Organization ID that entries must not name
SECRET_TEXT = "SECRET-TOKEN-VALUE-123"  # Canary text that must never reach an error or a log
DEFAULT_BOUNDS = DiscoveryBounds()  # Shared immutable default so no call sits in an argument default


def site_uuid(index: int) -> str:
    """Return a valid, unique site UUID for the given index."""
    return f"00000000-0000-4000-8000-{index:012x}"  # Fixed prefix, index in the last group


def site_entry(index: int, **overrides: Any) -> dict[str, Any]:
    """Build one valid site entry with keyword overrides for the case under test."""
    entry: dict[str, Any] = {"id": site_uuid(index), "org_id": ORG_ID, "name": f"site-{index}"}
    entry.update(overrides)  # Apply the case-specific fields
    return entry


def headers(total: Any, limit: Any, page: Any) -> CaseInsensitiveDict[str]:
    """Build the three paging headers in the case-insensitive form that the SDK response uses."""
    return CaseInsensitiveDict({"X-Page-Total": str(total), "X-Page-Limit": str(limit), "X-Page-Page": str(page)})


@dataclass
class FakeResponse:
    """Stand-in for the SDK response with the attributes that the validator reads."""

    status_code: Any = 200  # HTTP status that the fake response reports
    data: Any = field(default_factory=list)  # Body that the fake response reports
    headers: Any = None  # Paging headers that the fake response reports
    next: Any = None  # Next-page marker, which the module must ignore


def build_pages(sites: list[dict[str, Any]], page_size: int) -> dict[int, FakeResponse]:
    """Split the sites into correct pages with correct paging headers, keyed by page number."""
    total = len(sites)  # Total that every page must agree on
    page_count = max(1, (total + page_size - 1) // page_size)  # Empty organizations still have page 1
    pages: dict[int, FakeResponse] = {}  # Collect the responses by page number
    for page_number in range(1, page_count + 1):  # Build each page in order
        start = (page_number - 1) * page_size  # Index of the first site on this page
        chunk = sites[start : start + page_size]  # Sites that belong on this page
        pages[page_number] = FakeResponse(data=chunk, headers=headers(total, page_size, page_number))
    return pages


class ScriptedSiteList:
    """Fake read function that returns scripted pages, raises scripted errors, and records each call."""

    def __init__(self, pages: dict[int, object]) -> None:
        """Store the scripted outcome for each page number."""
        self.pages = pages  # Scripted response or exception for each page number
        self.calls: list[tuple[object, str, int | None, int | None]] = []  # Every call argument set

    def __call__(
        self,
        mist_session: object,
        org_id: str,
        limit: int | None = None,
        page: int | None = None,
    ) -> object:
        """Record the call, then return or raise the scripted outcome for the requested page."""
        self.calls.append((mist_session, org_id, limit, page))  # Keep the arguments for the assertions
        outcome = self.pages[page]  # Look up the scripted outcome for the requested page
        if isinstance(outcome, Exception):  # Simulate a transport failure
            raise outcome
        return outcome


def discover(
    pages: dict[int, object],
    bounds: DiscoveryBounds = DEFAULT_BOUNDS,
    org_id: str = ORG_ID,
) -> tuple[SiteDiscoveryResult, ScriptedSiteList]:
    """Run one discovery against scripted pages and return the result with its recorded calls."""
    fake = ScriptedSiteList(pages)  # Build the scripted read function
    result = SiteDiscoveryComposition(fake).discovery().discover(object(), org_id, bounds)  # Run once
    return result, fake


def expect_error(
    pages: dict[int, object],
    bounds: DiscoveryBounds = DEFAULT_BOUNDS,
    message: str | None = None,
) -> ScriptedSiteList:
    """Run a discovery that must fail with a message that matches the pattern, then return the recorded calls."""
    fake = ScriptedSiteList(pages)  # Build the scripted read function
    with pytest.raises(SiteDiscoveryError, match=message):
        SiteDiscoveryComposition(fake).discovery().discover(object(), ORG_ID, bounds)  # Must raise, never return
    return fake


def test_multi_page_result_collects_every_site_in_order() -> None:
    """Five sites at page size two need three requests, and the result keeps page order."""
    sites = [site_entry(index) for index in range(1, 6)]  # Five valid sites
    result, fake = discover(build_pages(sites, page_size=2), DiscoveryBounds(page_size=2))
    assert [call[3] for call in fake.calls] == [1, 2, 3]  # Pages requested in order, nothing else
    assert all(call[2] == 2 for call in fake.calls)  # Every request used the same page size
    assert [record.site_id for record in result.sites] == [site_uuid(index) for index in range(1, 6)]
    assert (result.total, result.page_count) == (5, 3)
    assert result.org_id == ORG_ID


def test_empty_organization_needs_exactly_one_request() -> None:
    """A total of zero with one valid page returns no sites and makes no extra request."""
    result, fake = discover(build_pages([], page_size=100))
    assert len(fake.calls) == 1  # Page 1 alone proves the organization is empty
    assert result.sites == () and result.total == 0 and result.page_count == 1


def test_result_is_immutable_and_lists_unproven_claims() -> None:
    """The result is frozen and names the claims that a candidate list cannot prove."""
    result, _ = discover(build_pages([site_entry(1)], page_size=10), DiscoveryBounds(page_size=10))
    with pytest.raises(dataclasses.FrozenInstanceError):  # Mutation must fail
        result.total = 99  # type: ignore[misc]
    assert "consistent snapshot" in result.not_proven
    assert "write authorization" in result.not_proven


@pytest.mark.parametrize("missing", ["X-Page-Total", "X-Page-Limit", "X-Page-Page"])
def test_absent_paging_header_fails_closed(missing: str) -> None:
    """A missing paging header is missing evidence, so the discovery must fail."""
    page = build_pages([site_entry(1)], page_size=10)[1]
    del page.headers[missing]  # Remove one header from an otherwise valid response
    fake = expect_error({1: page}, message=f"paging header {missing} is absent")
    assert len(fake.calls) == 1  # The missing header is found on page one, so no later page is read


@pytest.mark.parametrize("bad_value", ["", " 5", "-1", "1.5", "abc", "1e3", "0000000000"])
def test_malformed_paging_header_fails_closed(bad_value: str) -> None:
    """A paging header with signs, spaces, text, or too many digits must fail."""
    page = build_pages([site_entry(1)], page_size=10)[1]
    page.headers["X-Page-Total"] = bad_value  # Replace the total with malformed text
    fake = expect_error({1: page}, message="paging header X-Page-Total is malformed")
    assert len(fake.calls) == 1  # The malformed total stops the read on page one


def test_response_without_headers_fails_closed() -> None:
    """A response with no header mapping has no paging evidence and must fail."""
    page = FakeResponse(data=[site_entry(1)], headers=None)
    fake = expect_error({1: page}, message="response has no paging headers")
    assert len(fake.calls) == 1  # The missing evidence stops the read on page one


@pytest.mark.parametrize("status", [401, 403])
def test_authorization_failure_is_named(status: int, caplog: pytest.LogCaptureFixture) -> None:
    """A 401 or 403 names the authorization problem and never logs the response body."""
    caplog.set_level(logging.DEBUG)  # Capture every log line that the module writes
    page = FakeResponse(status_code=status, data={"detail": SECRET_TEXT})
    with pytest.raises(SiteDiscoveryError, match="authorization is missing"):
        SiteDiscoveryComposition(ScriptedSiteList({1: page})).discovery().discover(object(), ORG_ID)
    assert SECRET_TEXT not in caplog.text  # The body must never reach a log


@pytest.mark.parametrize(
    ("status", "message"),
    [
        (404, "Mist returned client error HTTP 404"),
        (500, "Mist returned server error HTTP 500"),
        (302, "Mist returned unexpected HTTP status 302"),
    ],
)
def test_other_non_200_statuses_fail(status: int, message: str) -> None:
    """Any status other than HTTP 200 must fail and name the status class, even when the body looks valid."""
    page = build_pages([site_entry(1)], page_size=10)[1]
    page.status_code = status  # Replace the status with the case under test
    fake = expect_error({1: page}, message=message)
    assert len(fake.calls) == 1  # The status check stops the read before any entry is parsed


def test_non_list_body_fails_closed() -> None:
    """A JSON object where the site list belongs must fail."""
    page = build_pages([site_entry(1)], page_size=10)[1]
    page.data = {"sites": [site_entry(1)]}  # Wrong body shape
    fake = expect_error({1: page}, DiscoveryBounds(page_size=10), message="response body must be a list of sites")
    assert len(fake.calls) == 1


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"id": None}, "site entry 1 id must be a string"),
        ({"id": "not-a-uuid"}, "site entry 1 id must be a UUID"),
        ({"id": 12345}, "site entry 1 id must be a string"),
        ({"org_id": None}, "site entry 1 org_id must be a string"),
        ({"org_id": "bad-org"}, "site entry 1 org_id must be a UUID"),
        ({"org_id": OTHER_ORG_ID}, "site entry 1 names a different organization"),
    ],
)
def test_malformed_missing_or_wrong_ids_fail(overrides: dict[str, Any], message: str) -> None:
    """A site without a valid site ID, or with a missing or foreign organization ID, must fail and name the field."""
    entry = site_entry(1)
    entry.update(overrides)  # Apply the malformed or foreign identifier under test
    fake = expect_error({1: FakeResponse(data=[entry], headers=headers(1, 100, 1))}, message=message)
    assert len(fake.calls) == 1


def test_entry_that_is_not_an_object_fails() -> None:
    """A list item that is not a JSON object must fail and name its position."""
    fake = expect_error(
        {1: FakeResponse(data=["site-1"], headers=headers(1, 100, 1))}, message="site entry 1 must be an object"
    )
    assert len(fake.calls) == 1


def test_duplicate_site_id_across_pages_fails_case_insensitively() -> None:
    """The same site ID on two pages, written in different case, must fail and name the repeated entry."""
    first = site_entry(1)
    second = site_entry(2, id=site_uuid(1).upper())  # Same UUID with upper-case letters on page two
    pages = {
        1: FakeResponse(data=[first], headers=headers(2, 1, 1)),
        2: FakeResponse(data=[second], headers=headers(2, 1, 2)),
    }
    fake = expect_error(pages, DiscoveryBounds(page_size=1), message="site entry 2 repeats an earlier site ID")
    assert len(fake.calls) == 2  # Both pages are read before the repeated ID is found


def test_count_drift_between_pages_fails() -> None:
    """A total that changes between pages means the count drifted, so the discovery must fail."""
    pages = build_pages([site_entry(index) for index in range(1, 6)], page_size=2)
    pages[2].headers["X-Page-Total"] = "4"  # Page two reports a smaller total than page one
    fake = expect_error(pages, DiscoveryBounds(page_size=2))
    assert len(fake.calls) == 2  # The drift is found on page two, before page three is read


def test_short_page_fails() -> None:
    """A page with fewer entries than its headers imply is incomplete and must fail."""
    pages = build_pages([site_entry(index) for index in range(1, 6)], page_size=2)
    pages[2].data = pages[2].data[:1]  # Drop one site from a full page
    fake = expect_error(
        pages, DiscoveryBounds(page_size=2), message="page 2 holds 1 site entries but the paging headers imply 2"
    )
    assert len(fake.calls) == 2  # The short page is found on page two, before page three is read


def test_page_with_more_entries_than_page_size_fails() -> None:
    """A page with more entries than the page size is inconsistent and must fail."""
    pages = build_pages([site_entry(index) for index in range(1, 6)], page_size=2)
    pages[1].data = pages[1].data + [site_entry(9)]  # Add an extra site to page one
    fake = expect_error(
        pages, DiscoveryBounds(page_size=2), message="page 1 holds 3 site entries but the paging headers imply 2"
    )
    assert len(fake.calls) == 1


def test_page_header_that_names_another_page_fails() -> None:
    """A response that names a different page than the request asked for must fail."""
    pages = build_pages([site_entry(index) for index in range(1, 4)], page_size=2)
    pages[2].headers["X-Page-Page"] = "3"  # Page two claims to be page three
    fake = expect_error(
        pages, DiscoveryBounds(page_size=2), message="paging header names page 3 but page 2 was requested"
    )
    assert len(fake.calls) == 2


def test_page_size_header_that_differs_from_request_fails() -> None:
    """Mist applying a different page size than requested must fail, not be accepted."""
    page = build_pages([site_entry(1)], page_size=10)[1]
    page.headers["X-Page-Limit"] = "5"  # Mist reports a smaller page size than requested
    fake = expect_error(
        {1: page}, DiscoveryBounds(page_size=10), message="paging header names page size 5 but 10 was requested"
    )
    assert len(fake.calls) == 1


def test_total_above_record_limit_is_rejected_without_truncation() -> None:
    """A total above the record bound must fail after one request, and no sites are returned."""
    pages = build_pages([site_entry(index) for index in range(1, 6)], page_size=2)
    fake = expect_error(pages, DiscoveryBounds(page_size=2, max_records=4))
    assert len(fake.calls) == 1  # Only page one was read, so the bound stopped the work early


def test_page_count_above_page_limit_is_rejected() -> None:
    """A total that needs more pages than the bound allows must fail after one request."""
    pages = build_pages([site_entry(index) for index in range(1, 4)], page_size=1)
    fake = expect_error(pages, DiscoveryBounds(page_size=1, max_pages=2))
    assert len(fake.calls) == 1  # The page bound stopped the work before page two


@pytest.mark.parametrize(
    "kwargs",
    [{"page_size": 0}, {"page_size": 1001}, {"max_pages": 0}, {"max_records": 10001}, {"page_size": True}],
)
def test_bounds_outside_fixed_ceilings_are_rejected(kwargs: dict[str, Any]) -> None:
    """Bounds that are zero, above the ceiling, or boolean must fail before any request."""
    with pytest.raises(SiteDiscoveryError):
        DiscoveryBounds(**kwargs)


def test_invalid_organization_id_makes_no_request() -> None:
    """A malformed organization ID must fail before the read function is called."""
    fake = ScriptedSiteList({})
    with pytest.raises(SiteDiscoveryError):
        SiteDiscoveryComposition(fake).discovery().discover(object(), "not-an-org")
    assert fake.calls == []


def test_transport_failure_hides_exception_text_and_secret(caplog: pytest.LogCaptureFixture) -> None:
    """A transport error must raise a safe error with no cause, and its text must not reach logs."""
    caplog.set_level(logging.DEBUG)  # Capture every log line that the module writes
    error = requests.ConnectionError(f"connection failed token={SECRET_TEXT}")  # Error with a secret in its text
    with pytest.raises(SiteDiscoveryError) as raised:
        SiteDiscoveryComposition(ScriptedSiteList({1: error})).discovery().discover(object(), ORG_ID)
    assert raised.value.__cause__ is None  # The SDK exception was not chained
    assert raised.value.__context__ is None  # The private SDK exception is not retained
    assert SECRET_TEXT not in str(raised.value)  # The message does not carry the secret
    assert SECRET_TEXT not in caplog.text  # The log carries only the error type name


def test_connection_timeout_on_later_page_fails_without_partial_result(caplog: pytest.LogCaptureFixture) -> None:
    """A connection timeout on page two must raise a safe error and never return the sites from page one."""
    caplog.set_level(logging.DEBUG)  # Capture every log line that the module writes
    pages = build_pages([site_entry(1), site_entry(2)], page_size=1)  # Two pages, one site each
    timeout = requests.exceptions.Timeout(f"read timed out token={SECRET_TEXT}")  # Timeout with a secret in its text
    fake = ScriptedSiteList({1: pages[1], 2: timeout})  # Page one succeeds, page two times out
    with pytest.raises(SiteDiscoveryError, match="before a response") as raised:
        SiteDiscoveryComposition(fake).discovery().discover(object(), ORG_ID, DiscoveryBounds(page_size=1))
    assert [call[3] for call in fake.calls] == [1, 2]  # The timeout stops the read on page two
    assert raised.value.__cause__ is None  # The SDK timeout was not chained
    assert SECRET_TEXT not in str(raised.value)  # The message does not carry the secret
    assert SECRET_TEXT not in caplog.text  # The log carries only the error type name


def test_real_sdk_call_uses_only_mist_get_and_sends_paging_query() -> None:
    """The default SDK read path sends one GET with limit and page, and no write method is called."""

    class ReadOnlySession:
        """Session fake that serves one GET and fails on any write method."""

        def __init__(self, response: FakeResponse) -> None:
            """Store the response and record each GET request."""
            self.response = response  # Response that the GET returns
            self.get_calls: list[tuple[str, dict[str, str]]] = []  # Recorded URI and query pairs

        def mist_get(self, uri: str, query: dict[str, str]) -> FakeResponse:
            """Record the GET request and return the scripted response."""
            self.get_calls.append((uri, dict(query)))  # Keep the request for the assertions
            return self.response

        def mist_post(self, *args: object, **kwargs: object) -> None:
            """Fail the test if a write call is made."""
            raise AssertionError("write method mist_post must not be called")

        def mist_put(self, *args: object, **kwargs: object) -> None:
            """Fail the test if a write call is made."""
            raise AssertionError("write method mist_put must not be called")

        def mist_delete(self, *args: object, **kwargs: object) -> None:
            """Fail the test if a write call is made."""
            raise AssertionError("write method mist_delete must not be called")

        def mist_post_file(self, *args: object, **kwargs: object) -> None:
            """Fail the test if a write call is made."""
            raise AssertionError("write method mist_post_file must not be called")

    session = ReadOnlySession(FakeResponse(data=[site_entry(1)], headers=headers(1, 100, 1)))
    result = SiteDiscoveryComposition().discovery().discover(session, ORG_ID)  # Use the default SDK read function
    assert session.get_calls == [(f"/api/v1/orgs/{ORG_ID}/sites", {"limit": "100", "page": "1"})]
    assert [record.site_id for record in result.sites] == [site_uuid(1)]


def test_site_name_may_be_absent() -> None:
    """A site entry with no name is valid, and the record keeps the name as None."""
    entry = site_entry(1)
    del entry["name"]  # Remove the optional name field
    result, _ = discover(build_pages([entry], page_size=10), DiscoveryBounds(page_size=10))
    assert result.sites[0].name is None
