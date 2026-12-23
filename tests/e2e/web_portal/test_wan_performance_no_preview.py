"""Verify that the WAN Performance portal no longer serves the removed synthetic preview."""

import logging

import pytest
from flask.testing import FlaskClient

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
