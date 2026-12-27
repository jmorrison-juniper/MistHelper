"""Check the menu 195 browser policy with real dispatch, row resolution, and a private SQLite cache."""

import csv  # Check the operator report independently of the renderer.
import json  # Decode synthetic response bodies through the normal JSON error path.
import sys  # Model a private terminal for the interactive walkthrough.
from collections.abc import Callable  # Describe the per-run file and menu driver.
from pathlib import Path  # Keep all audit input and output in the temporary directory.
from time import perf_counter  # Measure the complete warm audit and report save.
from unittest.mock import MagicMock  # Replace only external services and operator answers.

import pytest  # Exercise each supported invocation with isolated settings.
import requests  # Use the HTTP exceptions that the street validator handles.

import MistHelper  # Use the public parser and registered menu handler.
from src.foundation.support.utils.address_utils import NominatimValidator  # Replace only the HTTP transport.
from src.mist.resources.site.address_audit import (  # Keep the real pipeline between the external services.
    address_corrector,
    address_resolver,
    audit_engine,
    site_matcher,
    ui_geocoder,
)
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


def test_lookup_counts_are_per_audit(
    browser_factory: MagicMock, street_request: MagicMock, capsys: pytest.CaptureFixture[str]
) -> None:
    """One validation can use two HTTP requests. Count the browser separately and reset on a cache hit."""
    dispatch("--ui-geocode")  # Populate a real cache from both resolution services.
    first = capsys.readouterr().out  # Keep the first summary separate from the second.
    assert street_request.call_count == 2  # The validator checks two addresses.
    browser_factory.return_value.geocode_via_ui.assert_called_once()  # One additional service invocation.
    assert "Rows: 1, skipped: 0" in first  # Count parsed input rather than sites.
    assert "cache hits: 0, external lookups: 2" in first  # Do not count the HTTP attempts separately.
    dispatch("--ui-geocode")  # The stored result should require neither service.
    assert "cache hits: 1, external lookups: 0" in capsys.readouterr().out  # No totals from the previous audit.
    assert street_request.call_count == 2  # Verify the actual transport, not only the summary.
    browser_factory.return_value.geocode_via_ui.assert_called_once()  # Browser lookups also remain unchanged.


@pytest.fixture
def audit_sdk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, street_request: MagicMock) -> MagicMock:
    """Run the real audit against private files and synthetic SDK replies without a live session."""
    monkeypatch.chdir(tmp_path)  # Keep every cache entry and report outside the checkout.
    (tmp_path / "data").mkdir()  # Exercise normal file discovery.
    monkeypatch.setenv("BUSINESS_NAME", "Example")  # Keep the query prefix stable.
    monkeypatch.setenv("ADDRESS_AUDIT_GEOCODE", "off")  # Never attach a real browser.
    monkeypatch.setattr(address_resolver, "_NOMINATIM_MIN_INTERVAL", 0)  # The HTTP fixture replaces all requests.
    sdk = MagicMock()  # Test real pagination decisions, not the Mist transport.
    sdk.get_all.side_effect = lambda response, mist_session: response.data  # Preserve each synthetic page.
    monkeypatch.setattr(audit_engine, "mistapi", sdk)  # Replace the three read endpoints.
    monkeypatch.setattr(address_corrector, "mistapi", sdk)  # Detect any unapproved site call.
    return sdk  # Expose the request counts and response bodies.


def _inventory(sdk: MagicMock, streets: list[str]) -> None:
    """Use one assigned serial per site, even when two sites share a street."""
    devices = [{"serial": str(index), "site_id": str(index)} for index in range(len(streets))]
    sites = [
        {
            "id": str(index),
            "name": f"Store {index}",
            "address": street,
            "city": "Town",
            "state": "FL",
            "zipcode": "33000",
        }
        for index, street in enumerate(streets)
    ]
    api = sdk.api.v1  # Keep the inventory and site responses independent.
    api.orgs.inventory.getOrgInventory.return_value = MagicMock(status_code=200, data=devices)
    api.orgs.sites.listOrgSites.return_value = MagicMock(status_code=200, data=sites)
    api.sites.setting.getSiteSetting.side_effect = lambda session, site: MagicMock(
        status_code=200, data={"snmp_config": {"location": streets[int(site)]}}  # Exercise real enrichment.
    )


