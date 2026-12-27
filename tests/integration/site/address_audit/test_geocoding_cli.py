"""Check the menu 195 browser policy with real dispatch, row resolution, and a private SQLite cache."""

import json  # Decode synthetic response bodies through the normal JSON error path.
from pathlib import Path  # Keep all audit input and output in the temporary directory.
from unittest.mock import MagicMock  # Replace only external services and operator answers.

import pytest  # Exercise each supported invocation with isolated settings.
import requests  # Use the HTTP exceptions that the street validator handles.

import MistHelper  # Use the public parser and registered menu handler.
from src.foundation.support.utils.address_utils import NominatimValidator  # Replace only the HTTP transport.
from src.mist.resources.site.address_audit import audit_engine, ui_geocoder  # Isolate the Mist and browser calls.
from src.mist.resources.site.address_audit.models import ResolverResult  # Return a real browser result.


@pytest.fixture
def street_request(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Keep real street validation and response parsing without making a network request."""
    response = MagicMock(status_code=200, url="https://example.invalid/search")  # Simulate a successful transport.
    response.json.return_value = []  # No matching street unless the test supplies another body.
    request = MagicMock(return_value=response)  # Count attempts across both address queries.
    monkeypatch.setattr(requests, "get", request)  # Keep the retry loop but prevent network traffic.
    monkeypatch.setattr(NominatimValidator, "RATE_LIMIT_DELAY", 0)  # Simulated responses need no delay.
    monkeypatch.setattr(NominatimValidator, "RETRY_DELAY", 0)  # Run retry exhaustion without real delays.
    return request  # Let each case control the transport outcome.


@pytest.fixture
def browser_factory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, street_request: MagicMock) -> MagicMock:
    """Provide one assigned device without a suite so the resolver needs browser evidence when permitted."""
    monkeypatch.chdir(tmp_path)  # Never read the operator cache or CSV files.
    data = tmp_path / "data"  # Exercise the normal single-file selection.
    data.mkdir()  # Prepare an isolated destination for the cache.
    row = "123\tSSR130\t100 Main St\tTown\tFL\t33000\n"  # Omit the suite to request external evidence.
    (data / "sample.tsv").write_text(row, encoding="utf-8")  # Exercise the production TSV parser.
    monkeypatch.delenv("ADDRESS_AUDIT_GEOCODE", raising=False)  # Test the unconfigured policy first.
    monkeypatch.setenv("BUSINESS_NAME", "Example")  # Avoid a prompt unrelated to the browser policy.
    monkeypatch.setattr(MistHelper.ConfigUtils, "get_cached_or_prompted_org_id", lambda: "org")  # No live account.
    monkeypatch.setattr(audit_engine.InputUtils, "safe_input", MagicMock(return_value="q"))  # Skip files and writes.
    site = {"id": "site", "name": "Store", "address": "100 Main St", "city": "Town", "state": "FL"}
    inventory = {"123": {"site_id": "site"}}  # Match by serial even without the optional fuzzy library.
    records = MagicMock(return_value=(inventory, {"site": site}, [site]))  # Replace both inventory reads.
    monkeypatch.setattr(audit_engine.AddressAuditEngine, "_load_mist_data", records)  # Keep the real matcher.
    monkeypatch.setattr(audit_engine.AddressAuditEngine, "_site_settings", MagicMock(return_value={}))  # No SNMP hint.
    gateway = MagicMock()  # Substitute a browser without a logged-in session.
    gateway.geocode_via_ui.return_value = ResolverResult(query="sample", canonical_address="100 Main St Suite 1")
    factory = MagicMock(return_value=gateway)  # Detect browser startup as well as address lookups.
    monkeypatch.setattr(ui_geocoder, "MistUIGeocoder", factory)  # Keep real startup decisions without a browser.
    return factory  # Let each case inspect the two separate boundaries.


def dispatch(*options: str) -> None:
    """Run the parser and dispatcher rather than passing a test-only argument to the engine."""
    args = MistHelper.build_argument_parser().parse_args(["--menu", "195", *options])  # Parse the operator command.
    with pytest.raises(SystemExit) as stopped:  # The CLI exits after a single menu action.
        MistHelper._dispatch_cli_menu_action(args, None, None)  # Pass only the registered keywords.
    assert stopped.value.code == 0  # Parser errors must not count as successful dispatch.


@pytest.mark.parametrize("mode", ["off", "0", "no", "false", "none", " Disabled "])
def test_configured_prohibition_overrides_flag(
    browser_factory: MagicMock, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """Never open a browser when an operator explicitly disables the service."""
    monkeypatch.setenv("ADDRESS_AUDIT_GEOCODE", mode)  # Include every supported disable value.
    dispatch("--ui-geocode")  # Try to enable the browser for this run only.
    browser_factory.assert_not_called()  # Even a connection attempt violates the prohibition.


@pytest.mark.parametrize("mode", ["auto", "attach", "launch"])
def test_configured_mode_needs_no_flag(browser_factory: MagicMock, monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    """Preserve the operator's explicit connection mode on the direct CLI."""
    monkeypatch.setenv("ADDRESS_AUDIT_GEOCODE", mode)  # Use the same setting as an installed deployment.
    dispatch()  # Do not require the optional flag for configured runs.
    browser_factory.return_value.geocode_via_ui.assert_called_once()  # Check the real resolver decision.
    assert audit_engine.AddressAuditEngine._ui_config().connect_mode == mode  # Never replace an explicit mode.


def test_browser_opt_in_is_per_run(browser_factory: MagicMock) -> None:
    """A cached miss without a browser must not prevent a later lookup with explicit permission."""
    dispatch()  # An unconfigured CLI must not launch a browser.
    browser_factory.assert_not_called()  # Check before any explicit request.
    dispatch("--ui-geocode")  # The same row must now reach the browser.
    browser_factory.return_value.geocode_via_ui.assert_called_once()  # Check candidate permission, not just startup.
    dispatch()  # A prior flag must not affect later CLI calls.
    browser_factory.assert_called_once()  # No second browser connection.
    MistHelper.menu_actions["195"].handler()  # Keep automatic interactive selection.
    assert browser_factory.call_count == 2  # Only the opted-in and interactive runs connect.
    browser_factory.return_value.geocode_via_ui.assert_called_once()  # Reuse the browser-specific cache.


def test_unavailable_browser_does_not_poison_next_lookup(browser_factory: MagicMock) -> None:
    """When the browser returns, a previous base-only result must not hide its evidence."""
    gateway = browser_factory.return_value  # Keep a handle to the working browser.
    gateway.connect.side_effect = [False, True]  # Simulate a failed connection on the first run.
    dispatch("--ui-geocode")  # Finish the audit without a browser.
    gateway.geocode_via_ui.assert_not_called()  # A disconnected session cannot receive a query.
    dispatch("--ui-geocode")  # Retry with a connected browser and the same cache.
    gateway.geocode_via_ui.assert_called_once()  # The prior miss cannot block the user request.
    assert gateway.close.call_count == 2  # Release both the partial driver and the connected browser.


def test_unavailable_search_field_does_not_cache_browser_evidence(browser_factory: MagicMock) -> None:
    """Retry the same street after the operator opens the correct page."""
    gateway = browser_factory.return_value  # Keep the same synthetic address across both runs.
    gateway.ensure_location_field_ready.side_effect = [False, True]  # Only the second run can use the field.
    dispatch("--ui-geocode")  # A connection alone cannot provide evidence.
    gateway.geocode_via_ui.assert_not_called()  # No search field is available.
    gateway.close.assert_called_once()  # The browser still needs cleanup.
    dispatch("--ui-geocode")  # The successful session must not reuse the base-only miss.
    gateway.geocode_via_ui.assert_called_once()  # A ready browser can search again.
    assert gateway.close.call_count == 2  # Release each session at the end of its audit.


def test_classification_failure_closes_browser(browser_factory: MagicMock, monkeypatch: pytest.MonkeyPatch) -> None:
    """Release the connected browser even if the audit cannot finish its report."""
    failure = MagicMock(side_effect=RuntimeError("classification stopped"))  # Fail after browser startup.
    monkeypatch.setattr(audit_engine.AddressAuditEngine, "_resolve_and_classify", failure)  # Keep real ownership.
    with pytest.raises(RuntimeError, match="classification stopped"):  # Cleanup must preserve the original error.
        dispatch("--ui-geocode")  # Open a browser before the failure.
    browser_factory.return_value.close.assert_called_once()  # The next audit must not inherit the session.


def test_empty_body_cannot_enable_browser(street_request: MagicMock, browser_factory: MagicMock) -> None:
    """An empty HTTP body must not grant browser permission or prevent a later opt-in."""
    street_response = street_request.return_value  # Return identical bodies for the two street queries.
    street_response.json.side_effect = lambda: json.loads(b"")  # Decode a zero-byte HTTP response.
    dispatch()  # Unconfigured runs cannot use the dashboard to compensate for an empty response.
    assert street_response.json.call_count == 2  # The validator checks the Mist street and the CSV street.
    browser_factory.assert_not_called()  # Refuse the browser without explicit permission.
    dispatch("--ui-geocode")  # A later request must not reuse the base miss.
    browser_factory.return_value.geocode_via_ui.assert_called_once()  # Continue after the empty response.


def test_malformed_json_preserves_browser_result(street_request: MagicMock, browser_factory: MagicMock) -> None:
    """A malformed street response must not discard or falsely validate a browser result."""
    street_response = street_request.return_value  # Simulate successful HTTP transport with invalid data.
    street_response.json.side_effect = json.JSONDecodeError("Missing value", '{"lat":', 7)  # Truncated object.
    dispatch("--ui-geocode")  # Continue with the independently authorized lookup.
    assert street_response.json.call_count == 2  # Both malformed responses must reach the parser.
    lookup = browser_factory.return_value.geocode_via_ui  # Inspect the result that the resolver combines.
    lookup.assert_called_once()  # Browser evidence remains available.
    assert lookup.return_value.street_validated is False  # Invalid JSON cannot validate a street.


@pytest.mark.parametrize("status_code", [403, 503])
def test_http_refusal_skips_body(street_request: MagicMock, browser_factory: MagicMock, status_code: int) -> None:
    """A refused lookup cannot contribute address evidence or trigger a browser."""
    street_request.return_value.status_code = status_code  # Reject both street queries.
    dispatch()  # Exercise the default direct CLI policy.
    assert street_request.call_count == 2  # Neither response needs a transport retry.
    street_request.return_value.json.assert_not_called()  # Do not use an error body as evidence.
    browser_factory.assert_not_called()  # Refusal does not grant browser permission.


@pytest.mark.parametrize("error", [requests.Timeout(), requests.ConnectionError()])
def test_transport_failure_keeps_opt_in(
    street_request: MagicMock, browser_factory: MagicMock, error: requests.RequestException
) -> None:
    """Exhaust the bounded attempts without losing the independent browser lookup."""
    street_request.side_effect = error  # Fail each request before a response exists.
    dispatch("--ui-geocode")  # Proceed with the explicitly authorized browser.
    assert street_request.call_count == 2 * (1 + NominatimValidator.MAX_RETRIES)  # Both streets exhaust retries.
    browser_factory.return_value.geocode_via_ui.assert_called_once()  # Do not retry the browser with HTTP.


def test_other_menu_receives_no_geocoding_option() -> None:
    """A browser request for an unrelated menu must not enter the dispatch keyword selection."""
    args = MistHelper.build_argument_parser().parse_args(["--menu", "1", "--ui-geocode"])  # Use an unrelated export.
    keywords = MistHelper._build_cli_func_kwargs(args, None, None)  # The dispatcher removes None values.
    assert keywords.get("ui_geocode") is None  # Do not pass any browser permission.
