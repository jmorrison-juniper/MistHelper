"""Verify the cache-only WAN dashboard in a real browser."""

from __future__ import annotations

import csv
import json  # Build fixed local API responses for the browser.
import logging  # Record the local test server lifecycle.
import socket  # Select an unused local port.
import threading  # Serve Flask while Playwright loads the page.
from collections.abc import Iterator  # Type the server fixture lifetime.
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any  # Type the shared Flask and browser fixtures.
from unittest.mock import MagicMock
from urllib.parse import urlsplit  # Compare route paths without host details.

import pytest  # Provide fixtures and the optional browser dependency.

pytest.importorskip("playwright", reason="playwright is absent, so no browser test can run")  # Require browser support.
from playwright.sync_api import expect  # Wait for browser-rendered state.

logger = logging.getLogger(__name__)  # Keep browser evidence under this test module.
OVERVIEW_RESPONSE = json.dumps(  # Keep browser data fictional and complete.
    {
        "status": "stale",
        "data": [
            {
                "device_id": "gw-a",
                "site_id": "site-a",
                "site_name": "Test Site",
                "name": "Gateway A",
                "model": "Synthetic Model",
                "status": "connected",
                "wan_port_count": 1,
            }
        ],
        "notice": "Showing cached gateway data.",
    }
)
CURRENT_OVERVIEW_RESPONSE = json.dumps(  # Keep current live rows fictional and local.
    {
        "status": "ok",  # Identify a current complete snapshot.
        "data_source": "live",  # Distinguish SDK data from the static example.
        "data": [
            {
                "device_id": "gw-a",  # Use a fictional gateway identifier.
                "site_id": "site-a",  # Use a fictional site identifier.
                "site_name": "Test Site",  # Keep the site name fictional.
                "name": "Gateway A",  # Keep the gateway name fictional.
                "model": "Synthetic Model",  # Use no production model.
                "status": "connected",  # Keep the row valid for the live table.
                "wan_port_count": 1,  # Keep the row valid for the live table.
            }
        ],
        "notice": None,  # Keep the current state free of stale notices.
    }
)
DETAIL_RESPONSE = json.dumps(  # Keep missing detail explicit and safe.
    {"status": "unavailable", "data": [], "notice": "Gateway details are unavailable."}
)
REFRESH_STATUS_RESPONSE = json.dumps(  # Keep browser refresh progress fictional and bounded.
    {
        "status": "disabled",
        "current_phase": None,
        "completed_pages": {},
        "last_complete_at": None,
        "safe_error": None,
        "queued_follow_up": False,
    }
)
REFRESH_ERROR_RESPONSE = json.dumps(  # Keep the refresh error safe and independent from Mist.
    {
        "status": "failed",  # Identify a completed failed refresh.
        "current_phase": "complete",  # Show that no page remains active.
        "completed_pages": {"sites": 1},  # Use a bounded fictional page count.
        "last_complete_at": "2026-10-20T12:00:00+00:00",  # Keep a fixed UTC test time.
        "safe_error": "rate_limited",  # Show a safe failure code instead of response data.
        "queued_follow_up": False,  # Keep follow-up state explicit.
    }
)
SYNTHETIC_OVERVIEW_RESPONSE = json.dumps(  # Keep the rejected live-route response fictional and offline.
    {
        "status": "ok",
        "data_source": "synthetic",  # Identify the rejected fixture as synthetic.
        "data": [
            {
                "device_id": "example-gateway",  # Use fictional identifiers only.
                "site_id": "example-site",  # Keep the fixture independent from any real site.
                "site_name": "Example Site",  # Label the fictional site in browser assertions.
                "name": "Example Gateway",  # Label the fictional gateway in browser assertions.
                "model": "Fictional Model",  # Use no real device model.
                "status": "connected",  # Keep the invalid live response structurally valid.
                "wan_port_count": 1,  # Keep the invalid live response structurally valid.
            }
        ],
    }
)
UNAVAILABLE_OVERVIEW_RESPONSE = json.dumps(  # Keep the failed live-route response fictional and offline.
    {"status": "unavailable", "data": [], "notice": "No complete cached snapshot is available."}
)


