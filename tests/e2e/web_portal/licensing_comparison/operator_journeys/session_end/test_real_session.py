"""Verify the complete browser workflow through real CSRF-protected operator routes."""

from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import expect

from tests.e2e.web_portal.licensing_comparison.operator_journeys.conftest import OperatorPortal
from tests.integration.web_portal.licensing_comparison.access.test_operator_routes import SyntheticLicensingWorker


def test_login_exclusion_export_and_logout(
    page: Any, operator_portal: OperatorPortal, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep the real browser session, services, and writers while mocking only the SDK boundary."""
    operator_portal.use(None)
    reads: list[str] = []
    SyntheticLicensingWorker.configure(monkeypatch, reads)
    service = operator_portal.runtime.bridge.service
    monkeypatch.setattr(
        service,
        "_worker_factory",
        lambda identifier, email, directory: SyntheticLicensingWorker(identifier, email, Path(directory)),
    )
    page.goto(operator_portal.url + "/operator/sign-in")
    expect(page.get_by_text("The portal detects MSP access from your account.")).to_be_visible()
    page.get_by_test_id("operator-email").fill("first@example.invalid")
    page.get_by_test_id("operator-password").fill("synthetic-password")
    page.get_by_test_id("operator-cloud").select_option("api.mist.com")
    page.get_by_test_id("operator-sign-in-submit").click()
    expect(page.get_by_test_id("operator-account-panel")).to_have_attribute("data-state", "signed_in")
    expect(page.get_by_test_id("history-org-checkbox")).to_have_count(2)
    page.get_by_test_id("history-org-checkbox").nth(1).uncheck()
    page.get_by_test_id("history-export-button").click()
    expect(page.get_by_test_id("history-download-link")).to_have_count(3, timeout=15000)
    links = page.get_by_test_id("history-download-link").evaluate_all(
        "(links) => links.map((link) => link.getAttribute('href'))"
    )
    json_url = next(url for url in links if url.endswith(".json"))
    snapshot = page.request.get(operator_portal.url + json_url).json()
    assert [entry["org_id"] for entry in snapshot["organizations"]] == ["00000000-0000-0000-0000-000000000001"]
    assert reads == ["00000000-0000-0000-0000-000000000001"]
    second_tab = page.context.new_page()
    second_tab.goto(operator_portal.url + "/license-history")
    expect(second_tab.get_by_test_id("operator-account-panel")).to_have_attribute("data-state", "signed_in")
    page.get_by_test_id("operator-sign-out").click()
    expect(page).to_have_url(operator_portal.url + "/operator/sign-in")
    expect(page.get_by_test_id("operator-sign-in-form")).to_be_visible()
    assert page.request.get(operator_portal.url + json_url).status == 401
    assert {cookie["name"] for cookie in page.context.cookies()}.isdisjoint({"misthelper_operator"})
    second_tab.reload()
    expect(second_tab.get_by_test_id("operator-account-panel")).to_have_attribute("data-state", "signed_out")
    assert second_tab.request.get(operator_portal.url + json_url).status == 401
    second_tab.close()


def test_login_without_csrf_is_refused(page: Any, operator_portal: OperatorPortal) -> None:
    """The real login endpoint must not bypass the portal's CSRF middleware."""
    operator_portal.use(None)
    response = page.request.post(
        operator_portal.url + "/operator/login",
        form={"email": "first@example.invalid", "password": "synthetic-password", "cloud": "api.mist.com"},
        headers={"Accept": "application/json"},
    )
    assert response.status == 400
    assert response.json()["code"] == "csrf_expired"
    assert {cookie["name"] for cookie in page.context.cookies()}.isdisjoint({"misthelper_operator"})


def test_expired_csrf_shows_the_reload_instruction(page: Any, operator_portal: OperatorPortal) -> None:
    """A real JSON refusal from the middleware must not become an unexplained generic error."""
    operator_portal.use(None)
    page.goto(operator_portal.url + "/operator/sign-in")
    expect(page.get_by_test_id("operator-sign-in-submit")).to_be_enabled()  # The identity handshake finished first
    page.context.clear_cookies()
    page.get_by_test_id("operator-email").fill("first@example.invalid")
    page.get_by_test_id("operator-password").fill("synthetic-password")
    page.get_by_test_id("operator-sign-in-submit").click()
    expect(page.get_by_test_id("operator-sentence")).to_contain_text("The sign-in form expired.")
    assert page.get_by_test_id("operator-password").input_value() == ""
