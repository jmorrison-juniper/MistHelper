"""Verify the installed Mist SDK and the shared-session transport boundary."""

from inspect import signature
from types import SimpleNamespace
from typing import Any

import pytest

import src.interfaces.portals.licensing_comparison.api as licensing_api
from src.interfaces.portals.licensing_comparison.api import ApiOutcome, MistApiRequester, OrganizationAccess
from src.interfaces.portals.licensing_comparison.service import LicensingComparisonService, ServiceContext


def test_installed_sdk_exposes_supported_methods_and_page_parameters() -> None:
    """Check the installed Mist SDK methods and explicit inventory pagination."""
    assert callable(licensing_api.self_api.getSelf)  # Require session-profile access.
    assert callable(licensing_api.msp_orgs_api.listMspOrgs)  # Require MSP organization discovery.
    assert callable(licensing_api.licenses_api.getOrgLicensesSummary)  # Require license summary access.
    assert callable(licensing_api.licenses_api.getOrgLicensesBySite)  # Require site license usage.
    assert callable(licensing_api.license_types_api.listLicenseTypes)  # Require catalog bundle metadata.
    parameters = signature(licensing_api.inventory_api.getOrgInventory).parameters  # Inspect the installed SDK.
    assert "limit" in parameters  # Require the explicit page-size argument.
    assert "page" in parameters  # Require the explicit page-number argument.


def test_profile_request_uses_the_supplied_shared_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pass the portal's Mist session object directly to the installed SDK."""
    session = object()  # Use a synthetic session marker instead of credentials.
    seen_sessions: list[object] = []  # Record the SDK argument.
    monkeypatch.setattr(
        licensing_api.self_api,
        "getSelf",
        lambda actual_session: (
            seen_sessions.append(actual_session) or SimpleNamespace(status_code=200, data={"privileges": []}, next=None)
        ),
    )  # Replace the network call with a local response.
    monkeypatch.setattr(
        licensing_api.RateLimitingUtils,
        "get_rate_limited_delay",
        lambda *_arguments: (None, 0.0),
    )  # Disable real waiting during the test.
    service = LicensingComparisonService(ServiceContext(session, "org-1", "Primary", {}))  # Reuse the supplied session.
    choices, errors = service.discover_organizations()  # Read the profile through the SDK boundary.
    assert choices == [{"org_id": "org-1", "name": "Primary", "source": "direct"}]  # Keep configured access.
    assert errors == []  # The synthetic response succeeds.
    assert seen_sessions == [session]  # Pass the identical session object to Mist.