@pytest.fixture(scope="module")
def dashboard_url(flask_app: Any) -> Iterator[str]:
    """Serve the existing portal for one browser test module."""
    from werkzeug.serving import make_server  # Reuse the Flask test app without a new service.

    with socket.socket() as probe:  # Ask the operating system for an unused port.
        probe.bind(("127.0.0.1", 0))  # Keep the test server on the local host.
        port = int(probe.getsockname()[1])  # Read the assigned port before closing the probe.
    server = make_server("127.0.0.1", port, flask_app, threaded=True)  # Serve only this test's portal.
    thread = threading.Thread(target=server.serve_forever, daemon=True)  # Keep browser requests responsive.
    logger.info("WAN dashboard browser server starting on port %d", port)  # Record the local server action.
    thread.start()  # Start the portal before the browser navigates.
    logger.debug("WAN dashboard browser server started on port %d", port)  # Record the ready state.
    try:
        yield f"http://127.0.0.1:{port}"  # Give the browser the local portal address.
    finally:
        logger.info("WAN dashboard browser server stopping on port %d", port)  # Record the shutdown action.
        server.shutdown()  # Stop the local server after the browser test.
        thread.join(timeout=10)  # Wait for the serving thread to exit.
        logger.debug("WAN dashboard browser server stopped on port %d", port)  # Record the shutdown result.


def test_cached_dashboard_disables_refresh_and_reports_missing_details(
    page: Any, dashboard_url: str, flask_app: Any
) -> None:
    """Show a stale cached overview and unavailable detail without a Mist request."""
    flask_app.extensions.pop("wan_dashboard_worker", None)  # Keep the worker disabled for this page.
    observed_paths: list[str] = []  # Keep only dashboard API paths from browser traffic.
    page.on(  # Observe each request made by the shipped dashboard script.
        "request",
        lambda browser_request: (
            observed_paths.append(urlsplit(browser_request.url).path)
            if "/wan-dashboard/api/" in browser_request.url
            else None
        ),
    )
    page.route(  # Supply one fictional cached overview without contacting Mist.
        "**/wan-dashboard/api/overview",
        lambda route: route.fulfill(status=200, content_type="application/json", body=OVERVIEW_RESPONSE),
    )
    page.route(  # Supply an explicit disabled state without a Mist request.
        "**/wan-dashboard/api/refresh-status",
        lambda route: route.fulfill(status=200, content_type="application/json", body=REFRESH_STATUS_RESPONSE),
    )
    page.route(  # Supply an explicit unavailable detail response.
        "**/wan-dashboard/api/gateways/gw-a/ports",
        lambda route: route.fulfill(status=503, content_type="application/json", body=DETAIL_RESPONSE),
    )
    page.goto(f"{dashboard_url}/wan-dashboard", wait_until="networkidle", timeout=15000)  # Load the portal page.
    expect(page.locator("#wan-refresh")).to_be_disabled()  # Prevent an unsupported refresh request.
    expect(page.locator("#wan-status")).to_have_text("Showing cached gateway data.")  # Label stale data.
    expect(page.get_by_test_id("wan-gateway-row")).to_contain_text("Gateway A")  # Render the fictional gateway.
    page.get_by_role("button", name="Show details for Gateway A").click()  # Request its cached detail.
    expect(page.get_by_test_id("wan-port-details-row")).to_contain_text(
        "Gateway details are unavailable."
    )  # Show the safe unavailable state.
    assert observed_paths == [  # Prove the browser used only cache-backed dashboard routes.
        "/wan-dashboard/api/overview",
        "/wan-dashboard/api/refresh-status",
        "/wan-dashboard/api/gateways/gw-a/ports",
    ]


