"""Verify that the WAN Performance portal no longer serves the removed synthetic preview."""

import logging
from unittest.mock import MagicMock

import pytest
from flask.testing import FlaskClient

from src.interfaces.wan_performance.collection.live_service import LiveService

logger = logging.getLogger(__name__)  # Keep route and navigation records on the test logger.
SITE_ID = "11111111-1111-1111-1111-111111111111"  # Use a site shape that the removed preview once served.
GATEWAY_ID = "aabbccddeeff"  # Use the gateway identifier that the removed preview once served.
REMOVED_PREVIEW_PATHS = (  # List every former synthetic page that must now be absent.
    "/wan-performance/",
    f"/wan-performance/gateway/{GATEWAY_ID}?site_id={SITE_ID}",
    f"/wan-performance/port/{SITE_ID}/ge-0%2F0%2F1?gateway_id={GATEWAY_ID}",
    f"/wan-performance/vpn/{SITE_ID}/11%3A22%3A33%3A44%3A55%3A66",
    "/wan-performance/preview/",
    f"/wan-performance/preview/gateway/{GATEWAY_ID}",
    f"/wan-performance/preview/port/{SITE_ID}/ge-0%2F0%2F1",
    f"/wan-performance/preview/vpn/{SITE_ID}/11%3A22%3A33%3A44%3A55%3A66",
)
LIVE_PAGE_PATHS = (  # List every operator-facing live WAN page that must omit simulated example text.
    "/wan-performance/live/",
    f"/wan-performance/live/gateway/{GATEWAY_ID}?site_id={SITE_ID}",
    f"/wan-performance/live/port/{SITE_ID}/ge-0%2F0%2F1?gateway_id={GATEWAY_ID}",
    f"/wan-performance/live/vpn/{SITE_ID}/11%3A22%3A33%3A44%3A55%3A66",
    "/wan-performance/live/replacements",
)
SIMULATED_TEXT = (  # Name each simulated-data marker that an operator must not see on a live page.
    "offline example",
    "synthetic data",
    "synthetic preview",
    'data-testid="wan-offline-link"',
)


def test_portal_navigation_opens_live_wan_snapshots(client: FlaskClient) -> None:
    """Open live snapshots from the portal navigation and expose no preview link."""
    logger.info("Loading the existing portal dashboard to inspect navigation")  # Trace before the navigation read.
    response = client.get("/")  # Read the portal home page that renders the navigation.
    page = response.get_data(as_text=True)  # Decode the page once for each navigation assertion.
    assert response.status_code == 200, f"The portal dashboard returned {response.status_code}."
    assert 'data-testid="nav-wan-performance"' in page, "The portal navigation omitted WAN Performance."
    assert 'href="/wan-performance/live/"' in page, "The portal navigation does not open live snapshots."
    assert ">WAN Performance</a>" in page, "The navigation does not identify the live portal."
    assert "isolated synthetic preview" not in page, "The navigation still names the removed preview."
    logger.debug("The portal navigation exposed live WAN snapshots only")  # Record the verified navigation state.


@pytest.mark.parametrize("path", REMOVED_PREVIEW_PATHS)
def test_removed_preview_routes_return_not_found(client: FlaskClient, path: str) -> None:
    """Return not found for each former synthetic page rather than render sample data."""
    logger.info("Requesting a removed WAN preview route")  # Trace before the route request.
    response = client.get(path)  # Request the former synthetic page through the portal client.
    logger.debug("The removed WAN preview route returned status %s", response.status_code)  # Record the status only.
    assert response.status_code == 404, f"The removed preview route returned {response.status_code}."


def test_live_overview_renders_without_a_preview_link(client: FlaskClient) -> None:
    """Render the cached live overview without any link or label for the removed preview."""
    logger.info("Requesting the cached live WAN overview")  # Trace before the live page request.
    response = client.get("/wan-performance/live/")  # Read the cached live overview through the portal client.
    page = response.get_data(as_text=True)  # Decode the rendered live page for absence checks.
    assert response.status_code == 200, f"The live WAN overview returned {response.status_code}."
    assert 'data-testid="wan-live-back-link"' in page, "The live WAN overview did not render its page body."
    assert 'data-testid="wan-offline-link"' not in page, "The live page still links to the removed preview."
    assert "isolated synthetic preview" not in page, "The live page still names the removed preview."
    logger.debug("The cached live overview exposed no preview link")  # Record the verified live state.


