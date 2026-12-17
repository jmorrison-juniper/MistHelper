"""Verify the license history selector and export in a browser with synthetic routes and no Mist access."""

import json
from typing import Any

from playwright.sync_api import expect

ORG_NORTH = "org-north"  # Organization that stays selected in the test.
ORG_SOUTH = "org-south"  # Organization that the operator deselects.
EXPORT_STEM = "mist_org_license_history_20261216T000000Z_1a2b3c4d"  # Generated name prefix for the synthetic files.


def _serve_history(page: Any, address: str, export_bodies: list[dict[str, Any]]) -> None:
    """Serve discovery and export responses, and record each export request body."""
    page.route(
        "**/api/license-comparison/organizations",
        lambda route: route.fulfill(
            json={
                "organizations": [
                    {"org_id": ORG_NORTH, "name": "North", "source": "msp"},
                    {"org_id": ORG_SOUTH, "name": "<img src=x onerror=alert(1)>", "source": "msp"},
                ],
                "errors": [],
            }
        ),
    )  # Two organizations, one with markup in its name.

    def fulfill_export(route: Any) -> None:
        """Record the request body and return three download links."""
        export_bodies.append(json.loads(route.request.post_data or "{}"))  # Keep the exact selection that was sent.
        route.fulfill(
            json={
                "organization_count": len(export_bodies[-1].get("organization_ids") or [ORG_NORTH, ORG_SOUTH]),
                "files": [
                    {
                        "format": name,
                        "filename": f"{EXPORT_STEM}.{name}",
                        "bytes": 10,
                        "url": f"/api/license-history/download/{EXPORT_STEM}.{name}",
                    }
                    for name in ("json", "yaml", "csv")
                ],
                "discovery_errors": [],
            }
        )

    page.route("**/api/license-history/export", fulfill_export)  # Replace the real export with a recorded response.
    page.goto(address + "/license-history")
    expect(page.get_by_test_id("history-org-checkbox")).to_have_count(2)  # Wait for the selector to render.


def test_deselect_one_organization_then_export_three_formats(page: Any, licensing_portal_url: str) -> None:
    """Deselect one organization, export, and see three download links for the same run."""
    bodies: list[dict[str, Any]] = []  # Recorded export requests.
    _serve_history(page, licensing_portal_url, bodies)
    expect(page.get_by_test_id("history-selected-count")).to_have_text("2")  # All selected by default.
    page.get_by_test_id("history-org-checkbox").nth(1).uncheck()  # Deselect the second organization.
    expect(page.get_by_test_id("history-selected-count")).to_have_text("1")  # Preview updates at once.
    page.get_by_test_id("history-export-button").click()
    expect(page.get_by_test_id("history-download-link")).to_have_count(3)  # One link for each format.
    assert bodies[0]["organization_ids"] == [ORG_NORTH]  # The deselected organization was never sent.
    assert {link.get_attribute("data-format") for link in page.get_by_test_id("history-download-link").all()} == {
        "json",
        "yaml",
        "csv",
    }


def test_empty_selection_disables_export_and_markup_stays_text(page: Any, licensing_portal_url: str) -> None:
    """Clearing every organization disables export, and organization markup is shown as text."""
    bodies: list[dict[str, Any]] = []  # Recorded export requests.
    _serve_history(page, licensing_portal_url, bodies)
    page.get_by_test_id("history-clear-all").click()  # Uncheck every organization.
    expect(page.get_by_test_id("history-export-button")).to_be_disabled()  # An empty selection cannot export.
    page.get_by_test_id("history-select-all").click()  # Select every organization again.
    expect(page.get_by_test_id("history-selected-names")).to_contain_text("<img src=x onerror=alert(1)>")
    assert page.locator("#history-selected-names img").count() == 0  # Markup never becomes an element.
    assert bodies == []  # No export was sent by the selector changes.


def _serve_discovery(page: Any, address: str, status: int, body: dict[str, Any] | None) -> None:
    """Serve one discovery response with a chosen HTTP status and body."""
    page.route(
        "**/api/license-comparison/organizations",
        lambda route: route.fulfill(status=status, json=body) if body is not None else route.abort(),
    )  # Replace discovery with the scripted response.
    page.goto(address + "/license-history")  # Load the selector against that response.