def test_stale_gateway_export_downloads_selected_cache_rows(
    page: Any, dashboard_url: str, flask_app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Download a labeled stale CSV through the real cache-only dashboard routes."""
    from src.interfaces.portals.wan_dashboard.services import WanDashboardService

    collected_at = datetime.now(UTC).replace(microsecond=0)
    snapshot = {
        "schema_version": 1,
        "org_id": "org-local",
        "data_source": "live",
        "collected_at": collected_at.isoformat(),
        "data": [
            {"device_id": "gw-a", "site_id": "site-a", "site_name": "North", "name": "=Gateway A", "status": "up"},
            {"device_id": "gw-b", "site_id": "site-b", "site_name": "South", "name": "Gateway B", "status": "up"},
        ],
    }
    service = WanDashboardService(None, "org-local", cache=SimpleNamespace(get=lambda _key: snapshot))
    collector = MagicMock(side_effect=AssertionError("A browser request must not collect Mist data."))
    monkeypatch.setattr(service, "_read_all", collector)
    monkeypatch.setitem(flask_app.config, "WAN_DASHBOARD_SERVICE", service)
    monkeypatch.delitem(flask_app.extensions, "wan_dashboard_worker", raising=False)

    page.goto(f"{dashboard_url}/wan-dashboard", wait_until="networkidle", timeout=15000)
    expect(page.get_by_test_id("wan-gateway-row")).to_have_count(2)
    page.get_by_test_id("wan-gateway-search").fill("North")
    expect(page.get_by_test_id("wan-gateway-row")).to_have_count(1)
    with page.expect_download() as download_event:
        page.get_by_test_id("wan-gateway-export").click()
    download = download_event.value
    download_path = download.path()

    assert download.suggested_filename == f"wan_gateways_stale_snapshot_{collected_at:%Y%m%dT%H%M%SZ}.csv"
    rows = list(csv.reader(Path(download_path).read_text(encoding="utf-8").splitlines()))
    assert rows == [
        ["gateway", "site", "model", "status", "wan_ports"],
        ["'=Gateway A", "North", "", "up", ""],
    ]
    collector.assert_not_called()


def test_refresh_button_queues_work_with_csrf_header(page: Any, dashboard_url: str, flask_app: Any) -> None:
    """An enabled Refresh control posts one queue request with its CSRF token."""
    flask_app.extensions["wan_dashboard_worker"] = object()  # Enable only the page control in this test.
    queued_requests: list[dict[str, str]] = []  # Keep request evidence local to the browser.
    page.route(  # Serve the fictional overview without a Mist request.
        "**/wan-dashboard/api/overview",
        lambda route: route.fulfill(status=200, content_type="application/json", body=OVERVIEW_RESPONSE),
    )
    page.route(  # Keep status reads fictional and bounded.
        "**/wan-dashboard/api/refresh-status",
        lambda route: route.fulfill(status=200, content_type="application/json", body=REFRESH_STATUS_RESPONSE),
    )

    def queue_request(route: Any) -> None:
        """Record the HTTP method and CSRF header before returning a local result."""
        queued_requests.append(
            {
                "method": route.request.method,
                "csrf": route.request.headers.get("x-csrftoken", ""),
            }
        )
        route.fulfill(status=202, content_type="application/json", body='{"status":"coalesced"}')

    page.route("**/wan-dashboard/api/refresh", queue_request)  # Prevent network access beyond the test browser.
    page.goto(f"{dashboard_url}/wan-dashboard", wait_until="networkidle", timeout=15000)  # Load the local portal.
    csrf_token = page.locator('meta[name="csrf-token"]').get_attribute("content") or ""
    expect(page.get_by_test_id("wan-refresh")).to_be_enabled()  # Show Refresh only for the registered worker.
    page.get_by_test_id("wan-refresh").click()  # Ask the worker queue to refresh the cache.

    expect(page.get_by_test_id("wan-refresh")).to_be_enabled()  # Re-enable the control after the queue reply.
    assert queued_requests == [{"method": "POST", "csrf": csrf_token}]  # Send one CSRF-protected request.


def test_missing_snapshot_shows_no_preview_or_metrics(page: Any, dashboard_url: str, flask_app: Any) -> None:
    """Show only the unavailable state when the cache has no complete snapshot."""
    flask_app.extensions.pop("wan_dashboard_worker", None)  # Keep refresh disabled and offline.
    observed_paths: list[str] = []  # Record only browser requests to dashboard routes.
    page.on(
        "request",
        lambda browser_request: (
            observed_paths.append(urlsplit(browser_request.url).path)
            if "/wan-dashboard/api/" in browser_request.url
            else None
        ),
    )
    page.route(
        "**/wan-dashboard/api/overview",
        lambda route: route.fulfill(
            status=503,
            content_type="application/json",
            body=UNAVAILABLE_OVERVIEW_RESPONSE,
        ),
    )  # Model an unavailable live cache without contacting Mist.
    page.route(
        "**/wan-dashboard/api/refresh-status",
        lambda route: route.fulfill(status=200, content_type="application/json", body=REFRESH_STATUS_RESPONSE),
    )  # Keep the worker status local and disabled.

    page.goto(f"{dashboard_url}/wan-dashboard", wait_until="networkidle", timeout=15000)  # Open the offline page.

    expect(page.get_by_test_id("wan-synthetic-example")).to_have_count(0)  # Do not ship a hidden preview.
    expect(page.get_by_test_id("wan-gateway-row")).to_have_count(0)  # Do not substitute example rows.
    expect(page.locator(".wan-summary-card strong")).to_have_text(["--"] * 4)  # Missing counts are not zero.
    expect(page.get_by_test_id("wan-status")).to_have_text(
        "No complete cached snapshot is available."
    )  # Show unavailable.
    expect(page.locator("#wan-gateway-rows")).to_have_text(
        "Gateway data is unavailable."
    )  # Replace the loading placeholder with the failure state.
    expect(page.get_by_test_id("wan-dashboard")).not_to_contain_text("Example Gateway")  # Check the whole page.
    assert observed_paths == [
        "/wan-dashboard/api/overview",
        "/wan-dashboard/api/refresh-status",
    ]  # Missing data must not trigger a detail or refresh request.


def test_disabled_collector_explains_reload_without_a_snapshot(
    page: Any, dashboard_url: str, flask_app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that a browser reload repeats the cache read without starting collection."""
    from src.interfaces.portals.wan_dashboard.services import WanDashboardService  # Use the real cache read path.

    cache = SimpleNamespace(get=MagicMock(return_value=None))  # Model an empty cache without Redis.
    service = WanDashboardService(None, "org-local", cache=cache)  # Keep Mist credentials out of the test.
    collector = MagicMock(side_effect=AssertionError("A reload must not collect Mist data."))  # Reject bulk reads.
    monkeypatch.setattr(service, "_read_all", collector)  # Guard both page loads against collection.
    monkeypatch.setitem(flask_app.config, "WAN_DASHBOARD_SERVICE", service)  # Use the real overview route.
    monkeypatch.delitem(flask_app.extensions, "wan_dashboard_worker", raising=False)  # Use the disabled status.

    page.goto(f"{dashboard_url}/wan-dashboard", wait_until="networkidle", timeout=15000)  # Read the empty cache.
    expect(page.get_by_test_id("wan-refresh")).to_be_disabled()  # Keep the queue control unavailable.
    expect(page.get_by_test_id("wan-status")).to_have_text("No complete cached snapshot is available.")
    page.reload(wait_until="networkidle", timeout=15000)  # Repeat the operator action.
    notice = page.get_by_test_id("wan-refresh-error")  # Check the visible explanation, not a button tooltip.
    expect(notice).to_be_visible()  # A disabled button cannot receive keyboard focus.
    expect(notice).to_have_text(
        "The WAN collector is disabled. A browser reload does not collect data from Mist. "
        "The dashboard requires a complete cached snapshot."
    )
    assert cache.get.call_count == 2  # Each page load reads the cache once.
    collector.assert_not_called()  # Neither page load may start a collection.


def test_unavailable_overview_keeps_table_state_after_filter_change(
    page: Any, dashboard_url: str, flask_app: Any
) -> None:
    """Keep the unavailable table state when an operator filters after a failed overview read."""
    flask_app.extensions.pop("wan_dashboard_worker", None)  # Keep the browser journey offline.
    page.route(
        "**/wan-dashboard/api/overview",
        lambda route: route.fulfill(status=503, content_type="application/json", body=UNAVAILABLE_OVERVIEW_RESPONSE),
    )  # Model an unavailable live cache without contacting Mist.
    page.route(
        "**/wan-dashboard/api/refresh-status",
        lambda route: route.fulfill(status=200, content_type="application/json", body=REFRESH_STATUS_RESPONSE),
    )  # Keep the worker status local and disabled.

    page.goto(f"{dashboard_url}/wan-dashboard", wait_until="networkidle", timeout=15000)  # Open the local page.
    page.get_by_test_id("wan-gateway-search").fill("Gateway")  # Apply a filter after the failed read.
    assert page.get_by_test_id("wan-gateway-search").input_value() == "Gateway"  # Prove the filter reached the page.

    expect(page.locator("#wan-gateway-rows")).to_have_text("Gateway data is unavailable.")  # Keep the failure state.
    expect(page.locator("#wan-empty-state")).to_be_hidden()  # Do not present a failed read as an empty filter result.


def wait_for_held_route(page: Any, held_routes: list[Any]) -> Any:
    """Return the first held overview route after the browser sends its request."""
    for _ in range(100):  # Poll for up to five seconds in 50 millisecond steps.
        if held_routes:  # Stop once the test router has captured the request.
            return held_routes[0]  # Return the route for a later response.
        page.wait_for_timeout(50)  # Let Playwright process pending browser events.
    raise AssertionError("The overview request did not reach the test router.")  # Name the missing request.


def test_filter_before_failed_overview_keeps_metrics_unavailable(page: Any, dashboard_url: str, flask_app: Any) -> None:
    """Do not calculate gateway counts before the dashboard receives a complete snapshot."""
    flask_app.extensions.pop("wan_dashboard_worker", None)  # Keep the browser journey offline.
    held_overview_routes: list[Any] = []  # Keep the overview request open until the test responds.
    page.route(
        "**/wan-dashboard/api/overview",
        lambda route: held_overview_routes.append(route),
    )  # Hold the overview response so the filter runs before the failure.
    page.route(
        "**/wan-dashboard/api/refresh-status",
        lambda route: route.fulfill(status=200, content_type="application/json", body=REFRESH_STATUS_RESPONSE),
    )  # Keep the worker status local and disabled.

    page.goto(f"{dashboard_url}/wan-dashboard", wait_until="load", timeout=15000)  # Do not wait for the held request.
    overview_route = wait_for_held_route(page, held_overview_routes)  # Wait until the overview request is pending.
    page.get_by_test_id("wan-gateway-search").fill("Gateway")  # Filter the empty table before the response fails.
    expect(page.locator("#wan-gateway-rows")).to_have_text("Loading gateways.")  # Keep the pending state.
    assert page.locator(".wan-summary-card strong").all_text_contents() == ["--"] * 4  # No counts while pending.

    overview_route.fulfill(
        status=503, content_type="application/json", body=UNAVAILABLE_OVERVIEW_RESPONSE
    )  # Fail the held overview request.
    expect(page.locator("#wan-gateway-rows")).to_have_text("Gateway data is unavailable.")  # Show the failure state.
    expect(page.locator("#wan-empty-state")).to_be_hidden()  # A failed read is not an empty filter result.
    expect(page.locator(".wan-summary-card strong")).to_have_text(["--"] * 4)  # A failed read has no counts.


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (SYNTHETIC_OVERVIEW_RESPONSE, "Synthetic data cannot appear as live dashboard data."),
        (json.dumps({"status": "partial", "data": [{"name": "Example Gateway"}]}), "Gateway data is unavailable."),
        (json.dumps({"status": "ok", "data": None}), "Gateway data is unavailable."),
    ],
    ids=["synthetic", "partial", "missing-rows"],
)
def test_invalid_overview_shows_no_rows_or_metrics(
    page: Any, dashboard_url: str, flask_app: Any, response: str, message: str
) -> None:
    """Reject non-live and incomplete responses before the dashboard calculates counts."""
    flask_app.extensions.pop("wan_dashboard_worker", None)  # Keep the browser flow offline.
    page.route(
        "**/wan-dashboard/api/overview",
        lambda route: route.fulfill(status=200, content_type="application/json", body=response),
    )  # A successful HTTP response does not prove that the snapshot is complete.
    page.route(
        "**/wan-dashboard/api/refresh-status",
        lambda route: route.fulfill(status=200, content_type="application/json", body=REFRESH_STATUS_RESPONSE),
    )  # Keep the worker status local and disabled.

    page.goto(f"{dashboard_url}/wan-dashboard", wait_until="networkidle", timeout=15000)  # Open the local page.

    expect(page.get_by_test_id("wan-status")).to_have_text(message)  # Report the reason for rejection.
    expect(page.get_by_test_id("wan-dashboard")).not_to_contain_text("Example Gateway")  # Exclude the rejected row.
    expect(page.locator("#wan-gateway-rows")).to_have_text(
        "Gateway data is unavailable."
    )  # Replace the loading placeholder when live data is rejected.
    assert page.locator(".wan-summary-card strong").all_text_contents() == ["--"] * 4  # Never count rejected rows.


