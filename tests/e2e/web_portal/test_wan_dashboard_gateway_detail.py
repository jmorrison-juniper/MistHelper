"""Verify the limited cached gateway Details view in a real browser (issue #5318)."""

from __future__ import annotations

import logging  # Record the local test server lifecycle.
import socket  # Select an unused local port.
import threading  # Serve Flask while Playwright loads the page.
from collections.abc import Iterator  # Type the server fixture lifetime.
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any  # Type the shared Flask and browser fixtures.
from unittest.mock import MagicMock
from urllib.parse import urlsplit  # Compare route paths without host details.

import pytest  # Provide fixtures and the optional browser dependency.

pytest.importorskip("playwright", reason="playwright is absent, so no browser test can run")  # Require browser support.
from playwright.sync_api import expect  # Wait for browser-rendered state.

logger = logging.getLogger(__name__)  # Keep browser evidence under this test module.
GATEWAY_MAC = "020000000001"  # Use a locally administered fictional gateway MAC.
PORT_MAC = "020000000101"  # Use a different fictional interface MAC.


@pytest.fixture(scope="module")
def dashboard_url(flask_app: Any) -> Iterator[str]:
    """Serve the existing portal for one browser test module."""
    from werkzeug.serving import make_server  # Reuse the Flask test app without a new service.

    with socket.socket() as probe:  # Ask the operating system for an unused port.
        probe.bind(("127.0.0.1", 0))  # Keep the test server on the local host.
        port = int(probe.getsockname()[1])  # Read the assigned port before closing the probe.
    server = make_server("127.0.0.1", port, flask_app, threaded=True)  # Serve only this test's portal.
    thread = threading.Thread(target=server.serve_forever, daemon=True)  # Keep browser requests responsive.
    logger.info("WAN gateway detail browser server starting on port %d", port)  # Record the local server action.
    thread.start()  # Start the portal before the browser navigates.
    logger.debug("WAN gateway detail browser server started on port %d", port)  # Record the ready state.
    try:
        yield f"http://127.0.0.1:{port}"  # Give the browser the local portal address.
    finally:
        logger.info("WAN gateway detail browser server stopping on port %d", port)  # Record the shutdown action.
        server.shutdown()  # Stop the local server after the browser test.
        thread.join(timeout=10)  # Wait for the serving thread to exit.
        logger.debug("WAN gateway detail browser server stopped on port %d", port)  # Record the shutdown result.


@pytest.fixture
def cached_snapshot() -> dict[str, Any]:
    """Return one fictional live worker snapshot with one raw bulk WAN port row."""
    return {
        "schema_version": 1,
        "org_id": "org-local",
        "data_source": "live",
        "collected_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "data": [
            {
                "device_id": "gw-a",
                "site_id": "site-a",
                "site_name": "Test Site",
                "name": "Gateway A",
                "model": "Synthetic Model",
                "status": "connected",
                "mac": GATEWAY_MAC,
                "wan_port_count": 1,
                "ports": [
                    {
                        "port_id": "ge-0/0/0",
                        "port_mac": PORT_MAC,
                        "mac": GATEWAY_MAC,
                        "port_usage": "wan",
                        "up": True,
                        "speed": 1000,
                        "rx_bytes": 2048,
                        "tx_bytes": 4096,
                    }
                ],
            }
        ],
    }  # Include raw counters so the page must not show them.


@pytest.fixture
def blocked_collector(flask_app: Any, monkeypatch: pytest.MonkeyPatch, cached_snapshot: dict[str, Any]) -> MagicMock:
    """Serve one cached gateway and reject collection during browser requests."""
    from src.interfaces.portals.wan_dashboard.services import WanDashboardService

    service = WanDashboardService(None, "org-local", cache=SimpleNamespace(get=lambda _key: cached_snapshot))
    collector = MagicMock(side_effect=AssertionError("A browser request must not collect Mist data."))
    monkeypatch.setattr(service, "_read_all", collector)  # Block paginated organization reads.
    monkeypatch.setattr(service, "_read_one", collector)  # Block per-device reads.
    monkeypatch.setitem(flask_app.config, "WAN_DASHBOARD_SERVICE", service)  # Use the real cache reader.
    monkeypatch.delitem(flask_app.extensions, "wan_dashboard_worker", raising=False)  # Keep the worker disabled.
    return collector


