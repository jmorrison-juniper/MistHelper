"""A session that ends must leave no organization, selection, progress, or download link on the page."""

from typing import Any

from playwright.sync_api import expect

from tests.e2e.web_portal.licensing_comparison.operator_journeys.conftest import (
    OperatorPortal,
    signed_in_account,
    signed_out_account,
)
from tests.e2e.web_portal.licensing_comparison.operator_journeys.test_export_jobs import (
    JOB_ID,
    STEM,
    _files,
    _serve_signed_in_export,
)


def _complete_export(page: Any, operator_portal: OperatorPortal) -> None:
    """Load a signed-in page with two organizations, then export to three visible download links.

    Args:
        page: The Playwright page under test.
        operator_portal: The running portal handle.
    """
    status_replies = [
        {
            "job_id": JOB_ID,
            "status": "complete",
            "reason": None,
            "organization_count": 2,
            "files": _files(lambda name: f"/api/license-history/download/{STEM}.{name}"),
        }
    ]  # One completed job with the three formats.
    _serve_signed_in_export(page, operator_portal, status_replies)  # Organizations are listed first.
    page.get_by_test_id("history-export-button").click()  # Start the export.
    expect(page.get_by_test_id("history-download-link")).to_have_count(3, timeout=15000)  # Links are visible.


def _assert_page_is_empty(page: Any) -> None:
    """Check that no organization, selection, progress, or download content remains on the page.

    Args:
        page: The Playwright page under test.
    """
    expect(page.get_by_test_id("history-org-checkbox")).to_have_count(0)  # No organization rows.
    expect(page.get_by_test_id("history-selected-count")).to_have_text("0")  # No selection count.
    expect(page.locator('[data-testid="history-selected-names"] li')).to_have_count(0)  # No preview names.
    expect(page.get_by_test_id("history-download-link")).to_have_count(0)  # No download links.
    expect(page.get_by_test_id("history-status")).to_be_empty()  # No progress or result line.
    expect(page.get_by_test_id("history-export-button")).to_be_disabled()  # No export.
    assert STEM not in page.content()  # No old file name remains anywhere on the page.
    assert "org-north" not in page.content()  # No old organization identifier remains.


def test_logout_cleanup_failure_clears_organizations_and_downloads(page: Any, operator_portal: OperatorPortal) -> None:
    """The backend cleared the session but cleanup failed. The page must not keep the old data visible."""
    _complete_export(page, operator_portal)  # Real visible organization and download content first.
    expect(page.get_by_test_id("history-selected-names")).to_contain_text("North")  # Visible before logout.
    page_errors: list[str] = []  # Any uncaught script error, such as a recursion overflow.
    page.on("pageerror", lambda error: page_errors.append(str(error)))  # Record every page error.
    page.route(
        "**/operator/logout",
        lambda route: route.fulfill(status=500, json={"ok": False, "reason": "cleanup_failed"}),
    )  # The backend cleared the cookie but reported an incomplete release.
    page.get_by_test_id("operator-sign-out").click()  # Sign out.
    expect(page.get_by_test_id("operator-account-panel")).to_have_attribute("data-state", "signed_out")  # Not signed in
    expect(page.get_by_test_id("operator-sentence")).to_contain_text("could not finish cleaning up")  # Kept sentence
    expect(page.get_by_test_id("operator-sign-in-form")).to_be_visible()  # The form is offered again
    _assert_page_is_empty(page)  # Organization names, selection, progress, and links are gone.
    assert page_errors == []  # The event did not recurse or throw.


def test_expired_session_on_export_clears_the_page_once(page: Any, operator_portal: OperatorPortal) -> None:
    """A 401 from the export route clears the page and shows the session-ended sentence, with no loop."""
    _complete_export(page, operator_portal)  # Visible content before the session ends.
    page_errors: list[str] = []  # Any uncaught script error.
    page.on("pageerror", lambda error: page_errors.append(str(error)))  # Record every page error.
    page.route(
        "**/api/license-history/export",
        lambda route: route.fulfill(status=401, json={"ok": False, "reason": "session_not_found"}),
    )  # The Mist-backed session has ended on the server.
    page.get_by_test_id("history-export-button").click()  # Start an export that the server refuses.
    expect(page.get_by_test_id("operator-account-panel")).to_have_attribute("data-state", "session_ended")  # Ended
    expect(page.get_by_test_id("operator-sentence")).to_contain_text("Your session ended")  # Fixed sentence
    _assert_page_is_empty(page)  # The same cleanup as logout failure.
    assert page_errors == []  # The dispatch and the listener did not loop.


def test_a_signed_out_reload_shows_nothing_and_rediscovery_restores_export(
    page: Any, operator_portal: OperatorPortal
) -> None:
    """Nothing survives a reload without a session. Export returns only after a valid discovery on a signed-in load."""
    _complete_export(page, operator_portal)  # Visible content before the logout.
    page.route(
        "**/operator/logout",
        lambda route: route.fulfill(status=500, json={"ok": False, "reason": "cleanup_failed"}),
    )  # Cleanup failed on the server.
    page.get_by_test_id("operator-sign-out").click()  # Sign out, which clears the page.
    operator_portal.use(signed_out_account())  # The server now reports no session on the next load.
    page.goto(operator_portal.url + "/license-history")  # A fresh page load.
    expect(page.get_by_test_id("operator-sign-in-form")).to_be_visible()  # The form is shown.
    _assert_page_is_empty(page)  # Nothing from the earlier session is restored.
    operator_portal.use(signed_in_account())  # A valid session exists on the next load.
    page.goto(operator_portal.url + "/license-history")  # Fresh load runs discovery again.
    expect(page.get_by_test_id("history-org-checkbox")).to_have_count(2)  # Rediscovered organizations.
    expect(page.get_by_test_id("history-export-button")).to_be_enabled()  # Export returns only now.
    assert page.get_by_test_id("history-org-checkbox").evaluate_all(
        "(checkboxes) => checkboxes.filter((checkbox) => checkbox.checked).map((checkbox) => checkbox.dataset.orgId)"
    ) == ["org-north", "org-south"]