def test_transport_error_does_not_expose_exception_text(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Keep a synthetic token out of route errors and service logs."""
    monkeypatch.setattr(
        licensing_api.RateLimitingUtils,
        "get_rate_limited_delay",
        lambda *_arguments: (None, 0.0),
    )  # Disable real waiting during the test.

    def fail_with_secret() -> Any:
        """Raise a synthetic transport error that contains a secret-like value."""
        raise RuntimeError("access_token=synthetic-secret")  # Test that exception text is not copied to output.

    requester = MistApiRequester(ServiceContext(object(), "org-1", "Primary", {}))  # Use the shared API wrapper.
    result = requester.request("getSelf", "org-1", fail_with_secret)  # Exercise the transport boundary.
    assert result.error == "getSelf could not reach Mist."  # Return a generic operator-facing error.
    assert "synthetic-secret" not in caplog.text  # Do not log the exception text.
    assert "RuntimeError" in caplog.text  # Keep the safe exception type for diagnosis.


MSP_ID = "msp-1"  # Synthetic MSP grant used by every discovery test.
ORGS_PATH = f"/api/v1/msps/{MSP_ID}/orgs"  # The only continuation path that the portal accepts.


def page(status: int, data: Any, next_link: str | None = None) -> SimpleNamespace:
    """Build a synthetic SDK response with the attributes that the portal reads."""
    return SimpleNamespace(status_code=status, data=data, next=next_link)  # No credentials or raw network data.


class PagedSession:
    """Serve queued synthetic pages to the real SDK continuation function."""

    def __init__(self, pages: dict[str, list[SimpleNamespace]]) -> None:
        """Store queued responses by URI and record each requested URI."""
        self.pages = pages  # Queue of responses for each URI.
        self.requested_uris: list[str] = []  # Record every continuation the SDK requests.

    def mist_get(self, uri: str) -> SimpleNamespace:
        """Return the next queued response for a URI, or a 500 when none is queued."""
        self.requested_uris.append(uri)  # Record the request before answering it.
        queue = self.pages.get(uri, [])
        return queue.pop(0) if queue else page(500, {})  # An unexpected request is a server error.


@pytest.fixture
def no_wait(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Remove real pacing and record each rate-limit sleep."""
    sleeps: list[float] = []  # Record every requested delay for the assertions.
    monkeypatch.setattr(licensing_api.RateLimitingUtils, "get_rate_limited_delay", lambda *_arguments: (None, 0.0))
    monkeypatch.setattr(licensing_api.time, "sleep", sleeps.append)
    return sleeps


def discover_msp(
    monkeypatch: pytest.MonkeyPatch, session: PagedSession, first_pages: dict[str, SimpleNamespace]
) -> tuple[list[dict[str, str]], list[ApiOutcome]]:
    """Run the real organization discovery with synthetic profile and MSP first pages."""
    grants = [{"scope": "msp", "msp_id": msp_id} for msp_id in first_pages]  # One grant for each MSP.
    monkeypatch.setattr(
        licensing_api.self_api,
        "getSelf",
        lambda _session: page(200, {"privileges": grants}),
    )  # Return the synthetic profile without a network call.
    monkeypatch.setattr(
        licensing_api.msp_orgs_api,
        "listMspOrgs",
        lambda _session, msp_id: first_pages[msp_id],
    )  # Return the synthetic first page for the named SDK call.
    context = ServiceContext(session, None, None, {})  # No direct organization is configured.
    return OrganizationAccess(context, MistApiRequester(context)).discover()  # Run the production discovery.


def org(org_id: str, name: str = "Name") -> dict[str, str]:
    """Build one synthetic MSP organization row."""
    return {"id": org_id, "name": name}  # Use a fake identifier and a fake name.


def test_msp_discovery_accumulates_every_page(monkeypatch: pytest.MonkeyPatch, no_wait: list[float]) -> None:
    """Read all pages of one MSP and keep rows from each page."""
    session = PagedSession({ORGS_PATH + "?page=2": [page(200, [org("org-b")])]})  # Serve page two through the SDK.
    choices, errors = discover_msp(
        monkeypatch,
        session,
        {MSP_ID: page(200, [org("org-a")], ORGS_PATH + "?page=2")},
    )
    assert [choice["org_id"] for choice in choices] == ["org-a", "org-b"]  # Keep both pages in order.
    assert {choice["source"] for choice in choices} == {"msp"}  # Mark each row as MSP access.
    assert errors == []  # A complete read reports no error.
    assert session.requested_uris == [ORGS_PATH + "?page=2"]  # Request exactly one continuation.


@pytest.mark.parametrize(
    "first_data",
    [{"id": "org-a"}, ["org-a"], [org("org-a"), "not-a-row"]],
    ids=["dict-body", "string-row", "mixed-row"],
)
def test_malformed_first_page_returns_error_without_choices(
    monkeypatch: pytest.MonkeyPatch, no_wait: list[float], first_data: Any
) -> None:
    """Reject a malformed first page instead of dropping its bad rows silently."""
    session = PagedSession({})
    choices, errors = discover_msp(monkeypatch, session, {MSP_ID: page(200, first_data)})
    assert choices == []  # The MSP snapshot is not usable.
    assert [error.error for error in errors] == [
        (
            "Mist returned an invalid organization list."
            if not isinstance(first_data, list)
            else "Mist returned an invalid or duplicate organization row."
        )
    ]  # Report the exact malformed shape.


def test_malformed_later_page_discards_earlier_pages(monkeypatch: pytest.MonkeyPatch, no_wait: list[float]) -> None:
    """Return no partial MSP data when a later page contains a malformed row."""
    session = PagedSession({ORGS_PATH + "?page=2": [page(200, [org("org-b"), ["bad"]])]})  # Bad row on page two.
    choices, errors = discover_msp(
        monkeypatch,
        session,
        {MSP_ID: page(200, [org("org-a")], ORGS_PATH + "?page=2")},
    )
    assert choices == []  # Page one must not survive a bad page two.
    assert len(errors) == 1  # Report one explicit discovery error.


@pytest.mark.parametrize(
    "bad_id",
    ["", " ", "org a", "../orgs", "org/1", "org\n1", "é", None, 42, ["org-a"]],
    ids=["empty", "blank", "space", "traversal", "slash", "newline", "unicode", "none", "integer", "list"],
)
def test_invalid_organization_identifier_is_rejected(
    monkeypatch: pytest.MonkeyPatch, no_wait: list[float], bad_id: Any
) -> None:
    """Refuse any row whose identifier cannot be a safe URL path segment."""
    choices, errors = discover_msp(
        monkeypatch,
        PagedSession({}),
        {MSP_ID: page(200, [org("org-a"), {"id": bad_id, "name": "Bad"}])},
    )
    assert choices == []  # The whole snapshot is refused.
    assert [error.error for error in errors] == ["Mist returned an invalid or duplicate organization row."]


def test_duplicate_identifier_in_one_page_is_rejected(monkeypatch: pytest.MonkeyPatch, no_wait: list[float]) -> None:
    """Refuse a snapshot that lists the same organization twice on one page."""
    choices, errors = discover_msp(
        monkeypatch,
        PagedSession({}),
        {MSP_ID: page(200, [org("org-a"), org("org-a", "Copy")])},
    )
    assert choices == []  # Duplicate identifiers make the snapshot untrustworthy.
    assert len(errors) == 1  # Report the duplicate once.


def test_duplicate_identifier_across_pages_is_rejected(monkeypatch: pytest.MonkeyPatch, no_wait: list[float]) -> None:
    """Refuse a snapshot that repeats an organization on a later page."""
    session = PagedSession({ORGS_PATH + "?page=2": [page(200, [org("org-a")])]})  # Repeat page-one identifier.
    choices, errors = discover_msp(
        monkeypatch,
        session,
        {MSP_ID: page(200, [org("org-a")], ORGS_PATH + "?page=2")},
    )
    assert choices == []  # The repeated row invalidates the whole snapshot.
    assert len(errors) == 1  # Report one explicit error.


def test_same_organization_across_separate_grants_is_deduplicated(
    monkeypatch: pytest.MonkeyPatch, no_wait: list[float]
) -> None:
    """Keep the normal one-choice result when two MSP grants list the same organization."""
    choices, errors = discover_msp(
        monkeypatch,
        PagedSession({}),
        {"msp-1": page(200, [org("org-a")]), "msp-2": page(200, [org("org-a"), org("org-b")])},
    )
    assert sorted(choice["org_id"] for choice in choices) == ["org-a", "org-b"]  # One choice per organization.
    assert errors == []  # Separate grants are valid input.


@pytest.mark.parametrize(
    "next_link",
    [
        ORGS_PATH,  # The initial URL must not repeat.
        ORGS_PATH + "?",  # An empty query is the initial URL too.
        "https://evil.example" + ORGS_PATH + "?page=2",  # A foreign scheme and host are refused.
        "//evil.example" + ORGS_PATH + "?page=2",  # A protocol-relative host is refused.
        "https:" + ORGS_PATH + "?page=2",  # A scheme without a host is refused.
        "/api/v1/msps/other/orgs?page=2",  # Another MSP path is refused.
        "/api/v1/orgs/org-a/licenses?page=2",  # A different API path is refused.
        ORGS_PATH + "?page=2#fragment",  # A fragment is refused.
        ORGS_PATH + "/../../orgs?page=2",  # A traversal path is refused.
        "../orgs?page=2",  # A relative traversal path is refused.
        ORGS_PATH + "?page=2 ",  # Whitespace is refused.
        "//[::1" + ORGS_PATH + "?page=2",  # A malformed bracketed host raises in urlsplit and is refused.
        "http://[bad" + ORGS_PATH + "?page=2",  # A malformed IPv6 host is refused without an exception.
        123,  # A non-string link is refused.
        ["/api/v1/msps/msp-1/orgs?page=2"],  # A list is refused, even though it names the right path.
        {"next": ORGS_PATH + "?page=2"},  # A dictionary is refused.
        True,  # A boolean link is refused.
    ],
    ids=[
        "initial",
        "empty-query",
        "foreign-scheme",
        "protocol-relative",
        "scheme-only",
        "other-msp",
        "other-path",
        "fragment",
        "traversal",
        "relative-traversal",
        "whitespace",
        "malformed-ipv6",
        "malformed-http-ipv6",
        "integer",
        "list",
        "dict",
        "boolean",
    ],
)
def test_unsafe_continuation_is_never_requested(
    monkeypatch: pytest.MonkeyPatch, no_wait: list[float], next_link: Any
) -> None:
    """Refuse every unsafe continuation before the SDK sends a request."""
    session = PagedSession({})  # No continuation response is queued.
    choices, errors = discover_msp(monkeypatch, session, {MSP_ID: page(200, [org("org-a")], next_link)})
    assert choices == []  # The MSP snapshot is incomplete, so it is refused.
    assert session.requested_uris == []  # The unsafe link never reached the SDK.
    assert len(errors) == 1  # Report one explicit continuation error.


def test_repeated_continuation_is_refused_after_one_request(
    monkeypatch: pytest.MonkeyPatch, no_wait: list[float]
) -> None:
    """Stop a loop where page two points back to itself."""
    session = PagedSession({ORGS_PATH + "?page=2": [page(200, [org("org-b")], ORGS_PATH + "?page=2")]})
    choices, errors = discover_msp(
        monkeypatch,
        session,
        {MSP_ID: page(200, [org("org-a")], ORGS_PATH + "?page=2")},
    )
    assert choices == []  # The loop makes the snapshot incomplete.
    assert session.requested_uris == [ORGS_PATH + "?page=2"]  # Only one continuation request is sent.
    assert len(errors) == 1  # Report one explicit error.


@pytest.mark.parametrize("status", [403, 500], ids=["forbidden", "server-error"])
def test_continuation_failure_returns_error_not_partial_pages(
    monkeypatch: pytest.MonkeyPatch, no_wait: list[float], status: int
) -> None:
    """Report a later-page HTTP failure and keep no earlier rows."""
    session = PagedSession({ORGS_PATH + "?page=2": [page(status, {})]})  # The continuation fails.
    choices, errors = discover_msp(
        monkeypatch,
        session,
        {MSP_ID: page(200, [org("org-a")], ORGS_PATH + "?page=2")},
    )
    assert choices == []  # Page one is not marked complete.
    assert len(errors) == 1  # Report one error for the MSP.
    assert errors[0].status_code == status  # Keep the Mist status for the operator.
    assert "may be incomplete" in (errors[0].error or "")  # Say the data is not complete.


def test_continuation_429_retries_once_with_the_same_prior_response(
    monkeypatch: pytest.MonkeyPatch, no_wait: list[float]
) -> None:
    """Retry a limited continuation once, using the same next link, then succeed."""
    session = PagedSession(
        {ORGS_PATH + "?page=2": [page(429, {}), page(200, [org("org-b")])]},  # Limited once, then accepted.
    )
    choices, errors = discover_msp(
        monkeypatch,
        session,
        {MSP_ID: page(200, [org("org-a")], ORGS_PATH + "?page=2")},
    )
    assert [choice["org_id"] for choice in choices] == ["org-a", "org-b"]  # The retry returns page two.
    assert errors == []  # The retry succeeded.
    assert session.requested_uris == [ORGS_PATH + "?page=2", ORGS_PATH + "?page=2"]  # Same link both times.
    assert no_wait == [60]  # Wait exactly one rate-limit window before the single retry.


def test_continuation_429_twice_stops_after_one_retry(monkeypatch: pytest.MonkeyPatch, no_wait: list[float]) -> None:
    """Stop after one bounded retry when Mist limits the continuation twice."""
    session = PagedSession({ORGS_PATH + "?page=2": [page(429, {}), page(429, {})]})  # Limited on both attempts.
    choices, errors = discover_msp(
        monkeypatch,
        session,
        {MSP_ID: page(200, [org("org-a")], ORGS_PATH + "?page=2")},
    )
    assert choices == []  # The snapshot is incomplete.
    assert len(session.requested_uris) == 2  # Exactly one retry is sent.
    assert errors[0].status_code == 429  # Keep the rate-limit status for the operator.
    assert no_wait == [60]  # Only one wait is recorded.
