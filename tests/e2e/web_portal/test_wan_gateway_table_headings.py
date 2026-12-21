"""Verify that each WAN gateway table heading names the value in its column."""

from __future__ import annotations

import json  # Build the fixed overview response for the browser.
import logging  # Record the local test server lifecycle.
import socket  # Select an unused local port for the test server.
import threading  # Serve Flask while Playwright loads the page.
from collections.abc import Iterator  # Type the server fixture lifetime.
from typing import Any  # Type the shared Flask and browser fixtures.

import pytest  # Provide fixtures and the optional browser dependency.

pytest.importorskip("playwright", reason="playwright is absent, so no browser test can run")  # Require browser support.
from playwright.sync_api import Locator, expect  # Type cells and wait for rendering.

logger = logging.getLogger(__name__)  # Keep browser evidence under this test module.
EXPECTED_HEADINGS = (  # Gateway table headings, in the column order that the row builder fills.
    "Site",  # Column 1: the site name.
    "Gateway",  # Column 2: the gateway name.
    "Model",  # Column 3: the gateway model.
    "Status",  # Column 4: the connection status.
    "External IP",  # Column 5: the external address of the gateway.
    "Uptime",  # Column 6: the uptime, in days and hours.
    "WAN ports",  # Column 7: the number of WAN ports.
    "Details",  # Column 8: the visually hidden heading of the detail button.
)
EXPECTED_VALUES = (  # Row values for the fixture, in the same column order as the headings.
    "Test Site",  # Column 1: the fictional site name.
    "Gateway A",  # Column 2: the fictional gateway name.
    "Synthetic Model",  # Column 3: the fictional model.
    "connected",  # Column 4: the fixed status.
    "203.0.113.10",  # Column 5: a documentation address from RFC 5737, so no real address appears.
    "1d 1h",  # Column 6: the 90000-second uptime, formatted by the dashboard script.
    "3",  # Column 7: the fictional WAN port count.
    "Details",  # Column 8: the detail button.
)
OVERVIEW_RESPONSE = json.dumps(  # Supply one fictional live gateway with a known uptime and port count.
    {
        "status": "ok",  # Identify a complete snapshot.
        "data_source": "live",  # Pass the dashboard source check.
        "data": [
            {
                "device_id": "gw-a",  # Use a fictional gateway identifier.
                "site_id": "site-a",  # Use a fictional site identifier.
                "site_name": "Test Site",  # Keep the site name fictional.
                "name": "Gateway A",  # Keep the gateway name fictional.
                "model": "Synthetic Model",  # Use no production model.
                "status": "connected",  # Keep the status value fixed.
                "ip": "203.0.113.10",  # Use a documentation address from RFC 5737.
                "uptime": 90000,  # Hold exactly 1 day and 1 hour, so the rendered text is fixed.
                "wan_port_count": 3,  # Use a count that differs from the uptime text.
            }
        ],
        "notice": None,  # Keep the page free of stale notices.
    }
)
REFRESH_STATUS_RESPONSE = json.dumps(  # Keep refresh state local and disabled.
    {
        "status": "disabled",  # Disable the refresh worker for this page.
        "current_phase": None,  # No refresh phase is active.
        "completed_pages": {},  # No refresh page was completed.
        "last_complete_at": None,  # No refresh has completed.
        "safe_error": None,  # No refresh error exists.
        "queued_follow_up": False,  # No follow-up refresh is queued.
    }
)


@pytest.fixture(scope="module")
def dashboard_url(flask_app: Any) -> Iterator[str]:
    """Serve the existing portal for one browser test module."""
    from werkzeug.serving import make_server  # Reuse the Flask app without a new service.

    with socket.socket() as probe:  # Ask the operating system for an unused port.
        probe.bind(("127.0.0.1", 0))  # Keep the test server on the local host.
        port = int(probe.getsockname()[1])  # Read the assigned port before closing the probe.
    server = make_server("127.0.0.1", port, flask_app, threaded=True)  # Serve only this test's portal.
    thread = threading.Thread(target=server.serve_forever, daemon=True)  # Keep browser requests responsive.
    logger.info("WAN gateway table browser server starting on port %d", port)  # Record the local server action.
    thread.start()  # Start the portal before the browser navigates.
    logger.debug("WAN gateway table browser server started on port %d", port)  # Record the ready state.
    try:
        yield f"http://127.0.0.1:{port}"  # Give the browser the local portal address.
    finally:
        logger.info("WAN gateway table browser server stopping on port %d", port)  # Record the shutdown action.
        server.shutdown()  # Stop the local server after the browser test.
        thread.join(timeout=10)  # Wait for the serving thread to exit.
        logger.debug("WAN gateway table browser server stopped on port %d", port)  # Record the shutdown result.


def column_texts(cells: Locator) -> tuple[str, ...]:
    """Return the trimmed text of each cell, in column order.

    Args:
        cells: A locator that matches the cells of one heading row or one table row.

    Returns:
        The text of each cell, without the whitespace around it.
    """
    return tuple(text.strip() for text in cells.all_text_contents())  # Drop surrounding whitespace.


def test_gateway_headings_name_the_values_below_them(page: Any, dashboard_url: str, flask_app: Any) -> None:
    """Place each gateway value under the heading that names it."""
    flask_app.extensions.pop("wan_dashboard_worker", None)  # Keep the refresh worker disabled for this page.
    page.route(  # Supply one fictional live overview without a Mist request.
        "**/wan-dashboard/api/overview",
        lambda route: route.fulfill(status=200, content_type="application/json", body=OVERVIEW_RESPONSE),
    )
    page.route(  # Keep the refresh status local and disabled.
        "**/wan-dashboard/api/refresh-status",
        lambda route: route.fulfill(status=200, content_type="application/json", body=REFRESH_STATUS_RESPONSE),
    )
    logger.info("Opening the WAN dashboard to compare gateway table headings with values")  # Log before the page load.
    page.goto(f"{dashboard_url}/wan-dashboard", wait_until="networkidle", timeout=15000)  # Load the portal page.
    expect(page.get_by_test_id("wan-gateway-row")).to_have_count(1)  # Wait for the one fictional gateway row.
    headings = column_texts(page.get_by_test_id("wan-gateway-table").locator("thead th"))  # Read headings in order.
    values = column_texts(page.get_by_test_id("wan-gateway-row").locator("td"))  # Read row values in order.
    logger.debug("Read %d gateway table headings and %d row values", len(headings), len(values))  # Log the counts.
    assert headings == EXPECTED_HEADINGS  # Require the heading order to match the row builder order.
    assert values == EXPECTED_VALUES  # Require the value order to match the heading order.
    named = dict(zip(headings, values, strict=True))  # Pair each heading with the value beneath it.
    assert named["Uptime"] == "1d 1h"  # The uptime text must sit under the Uptime heading.
    assert named["WAN ports"] == "3"  # The port count must sit under the WAN ports heading.