LIVE_SNAPSHOT = {  # Seed one cached organization snapshot with one real port row for the overview smoke test.
    "org_id": "org-one",
    "provenance": "live",
    "collected_at_utc": "2024-01-01T12:34:00+00:00",
    "ports": [
        {
            "org_id": "org-one",
            "site_id": "site-one",
            "mac": "aabbccddeeff",
            "port_id": "ge-0/0/0",
            "rx_bps": 40,
            "tx_bps": 80,
        }
    ],
    "peers": [],
    "partial": False,
}


def test_live_overview_smoke_shows_cached_rows_and_refresh_state_without_synthetic_section(
    client: FlaskClient,
) -> None:
    """Render seeded cached rows and refresh state on the live overview, with no synthetic section."""
    logger.info("Seeding one cached organization snapshot for the live overview smoke test")  # Trace before seeding.
    store = MagicMock()  # Stand in for the shared Redis store without any network connection.
    store.cached.return_value = LIVE_SNAPSHOT  # Serve the seeded snapshot as the current cache.
    history = MagicMock()  # Stand in for the durable history store without writes.
    history.read.return_value = ()  # Report no history rows for the overview read.
    app = client.application  # Reach the portal configuration that the live routes read.
    previous_org = app.config.get("ORG_ID")  # Keep the previous organization for restoration.
    app.config["WAN_LIVE_SERVICE"] = LiveService(MagicMock(), "org-one", store, history)  # Inject the seeded service.
    app.config["ORG_ID"] = "org-one"  # Scope the overview to the seeded organization.
    try:  # Restore the configuration even when the request fails.
        response = client.get("/wan-performance/live/")  # Read the cached overview through the portal client.
    finally:
        app.config.pop("WAN_LIVE_SERVICE", None)  # Remove the injected service after the request.
        app.config["ORG_ID"] = previous_org  # Restore the previous organization value.
    page = response.get_data(as_text=True)  # Decode the rendered overview once for each assertion.
    assert response.status_code == 200, f"The live WAN overview returned {response.status_code}."
    assert 'data-testid="wan-live-overview"' in page, "The live overview did not render its page body."
    assert "Live snapshot" in page, "The overview does not state the cached snapshot state."
    assert 'data-testid="wan-live-refresh"' in page, "The overview does not render its refresh control."
    assert "ge-0/0/0" in page, "The overview does not render the cached port row."
    assert "offline example" not in page.lower(), "The overview still renders the offline example section."
    assert "synthetic data" not in page.lower(), "The overview still renders synthetic data text."
    store.acquire.assert_not_called()  # A read must not start a Mist refresh or take the cooldown.
    logger.debug("The live overview rendered cached rows and refresh state without synthetic text")


def test_live_overview_without_a_cached_snapshot_renders_an_empty_page(client: FlaskClient) -> None:
    """Render an empty overview when no snapshot is cached, with no rows, no refresh call, and no synthetic text."""
    logger.info("Requesting the live WAN overview with an empty cache")  # Trace before the request.
    store = MagicMock()  # Stand in for the shared Redis store without any network connection.
    store.cached.return_value = None  # Model an empty cache, which must render an empty page.
    history = MagicMock()  # Stand in for the durable history store without writes.
    history.read.return_value = ()  # Report no history rows for the overview read.
    app = client.application  # Reach the portal configuration that the live routes read.
    previous_org = app.config.get("ORG_ID")  # Keep the previous organization for restoration.
    app.config["WAN_LIVE_SERVICE"] = LiveService(
        MagicMock(), "org-one", store, history
    )  # Inject the empty-cache service.
    app.config["ORG_ID"] = "org-one"  # Scope the overview to the seeded organization.
    try:  # Restore the configuration even when the request fails.
        response = client.get("/wan-performance/live/")  # Read the empty cache through the portal client.
    finally:
        app.config.pop("WAN_LIVE_SERVICE", None)  # Remove the injected service after the request.
        app.config["ORG_ID"] = previous_org  # Restore the previous organization value.
    page = response.get_data(as_text=True)  # Decode the rendered page for each assertion.
    assert response.status_code == 200, f"The empty live WAN overview returned {response.status_code}."
    assert "ge-0/0/0" not in page, "An empty cache must not render a port row."
    assert "offline example" not in page.lower(), "The empty overview still renders the offline example section."
    assert "synthetic data" not in page.lower(), "The empty overview still renders synthetic data text."
    store.acquire.assert_not_called()  # An empty cache must not start a Mist refresh.
    logger.debug("The empty live overview rendered no rows and no synthetic text")  # Record the verified state.


