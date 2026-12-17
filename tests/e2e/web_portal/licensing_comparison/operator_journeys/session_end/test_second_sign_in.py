"""A stale tab that still holds a live session is refused a second account, and the first session keeps working."""

from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import expect

from tests.e2e.web_portal.licensing_comparison.operator_journeys.conftest import OperatorPortal, signed_out_account
from tests.integration.web_portal.licensing_comparison.access.test_operator_routes import SyntheticLicensingWorker

FIRST_EMAIL = "first@example.invalid"  # The account that signs in first, on the live session.
SECOND_EMAIL = "second@example.invalid"  # The account that a stale tab tries to sign in next.
EXACT_SENTENCE = "This browser already has a signed-in account. Sign out before signing in to another account."


def test_stale_tab_second_sign_in_is_refused_and_keeps_the_first_session(
    page: Any, operator_portal: OperatorPortal, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second sign-in from a stale form shows the fixed sentence, starts no worker, and keeps the first session."""
    operator_portal.use(None)  # Real browser session for the whole test.
    reads: list[str] = []  # Every organization read by a worker.
    SyntheticLicensingWorker.configure(monkeypatch, reads)  # Mock only the SDK boundary.
    service = operator_portal.runtime.bridge.service  # The real session service under test.
    started: list[str] = []  # Every worker that the service started, by login name.

    def counting_factory(identifier: str, email: str, directory: Path) -> SyntheticLicensingWorker:
        """Record the login name, then build the synthetic worker."""
        started.append(email)  # Evidence that a worker was started for this login
        return SyntheticLicensingWorker(identifier, email, Path(directory))  # Synthetic worker only

    monkeypatch.setattr(service, "_worker_factory", counting_factory)  # Count each worker the service starts
    page.goto(operator_portal.url + "/operator/sign-in")  # Open the sign-in page with no session
    page.get_by_test_id("operator-email").fill(FIRST_EMAIL)  # The first account
    page.get_by_test_id("operator-password").fill("synthetic-password")  # Synthetic secret only
    page.get_by_test_id("operator-cloud").select_option("api.mist.com")  # A catalog host
    page.get_by_test_id("operator-sign-in-submit").click()  # First sign-in succeeds
    expect(page.get_by_test_id("operator-account-panel")).to_have_attribute("data-state", "signed_in")  # Live session
    assert started == [FIRST_EMAIL]  # Exactly one worker so far

    operator_portal.use(signed_out_account())  # The stale tab renders the form, although the cookie is live
    page.goto(operator_portal.url + "/operator/sign-in")  # Reload the stale form
    expect(page.get_by_test_id("operator-sign-in-form")).to_be_visible()  # The form is shown
    page.get_by_test_id("operator-email").fill(SECOND_EMAIL)  # A different account
    page.get_by_test_id("operator-password").fill("synthetic-password")  # Synthetic secret only
    page.get_by_test_id("operator-cloud").select_option("api.mist.com")  # A catalog host
    page.get_by_test_id("operator-sign-in-submit").click()  # Second sign-in from the same browser
    expect(page.get_by_test_id("operator-sentence")).to_have_text(EXACT_SENTENCE)  # Exact fixed sentence
    expect(page.get_by_test_id("operator-password")).to_have_value("")  # The secret is cleared
    assert started == [FIRST_EMAIL]  # No second worker was started

    status = page.request.get(operator_portal.url + "/api/license-comparison/organizations").status
    assert status == 200  # The first session still reads its organizations