def test_refresh_error_keeps_only_stale_live_rows(page: Any, dashboard_url: str, flask_app: Any) -> None:
    """Show a safe refresh error and only the last complete snapshot."""
    flask_app.extensions.pop("wan_dashboard_worker", None)  # Keep the test independent from a live worker.
    page.route(
        "**/wan-dashboard/api/overview",
        lambda route: route.fulfill(status=200, content_type="application/json", body=OVERVIEW_RESPONSE),
    )  # Supply one complete stale snapshot.
    page.route(
        "**/wan-dashboard/api/refresh-status",
        lambda route: route.fulfill(status=200, content_type="application/json", body=REFRESH_ERROR_RESPONSE),
    )  # Supply a safe failure without contacting Mist.

    page.goto(f"{dashboard_url}/wan-dashboard", wait_until="networkidle", timeout=15000)  # Load the local portal.

    assert "rate_limited" in page.get_by_test_id("wan-refresh-error").inner_text()  # Require the safe failure code.
    expect(page.get_by_test_id("wan-status")).to_have_text("Showing cached gateway data.")  # Keep the snapshot stale.
    expect(page.get_by_test_id("wan-refresh-error")).to_have_text(
        "Refresh failed (rate_limited). The last complete snapshot remains stale."
    )  # Show the safe refresh failure.
    expect(page.get_by_test_id("wan-gateway-row")).to_contain_text("Gateway A")  # Preserve the complete snapshot.
    expect(page.get_by_test_id("wan-dashboard")).not_to_contain_text("Example Gateway")  # Exclude sample data.