def test_live_overview_without_a_history_store_keeps_cached_rows(client: FlaskClient) -> None:
    """Keep cached rows visible without a history store, with no refresh call and no synthetic text."""
    logger.info("Requesting the live WAN overview without a history store")  # Trace before the request.
    store = MagicMock()  # Stand in for the shared Redis store without any network connection.
    store.cached.return_value = LIVE_SNAPSHOT  # Serve the seeded snapshot as the current cache.
    app = client.application  # Reach the portal configuration that the live routes read.
    previous_org = app.config.get("ORG_ID")  # Keep the previous organization for restoration.
    app.config["WAN_LIVE_SERVICE"] = LiveService(
        MagicMock(), "org-one", store, None
    )  # Inject the service without history.
    app.config["ORG_ID"] = "org-one"  # Scope the overview to the seeded organization.
    try:  # Restore the configuration even when the request fails.
        response = client.get("/wan-performance/live/")  # Read the cached overview through the portal client.
    finally:
        app.config.pop("WAN_LIVE_SERVICE", None)  # Remove the injected service after the request.
        app.config["ORG_ID"] = previous_org  # Restore the previous organization value.
    page = response.get_data(as_text=True)  # Decode the rendered overview for each assertion.
    assert response.status_code == 200, f"The live WAN overview returned {response.status_code}."
    assert "ge-0/0/0" in page, "The overview hides cached rows when no history store is configured."
    assert "offline example" not in page.lower(), "The overview renders the offline example without history."
    assert "synthetic data" not in page.lower(), "The overview renders synthetic data text without history."
    store.acquire.assert_not_called()  # A missing history store must not start a Mist refresh.
    logger.debug("The live overview kept cached rows without a history store")  # Record the verified state.


def test_replacement_page_offers_no_synthetic_archive_controls(client: FlaskClient) -> None:
    """Keep the operator replacement page limited to live archive import and declaration export."""
    logger.info("Requesting the WAN replacement page")  # Trace before the replacement page request.
    page = client.get("/wan-performance/live/replacements").get_data(as_text=True)  # Read the rendered forms.
    assert 'data-testid="wan-archive-file"' in page, "The replacement page did not render its archive form."
    assert "IMPORT_SYNTHETIC" not in page, "The replacement page still offers synthetic archive import."
    assert 'data-testid="wan-archive-export"' not in page, "The replacement page still offers synthetic export."
    assert "Type IMPORT for matching live provenance" in page, "The replacement page omits the live import word."
    logger.debug("The replacement page exposed only live archive controls")  # Record the verified page state.


@pytest.mark.parametrize("path", LIVE_PAGE_PATHS)
def test_live_pages_omit_simulated_example_text(client: FlaskClient, path: str) -> None:
    """Keep simulated example text out of every operator-facing live WAN page."""
    logger.info("Requesting a live WAN page to check for simulated example text")  # Trace before the page request.
    page = client.get(path).get_data(as_text=True).lower()  # Read the rendered page once for case-insensitive checks.
    for marker in SIMULATED_TEXT:  # Check each simulated-data marker against the rendered page.
        assert marker not in page, f"The live WAN page {path} still contains {marker!r}."
    logger.debug("The live WAN page exposed no simulated example text")  # Record the verified page state.
