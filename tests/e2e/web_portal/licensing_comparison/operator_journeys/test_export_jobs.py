"""Operator export jobs: links appear only after a complete job, and only from this portal's download route."""

from typing import Any

from playwright.sync_api import expect

from tests.e2e.web_portal.licensing_comparison.operator_journeys.conftest import OperatorPortal, signed_in_account

JOB_ID = "a" * 32  # A synthetic opaque job identifier with the DM-C7 shape.
STATUS_URL = f"/api/license-history/export-jobs/{JOB_ID}"  # The only status route that the page may poll.
STEM = "mist_org_license_history_20261217T000000Z_1a2b3c4d"  # Synthetic file name stem.
DISCOVERY_BODY = {
    "organizations": [
        {"org_id": "org-north", "name": "North", "source": "msp"},
        {"org_id": "org-south", "name": "South", "source": "msp"},
    ],
    "errors": [],
}  # Two synthetic organizations, both selected by default.


def _files(url_for_format: Any) -> list[dict[str, Any]]:
    """Build the three file records of a completed job.

    Args:
        url_for_format: A function that returns the download URL for one format.

    Returns:
        One record for each of JSON, YAML, and CSV.
    """
    return [
        {
            "filename": f"{STEM}.{name}",
            "format": name,
            "size_bytes": 10,
            "url": url_for_format(name),
        }
        for name in ("json", "yaml", "csv")
    ]  # The same shape as the status reply of the server.


def _serve_signed_in_export(page: Any, portal: OperatorPortal, status_replies: list[dict[str, Any]]) -> list[str]:
    """Serve discovery, a 202 export, and scripted status replies, then open the page.

    Args:
        page: The Playwright page under test.
        portal: The running portal handle.
        status_replies: Status bodies, returned in order for each poll.

    Returns:
        The list that records each status URL the page polled.
    """
    portal.use(signed_in_account())  # Open the page with a live operator session.
    polled_urls: list[str] = []  # Every status request the page sent.
    page.route(
        "**/api/license-comparison/organizations",
        lambda route: route.fulfill(json=DISCOVERY_BODY),
    )  # Two organizations for the selector.
    page.route(
        "**/api/license-history/export",
        lambda route: route.fulfill(
            status=202,
            json={"job_id": JOB_ID, "status": "queued", "status_url": STATUS_URL},
        ),
    )  # The server accepts the job and returns its status URL.

    def answer_status(route: Any) -> None:
        """Record the polled URL and return the next scripted status."""
        polled_urls.append(route.request.url)  # Keep the exact URL for the check.
        index = min(len(polled_urls) - 1, len(status_replies) - 1)  # Repeat the last reply when the script runs out.
        route.fulfill(json=status_replies[index])  # Scripted job status.

    page.route("**/api/license-history/export-jobs/*", answer_status)  # Serve the status route.
    page.goto(portal.url + "/license-history")  # Open the history page with the session.
    expect(page.get_by_test_id("history-org-checkbox")).to_have_count(2)  # Wait for the selector.
    return polled_urls  # Return the record so the test can check each poll.


def test_links_appear_only_after_the_job_completes(page: Any, operator_portal: OperatorPortal) -> None:
    """A running job shows progress and no link, and the links appear once the job is complete."""
    status_replies = [
        {"job_id": JOB_ID, "status": "running", "reason": None, "organization_count": 2, "files": []},
        {
            "job_id": JOB_ID,
            "status": "complete",
            "reason": None,
            "organization_count": 2,
            "files": _files(lambda name: f"/api/license-history/download/{STEM}.{name}"),
        },
    ]  # One running reply, then the completed job.
    polled_urls = _serve_signed_in_export(page, operator_portal, status_replies)  # Set up the scripted job.
    page.get_by_test_id("history-export-button").click()  # Start the export.
    expect(page.get_by_test_id("history-status")).to_contain_text("still running")  # Progress while running.
    assert page.get_by_test_id("history-download-link").count() == 0  # No link before completion.
    expect(page.get_by_test_id("history-download-link")).to_have_count(
        3, timeout=15000
    )  # Three links after completion.
    assert polled_urls and all(url.endswith(STATUS_URL) for url in polled_urls)  # Only the job's status URL was read.


def test_failed_job_shows_one_sentence_and_no_links(page: Any, operator_portal: OperatorPortal) -> None:
    """A failed job shows the fixed sentence, no link, and turns the export button back on."""
    status_replies = [{"job_id": JOB_ID, "status": "failed", "reason": "export_incomplete", "files": []}]
    _serve_signed_in_export(page, operator_portal, status_replies)  # Set up the scripted failure.
    page.get_by_test_id("history-export-button").click()  # Start the export.
    expect(page.get_by_test_id("history-status")).to_contain_text(
        "did not finish for every selected organization"
    )  # Sentence S18.
    expect(page.get_by_test_id("history-status")).to_have_attribute("data-tone", "error")  # Shown as an error.
    assert page.get_by_test_id("history-download-link").count() == 0  # No file link after a failure.
    expect(page.get_by_test_id("history-export-button")).to_be_enabled()  # The operator can export again.


def test_download_link_outside_this_portal_is_refused(page: Any, operator_portal: OperatorPortal) -> None:
    """A completed job with an external file URL shows no link and a fixed sentence."""
    status_replies = [
        {
            "job_id": JOB_ID,
            "status": "complete",
            "reason": None,
            "organization_count": 2,
            "files": _files(lambda name: f"https://files.example.invalid/{STEM}.{name}"),
        }
    ]  # The server names a host that is not this portal.
    _serve_signed_in_export(page, operator_portal, status_replies)  # Set up the scripted reply.
    page.get_by_test_id("history-export-button").click()  # Start the export.
    expect(page.get_by_test_id("history-status")).to_contain_text("not available in this browser")  # Sentence S20.
    assert page.get_by_test_id("history-download-link").count() == 0  # The external URL never becomes a link.
    assert "files.example.invalid" not in page.content()  # The external host never reaches the page.