def test_current_snapshot_shows_only_cached_rows(page: Any, dashboard_url: str, flask_app: Any) -> None:
    """Display the current snapshot without a sample panel."""
    flask_app.extensions.pop("wan_dashboard_worker", None)  # Keep the browser journey offline.
    page.route(
        "**/wan-dashboard/api/overview",
        lambda route: route.fulfill(status=200, content_type="application/json", body=CURRENT_OVERVIEW_RESPONSE),
    )  # Supply a fictional current snapshot.
    page.route(
        "**/wan-dashboard/api/refresh-status",
        lambda route: route.fulfill(status=200, content_type="application/json", body=REFRESH_STATUS_RESPONSE),
    )  # Keep refresh state local and disabled.

    page.goto(f"{dashboard_url}/wan-dashboard", wait_until="networkidle", timeout=15000)  # Load the local portal.

    assert page.get_by_test_id("wan-synthetic-example").count() == 0  # No preview with current data.
    expect(page.get_by_test_id("wan-gateway-row")).to_contain_text("Gateway A")  # Show current live data.
    expect(page.get_by_test_id("wan-dashboard")).not_to_contain_text("Example Gateway")  # Exclude sample data.


def test_live_page_never_shows_offline_synthetic_card(page: Any, dashboard_url: str, flask_app: Any) -> None:
    """Keep the offline synthetic example card off a live page that renders real gateway rows."""
    flask_app.extensions.pop("wan_dashboard_worker", None)  # Keep the browser journey offline.
    page.route(
        "**/wan-dashboard/api/overview",
        lambda route: route.fulfill(status=200, content_type="application/json", body=CURRENT_OVERVIEW_RESPONSE),
    )  # Supply one current live gateway row without contacting Mist.
    page.route(
        "**/wan-dashboard/api/refresh-status",
        lambda route: route.fulfill(status=200, content_type="application/json", body=REFRESH_STATUS_RESPONSE),
    )  # Keep refresh state local and disabled.

    page.goto(f"{dashboard_url}/wan-dashboard", wait_until="networkidle", timeout=15000)  # Load the live page.

    expect(page.get_by_test_id("wan-gateway-row")).to_contain_text("Gateway A")  # Wait until real rows render.
    assert page.get_by_test_id("wan-synthetic-example").count() == 0  # Reject the offline example panel.
    assert page.locator('[data-source="synthetic"]').count() == 0  # Reject the fictional example row.
    page_text = page.locator("body").text_content() or ""  # Read hidden and visible page text.
    assert "Offline example" not in page_text  # Reject the card title anywhere on the page.
