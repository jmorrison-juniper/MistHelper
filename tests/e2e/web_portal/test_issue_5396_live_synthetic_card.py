"""Verify that the live WAN dashboard never shows the offline synthetic example card (issue #5396)."""

from __future__ import annotations

import json  # Build fixed local API responses for the browser.
import logging  # Record the local test server lifecycle.
import socket  # Select an unused local port.
import threading  # Serve Flask while Playwright loads the page.
from collections.abc import Iterator  # Type the server fixture lifetime.
from typing import Any  # Type the shared Flask and browser fixtures.

import pytest  # Provide fixtures and the optional browser dependency.

pytest.importorskip("playwright", reason="playwright is absent, so no browser test can run")  # Require browser support.
from playwright.sync_api import expect  # Wait for browser-rendered state.

logger = logging.getLogger(__name__)  # Keep browser evidence under this test module.
CURRENT_OVERVIEW_RESPONSE = json.dumps(  # Keep current live rows fictional and local.
    {
        "status": "ok",  # Identify a current complete snapshot.
        "data_source": "live",  # Distinguish SDK data from the offline example.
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
REFRESH_STATUS_RESPONSE = json.dumps(  # Keep browser refresh progress fictional and bounded.
    {
        "status": "disabled",  # Keep the refresh worker disabled for this offline page.
        "current_phase": None,  # Report no active refresh phase.
        "completed_pages": {},  # Report no completed refresh pages.
        "last_complete_at": None,  # Report no complete refresh time.
        "safe_error": None,  # Report no refresh error.
        "queued_follow_up": False,  # Keep follow-up state explicit.
    }
)


@pytest.fixture(scope="module")
def dashboard_url(flask_app: Any) -> Iterator[str]:
    """Serve the existing portal for this browser test module."""
    from werkzeug.serving import make_server  # Reuse the Flask test app without a new service.

    with socket.socket() as probe:  # Ask the operating system for an unused port.
        probe.bind(("127.0.0.1", 0))  # Keep the test server on the local host.
        port = int(probe.getsockname()[1])  # Read the assigned port before closing the probe.
    server = make_server("127.0.0.1", port, flask_app, threaded=True)  # Serve only this test's portal.
    thread = threading.Thread(target=server.serve_forever, daemon=True)  # Keep browser requests responsive.
    logger.info("Live card browser server starting on port %d", port)  # Record the local server action.
    thread.start()  # Start the portal before the browser navigates.
    logger.debug("Live card browser server started on port %d", port)  # Record the ready state.
    try:
        yield f"http://127.0.0.1:{port}"  # Give the browser the local portal address.
    finally:
        logger.info("Live card browser server stopping on port %d", port)  # Record the shutdown action.
        server.shutdown()  # Stop the local server after the browser test.
        thread.join(timeout=10)  # Wait for the serving thread to exit.
        logger.debug("Live card browser server stopped on port %d", port)  # Record the shutdown result.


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