def test_failed_discovery_is_an_error_not_an_empty_account(page: Any, licensing_portal_url: str) -> None:
    """A rejected discovery request names the failure and shows no empty-account message."""
    _serve_discovery(
        page,
        licensing_portal_url,
        502,
        {
            "organizations": [],
            "errors": [{"operation": "listMspOrgs", "status_code": 403, "error": "listMspOrgs returned HTTP 403."}],
        },
    )
    expect(page.get_by_test_id("history-status")).to_have_attribute("data-tone", "error")
    expect(page.get_by_test_id("history-status")).to_contain_text("could not be loaded (HTTP 502)")
    expect(page.get_by_test_id("history-discovery-errors")).to_contain_text("listMspOrgs returned HTTP 403.")
    expect(page.get_by_test_id("history-org-checkbox")).to_have_count(0)  # Nothing is offered for export.
    expect(page.get_by_test_id("history-export-button")).to_be_disabled()
    expect(page.get_by_test_id("history-status")).not_to_contain_text("No accessible organization")


def test_partial_discovery_keeps_the_organizations_and_warns(page: Any, licensing_portal_url: str) -> None:
    """A partial discovery shows the organizations it found and a warning that the list may be incomplete."""
    _serve_discovery(
        page,
        licensing_portal_url,
        200,
        {
            "organizations": [{"org_id": ORG_NORTH, "name": "North", "source": "msp"}],
            "errors": [{"operation": "listMspOrgs", "status_code": 500, "error": "listMspOrgs returned HTTP 500."}],
        },
    )
    expect(page.get_by_test_id("history-org-checkbox")).to_have_count(1)  # The organization that loaded is offered.
    expect(page.get_by_test_id("history-status")).to_have_attribute("data-tone", "warning")
    expect(page.get_by_test_id("history-status")).to_contain_text("Discovery was partial")
    expect(page.get_by_test_id("history-status")).not_to_contain_text(
        "Choose organizations"
    )  # No claim of completeness.
    expect(page.get_by_test_id("history-discovery-errors")).to_contain_text("HTTP 500")


def test_non_json_export_failure_restores_controls_and_hides_old_links(page: Any, licensing_portal_url: str) -> None:
    """A successful run followed by an HTML 500 clears the old links and re-enables export."""
    bodies: list[dict[str, Any]] = []  # Recorded export requests.
    _serve_history(page, licensing_portal_url, bodies)
    page.get_by_test_id("history-export-button").click()
    expect(page.get_by_test_id("history-download-link")).to_have_count(3)  # The first run succeeds.
    page.route(
        "**/api/license-history/export",
        lambda route: route.fulfill(status=500, content_type="text/html", body="<html>Server error</html>"),
    )  # The second run returns an HTML error page, not JSON.
    page.get_by_test_id("history-export-button").click()
    expect(page.get_by_test_id("history-status")).to_have_attribute("data-tone", "error")
    expect(page.get_by_test_id("history-status")).to_contain_text("The export failed (HTTP 500).")
    expect(page.get_by_test_id("history-download-link")).to_have_count(0)  # Old links are gone.
    expect(page.get_by_test_id("history-export-button")).to_be_enabled()  # The operator can try again.


def test_network_failure_during_export_restores_controls(page: Any, licensing_portal_url: str) -> None:
    """A dropped connection during export reports one failure and re-enables the export button."""
    _serve_history(page, licensing_portal_url, [])
    page.route("**/api/license-history/export", lambda route: route.abort())  # The connection drops mid-request.
    page.get_by_test_id("history-export-button").click()
    expect(page.get_by_test_id("history-status")).to_have_attribute("data-tone", "error")
    expect(page.get_by_test_id("history-status")).to_contain_text("could not reach the portal")
    expect(page.get_by_test_id("history-download-link")).to_have_count(0)
    expect(page.get_by_test_id("history-export-button")).to_be_enabled()