def test_details_show_limited_snapshot_ports(page: Any, dashboard_url: str, blocked_collector: MagicMock) -> None:
    """Details shows cached port state and labels configuration, counters, and peers as unavailable."""
    observed: list[tuple[str, str]] = []  # Keep each dashboard API method and path.
    page.on(
        "request",
        lambda browser_request: (
            observed.append((browser_request.method, urlsplit(browser_request.url).path))
            if "/wan-dashboard/api/" in browser_request.url
            else None
        ),
    )  # Observe each request made by the shipped dashboard script.

    page.goto(f"{dashboard_url}/wan-dashboard", wait_until="networkidle", timeout=15000)  # Load the portal page.
    page.get_by_role("button", name="Show details for Gateway A").click()  # Open the cached gateway detail.
    details = page.get_by_test_id("wan-port-details-row")  # Read the expanded detail row.
    cells = details.locator("tbody tr").first.locator("td")  # Read the one rendered port row.

    expect(page.get_by_test_id("wan-port-details-notice")).to_contain_text(
        "Port configuration, traffic counters, VPN peer paths, and WAN Insights are unavailable."
    )  # State the limited scope beside the table.
    expect(page.get_by_test_id("wan-port-details-collected")).to_contain_text("Snapshot collected")  # Show age.
    expect(cells.nth(0)).to_have_text("ge-0/0/0")  # Show the cached port identity.
    expect(cells.nth(3)).to_have_text("Unavailable")  # Do not derive Enabled from link status.
    expect(cells.nth(4)).to_have_text("Up")  # Show the cached link status.
    expect(cells.nth(11)).to_have_text(PORT_MAC)  # Show the interface MAC, not the gateway MAC.
    expect(cells.nth(12)).to_have_text("1000")  # Show the cached link speed.
    expect(cells.nth(13)).to_have_text("Unavailable")  # Do not show the raw receive counter.
    expect(cells.nth(14)).to_have_text("Unavailable")  # Do not show the raw transmit counter.
    expect(page.get_by_role("button", name="Peer paths unavailable")).to_be_disabled()  # Do not show zero paths.
    assert blocked_collector.call_count == 0  # Prove that no Mist read ran.
    assert ("GET", "/wan-dashboard/api/gateways/gw-a/ports") in observed  # Read the cache-only detail route.
    assert [method for method, _path in observed if method != "GET"] == []  # Send no refresh or write request.


def test_open_port_details_keep_their_time_after_a_new_snapshot(
    page: Any, dashboard_url: str, blocked_collector: MagicMock, cached_snapshot: dict[str, Any]
) -> None:
    """Flag old port rows after a status poll without a second detail request."""
    later = cached_snapshot["collected_at"]
    cached_snapshot["collected_at"] = (datetime.fromisoformat(later) - timedelta(minutes=42)).isoformat()
    status = {"status": "complete", "last_complete_at": cached_snapshot["collected_at"]}
    page.clock.install()  # Advance the existing poll without a real delay.
    page.route("**/api/refresh-status", lambda route: route.fulfill(json=status))
    page.goto(f"{dashboard_url}/wan-dashboard", wait_until="networkidle", timeout=15000)
    page.get_by_role("button", name="Show details for Gateway A").click()
    details = page.get_by_test_id("wan-port-details-row")
    collected = page.get_by_test_id("wan-port-details-collected")
    original = collected.inner_text()
    expect(details.get_by_role("status")).not_to_be_visible()  # The times initially match.

    cached_snapshot["collected_at"] = status["last_complete_at"] = later
    cached_snapshot["data"][0]["ports"][0]["up"] = False  # A second read would show the new link state.
    page.clock.fast_forward(5000)
    expect(details.get_by_role("status")).to_contain_text("These port details are stale.")
    expect(collected).to_have_text(original)
    expect(details.get_by_role("cell", name="Up", exact=True)).to_be_visible()
    assert blocked_collector.call_count == 0


def test_newer_port_details_differ_from_the_displayed_overview(
    page: Any, dashboard_url: str, blocked_collector: MagicMock, cached_snapshot: dict[str, Any]
) -> None:
    """Identify a newer detail snapshot when no worker status time exists."""
    later = cached_snapshot["collected_at"]
    cached_snapshot["collected_at"] = (datetime.fromisoformat(later) - timedelta(minutes=1)).isoformat()
    page.goto(f"{dashboard_url}/wan-dashboard", wait_until="networkidle", timeout=15000)
    cached_snapshot["collected_at"] = later
    page.get_by_role("button", name="Show details for Gateway A").click()
    details = page.get_by_test_id("wan-port-details-row")
    expect(details.get_by_role("status")).to_contain_text("The snapshot times differ.")
    expect(details).not_to_contain_text("These port details are stale.")
    assert blocked_collector.call_count == 0


@pytest.mark.parametrize("width", [390, 1080, 1700])
def test_port_rows_stay_compact(page: Any, dashboard_url: str, blocked_collector: MagicMock, width: int) -> None:
    """Keep port names on one line and horizontal scrolling inside the gateway panel."""
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(f"{dashboard_url}/wan-dashboard", wait_until="networkidle", timeout=15000)
    page.get_by_role("button", name="Show details for Gateway A").click()
    port = page.get_by_test_id("wan-port-details-row").locator("tbody td").first
    expect(port).to_have_text("ge-0/0/0")

    lines = port.evaluate("""cell => {
            const text = document.createRange();
            text.selectNodeContents(cell);
            return text.getClientRects().length;
        }""")
    assert lines == 1
    assert port.evaluate("cell => cell.offsetHeight <= 2 * parseFloat(getComputedStyle(cell).lineHeight)") is True
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth") is True
    port.evaluate(
        "cell => cell.scrollIntoView({block: 'center', inline: 'start'})"
    )  # Avoid fractional bottom clipping.
    expect(port).to_be_in_viewport(ratio=1)
    last_action = page.get_by_role("button", name="Peer paths unavailable")
    if width < 1700:  # Only narrower screens need to scroll to the last column.
        last_action.scroll_into_view_if_needed()
    expect(last_action).to_be_in_viewport(ratio=1)
    assert blocked_collector.call_count == 0