@pytest.fixture
def run_audit(
    audit_sdk: MagicMock, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Callable[[list[str]], str]:
    """Use the same engine for each audit to detect stale totals."""
    engine = audit_engine.AddressAuditEngine()  # Do not replace the parser, matcher, cache, or reporter.
    answers = MagicMock()  # Fail on unexpected questions instead of waiting for input.
    monkeypatch.setattr(audit_engine.InputUtils, "safe_input", answers)  # Supply one bounded sequence per run.

    def run(choices: list[str]) -> str:
        """Collect only the output from this invocation."""
        answers.side_effect = choices  # A missing choice raises StopIteration.
        engine.run(None, "org", ui_geocode=False)  # Exercise both approval gates without credentials.
        audit_sdk.api.v1.sites.sites.updateSiteInfo.assert_not_called()  # Never approve a correction here.
        return capsys.readouterr().out  # Separate summary text between runs.

    return run  # Test the same engine with a cold and a warm cache.


def _read_report() -> list[dict[str, str]]:
    """Require exactly one saved comparison and read the complete CSV columns."""
    (report,) = Path("data").glob("address_audit_*.csv")  # A missing or duplicate file must fail.
    with report.open(encoding="utf-8", newline="") as stream:  # Use the report as an operator would.
        return list(csv.DictReader(stream))  # Preserve the row order for comparison.


class TestAuditWalkthrough:
    """Exercise audit-only behavior, including service costs and the saved report."""

    @staticmethod
    @pytest.mark.parametrize(("size", "seconds"), [(200, 30), (500, 900)])
    def test_warm_save(
        size: int,
        seconds: int,
        audit_sdk: MagicMock,
        run_audit: Callable[[list[str]], str],
        street_request: MagicMock,
    ) -> None:
        """Time the second complete audit, including CSV output, without an external resolution call."""
        streets = [f"{1000 + index} Main St" for index in range(size)]  # Distinct queries prevent false cache hits.
        _inventory(audit_sdk, streets)  # Include all site settings in the measured audit.
        rows = [f"{index}\tSSR130\t{street}\tTown\tFL\t33000\n" for index, street in enumerate(streets)]
        Path("data", "input.tsv").write_text("".join(rows), encoding="utf-8")  # Use the normal parser.
        first = run_audit(["q", "q"])  # Populate the temporary database without creating another input candidate.
        assert f"cache hits: 0, external lookups: {size}." in first  # One validation for each new query.
        assert street_request.call_count == size * 2  # Confirm the actual number of street requests.
        street_request.reset_mock()  # Count only the second run from this point.
        start = perf_counter()  # Include discovery, resolution, comparison, prompts, and the file close.
        second = run_audit(["q", "1", "n"])  # Save without approving corrections.
        elapsed = perf_counter() - start  # Exclude only the independent report checks.
        assert elapsed < seconds, (size, elapsed)  # Enforce each acceptance limit.
        assert f"Rows: {size}, skipped: 0, cache hits: {size}, external lookups: 0." in second
        street_request.assert_not_called()  # Counters alone cannot prove the absence of calls.
        report = _read_report()  # Read every saved field.
        assert [row["Site Name"] for row in report] == [f"Store {index}" for index in range(size)]
        assert [row["SNMP Location"] for row in report] == streets  # Verify the real settings path.
        assert all(row["Issue Type"].strip() for row in report)  # Every valid row needs a classification.
        assert audit_sdk.api.v1.sites.setting.getSiteSetting.call_count == 2 * size  # Mist reads remain fresh.

    def test_final_classifications(
        self, audit_sdk: MagicMock, run_audit: Callable[[list[str]], str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Count duplicate addresses after classification and keep parse failures separate from unmatched rows."""
        _inventory(audit_sdk, ["100 Main St", "100 Main St"])  # Two sites share one final address.
        monkeypatch.setattr(site_matcher, "process", None)  # Unknown serials cannot use the optional matcher.
        rows = [f"{serial},SSR130,100 Main St,Town,FL,33000\n" for serial in ("0", "bad", "1", "900")]
        customer = Path("data", "input.csv")  # Reuse the same path to check a different batch.
        customer.write_text("".join(rows), encoding="utf-8")  # Include one invalid serial.
        summary = run_audit(["q", "q"])  # Inspect the final classification counts.
        assert "Rows: 3, skipped: 1, cache hits: 1, external lookups: 1." in summary
        assert "2 DUPLICATE_ADDRESS, 1 UNMATCHED" in summary  # Do not count a provisional classification.
        customer.write_text(rows[-1], encoding="utf-8")  # Only the unknown device remains.
        unmatched = run_audit(["q", "1"])  # An entirely unmatched batch still has a report.
        assert "Rows: 1, skipped: 0, cache hits: 0, external lookups: 0. 1 UNMATCHED" in unmatched
        assert "DUPLICATE_ADDRESS" not in unmatched  # Discard the first run's totals.
        assert [row["Issue Type"] for row in _read_report()] == ["UNMATCHED"]  # Preserve the valid row.

    def test_optional_authority_review(
        self, audit_sdk: MagicMock, run_audit: Callable[[list[str]], str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Select two input files, reject a bad choice, save the full suggestion, and decline a site change."""
        _inventory(audit_sdk, ["100 Main St"])  # Only the authority file supplies the suite.
        monkeypatch.setattr(sys.stdout, "isatty", lambda: True)  # Show the private comparison on the test terminal.
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)  # Allow the operator to refuse the visible review.
        Path("data", "customer.tsv").write_text("0\tSSR130\t100 Main St\tTown\tFL\t33000\n", encoding="utf-8")
        authority = "Name,Address,Space #,City,State,Zip\nStore 0,100 Main St,Suite 101,Town,FL,33000\n"
        Path("data", "reference.csv").write_text(authority, encoding="utf-8")  # Use the production header names.
        text = run_audit(["1", "2", "x", "1", "y", "n", "n"])  # Allow review but refuse the site change.
        assert "Invalid choice" in text and "1 MISSING_SUITE" in text  # Retry without losing the row.
        assert "BEFORE:" in text and "AFTER:" in text and "0 pushed, 1 skipped, 0 failed" in text
        (row,) = _read_report()  # Check the actual full-value export.
        assert "Suite 101" in row["Suggested Address"] and row["Issue Type"] == "MISSING_SUITE"
        audit_sdk.api.v1.sites.sites.getSiteInfo.assert_not_called()  # Refusal stops even the pre-update read.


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
