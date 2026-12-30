"""Operator sign-in page: no discovery while signed out, and the MFA round clears each secret."""

import json
from typing import Any

import pytest
from playwright.sync_api import expect

from tests.e2e.web_portal.licensing_comparison.operator_journeys.conftest import (
    TEST_EMAIL,
    OperatorPortal,
    signed_in_account,
    signed_out_account,
)

PASSWORD = "synthetic-password-for-test"  # A fake secret that the test looks for in the DOM and the URL.
CODE = "123456"  # A fake second-factor code.
DISCOVERY_BODY = {
    "organizations": [{"org_id": "org-north", "name": "North", "source": "msp"}],
    "errors": [],
}  # One synthetic organization, used only when a signed-in page loads.
SIGNED_IN_DISCOVERY = DISCOVERY_BODY  # The signed-in page loads discovery, so a 401 here would end the session.


@pytest.mark.parametrize("path", ["/operator/sign-in", "/license-history", "/license-comparison"])
@pytest.mark.parametrize("width", [390, 1440])
def test_cloud_selector_aligns_with_sign_in_fields(
    page: Any, operator_portal: OperatorPortal, path: str, width: int
) -> None:
    """Keep the cloud selector aligned with the other fields on every sign-in view."""
    operator_portal.use(signed_out_account())
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(operator_portal.url + path)
    expect(page.get_by_test_id("operator-two-factor")).to_be_hidden()
    email = page.get_by_test_id("operator-email").bounding_box()
    cloud = page.get_by_test_id("operator-cloud").bounding_box()
    label = page.locator('label[for="operator-cloud"]').bounding_box()
    assert email is not None and cloud is not None and label is not None
    assert abs(email["x"] - cloud["x"]) <= 1
    assert abs(email["width"] - cloud["width"]) <= 1
    assert label["y"] + label["height"] <= cloud["y"]


def test_signed_out_page_shows_form_and_makes_no_discovery_call(page: Any, operator_portal: OperatorPortal) -> None:
    """A signed-out operator sees the form, and the page never asks Mist for organizations."""
    operator_portal.use(signed_out_account())  # No session on the page.
    discovery_urls: list[str] = []  # Every discovery request the page sends.
    page.route(
        "**/api/license-comparison/organizations",
        lambda route: (discovery_urls.append(route.request.url), route.fulfill(json=DISCOVERY_BODY)),
    )  # Record the call and answer it, so a call would show up.
    page.goto(operator_portal.url + "/license-history")  # Open the history page with no session.
    page.wait_for_load_state("networkidle")  # Let every page script finish before the check.
    expect(page.get_by_test_id("operator-sign-in-form")).to_be_visible()  # The real form is offered.
    expect(page.get_by_test_id("history-export-button")).to_be_disabled()  # Export stays off.
    assert discovery_urls == []  # No discovery call left the page.
    expect(page.get_by_test_id("history-org-checkbox")).to_have_count(0)  # No organization row exists.


def test_mfa_round_clears_password_and_code_after_each_reply(page: Any, operator_portal: OperatorPortal) -> None:
    """The code appears only after a challenge and the password is not sent again."""
    operator_portal.use(signed_out_account())  # Start from a signed-out page.
    login_bodies: list[str] = []  # Form bodies that the page posted.
    replies = [
        {"ok": False, "reason": "mfa_required"},  # First reply asks for the second factor.
        {"ok": False, "reason": "code_not_confirmed"},  # Second reply leaves the code unconfirmed.
    ]

    def answer_login(route: Any) -> None:
        """Record the posted body and answer with the next scripted reply."""
        login_bodies.append(route.request.post_data or "")  # Keep the exact body for checks.
        route.fulfill(status=401, json=replies[len(login_bodies) - 1])  # Scripted reply, in order.

    page.route("**/operator/login", answer_login)  # Replace the real sign-in with the script.
    page.goto(operator_portal.url + "/operator/sign-in")  # Open the sign-in page.
    expect(page.get_by_test_id("operator-two-factor")).to_be_hidden()
    page.get_by_test_id("operator-two-factor").evaluate("(element, value) => element.value = value", CODE)
    page.get_by_test_id("operator-email").fill(TEST_EMAIL)  # Fill the email.
    page.get_by_test_id("operator-password").fill(PASSWORD)  # Fill the password.
    page.get_by_test_id("operator-sign-in-submit").click()  # First attempt, no code.
    expect(page.get_by_test_id("operator-sentence")).to_contain_text("second-factor code")  # Sentence S2.
    expect(page.get_by_test_id("operator-password")).to_have_value("")  # Password cleared after the reply.
    expect(page.get_by_test_id("operator-password")).to_be_hidden()
    expect(page.get_by_test_id("operator-two-factor")).to_be_visible()
    expect(page.get_by_test_id("operator-two-factor")).to_have_value("")  # Code also clear.
    page.get_by_test_id("operator-password").evaluate("(element, value) => element.value = value", PASSWORD)
    page.get_by_test_id("operator-two-factor").fill(CODE)  # The operator enters the current code.
    page.get_by_test_id("operator-sign-in-submit").click()  # Second attempt with the code.
    expect(page.get_by_test_id("operator-sentence")).to_contain_text("could not be confirmed")
    expect(page.get_by_test_id("operator-password")).to_have_value("")  # Cleared again.
    expect(page.get_by_test_id("operator-two-factor")).to_have_value("")  # The code is cleared as well.
    assert "two_factor" not in login_bodies[0]  # The first attempt carried no code.
    assert f"two_factor={CODE}" in login_bodies[1]  # The second attempt carried the typed code in the body.
    assert PASSWORD not in login_bodies[1]  # The challenge never sends the password again.
    assert PASSWORD not in page.url  # No secret reaches the address bar.
    assert PASSWORD not in page.content()  # No secret stays in the page after the replies.
    assert CODE not in page.content()  # The code does not stay in the page either.


def test_failed_login_shows_fixed_sentence_and_no_server_text(page: Any, operator_portal: OperatorPortal) -> None:
    """An unknown server reason shows the generic sentence, and the server text never renders."""
    operator_portal.use(signed_out_account())  # Start from a signed-out page.
    page.route(
        "**/operator/login",
        lambda route: route.fulfill(
            status=500,
            content_type="application/json",
            body=json.dumps({"ok": False, "reason": "<img src=x onerror=alert(1)>"}),
        ),
    )  # The server returns markup in the reason, which must never render.
    page.goto(operator_portal.url + "/operator/sign-in")  # Open the sign-in page.
    page.get_by_test_id("operator-email").fill(TEST_EMAIL)  # Fill the email.
    page.get_by_test_id("operator-password").fill(PASSWORD)  # Fill the password.
    page.get_by_test_id("operator-sign-in-submit").click()  # Submit the form.
    expect(page.get_by_test_id("operator-sentence")).to_contain_text("could not be completed")  # Generic sentence.
    assert page.locator("#operator-sentence img").count() == 0  # The markup never becomes an element.
    expect(page.get_by_test_id("operator-password")).to_have_value("")  # The password is cleared.


def test_mfa_service_failure_does_not_claim_a_wrong_code(page: Any, operator_portal: OperatorPortal) -> None:
    """A service failure gives no unsupported diagnosis of the submitted code."""
    operator_portal.use(signed_out_account())
    replies = iter([(401, "mfa_required"), (503, "worker_unavailable")])

    def answer_login(route: Any) -> None:
        """Return the next synthetic sign-in outcome."""
        status, reason = next(replies)
        route.fulfill(status=status, json={"ok": False, "reason": reason})

    page.route("**/operator/login", answer_login)
    page.goto(operator_portal.url + "/operator/sign-in")
    page.get_by_test_id("operator-email").fill(TEST_EMAIL)
    page.get_by_test_id("operator-password").fill(PASSWORD)
    page.get_by_test_id("operator-sign-in-submit").click()
    page.get_by_test_id("operator-two-factor").fill(CODE)
    page.get_by_test_id("operator-sign-in-submit").click()
    expect(page.get_by_test_id("operator-sentence")).to_contain_text("Sign-in is not available")
    expect(page.get_by_test_id("operator-sentence")).not_to_contain_text("wrong")
    expect(page.get_by_test_id("operator-two-factor")).to_be_hidden()
    expect(page.get_by_test_id("operator-password")).to_be_visible()
    assert page.get_by_test_id("operator-two-factor").input_value() == ""


def test_busy_code_attempt_keeps_the_challenge(page: Any, operator_portal: OperatorPortal) -> None:
    """A concurrent attempt does not discard the original challenge."""
    operator_portal.use(signed_out_account())
    replies = iter([(401, "mfa_required"), (409, "busy")])

    def answer_login(route: Any) -> None:
        """Return the next synthetic sign-in outcome."""
        status, reason = next(replies)
        route.fulfill(status=status, json={"ok": False, "reason": reason})

    page.route("**/operator/login", answer_login)
    page.goto(operator_portal.url + "/operator/sign-in")
    page.get_by_test_id("operator-email").fill(TEST_EMAIL)
    page.get_by_test_id("operator-password").fill(PASSWORD)
    page.get_by_test_id("operator-sign-in-submit").click()
    page.get_by_test_id("operator-two-factor").fill(CODE)
    page.get_by_test_id("operator-sign-in-submit").click()
    expect(page.get_by_test_id("operator-sentence")).to_contain_text("Sign-in is not available")
    expect(page.get_by_test_id("operator-two-factor")).to_be_visible()
    expect(page.get_by_test_id("operator-password")).to_be_hidden()
    assert page.get_by_test_id("operator-account-panel").get_attribute("data-state") == "mfa_pending"


def test_sign_in_worker_limit_shows_its_fixed_sentence(page: Any, operator_portal: OperatorPortal) -> None:
    """A capacity refusal shows its own fixed sentence, not the generic one, and clears the password."""
    operator_portal.use(signed_out_account())  # Start from a signed-out page.
    page.route(
        "**/operator/login",
        lambda route: route.fulfill(status=503, json={"ok": False, "reason": "worker_limit_exceeded"}),
    )  # The server refuses for capacity, before any Mist call.
    page.goto(operator_portal.url + "/operator/sign-in")  # Open the sign-in page.
    page.get_by_test_id("operator-email").fill(TEST_EMAIL)  # Fill the email.
    page.get_by_test_id("operator-password").fill(PASSWORD)  # Fill the password.
    page.get_by_test_id("operator-sign-in-submit").click()  # Submit the form.
    expect(page.get_by_test_id("operator-sentence")).to_contain_text("Too many operator sessions")  # Fixed text
    expect(page.get_by_test_id("operator-sentence")).not_to_contain_text("could not be completed")  # Not generic
    assert page.get_by_test_id("operator-password").input_value() == ""


def test_sign_in_cleanup_failure_shows_its_fixed_sentence(page: Any, operator_portal: OperatorPortal) -> None:
    """A cleanup refusal from sign-in shows its fixed sentence and leaves the page signed out."""
    operator_portal.use(signed_out_account())  # Start from a signed-out page.
    page.route(
        "**/operator/login",
        lambda route: route.fulfill(status=500, json={"ok": False, "reason": "cleanup_failed"}),
    )  # The server could not release an earlier attempt, so no session exists.
    page.goto(operator_portal.url + "/operator/sign-in")  # Open the sign-in page.
    page.get_by_test_id("operator-email").fill(TEST_EMAIL)  # Fill the email.
    page.get_by_test_id("operator-password").fill(PASSWORD)  # Fill the password.
    page.get_by_test_id("operator-sign-in-submit").click()  # Submit the form.
    expect(page.get_by_test_id("operator-sentence")).to_contain_text("could not finish cleaning up")  # Fixed text
    expect(page.get_by_test_id("operator-account-panel")).to_have_attribute("data-state", "signed_out")  # No session
    expect(page.get_by_test_id("operator-sign-in-form")).to_be_visible()  # The form is offered again
    assert page.get_by_test_id("operator-password").input_value() == ""


def test_logout_cleanup_failure_does_not_leave_the_page_signed_in(page: Any, operator_portal: OperatorPortal) -> None:
    """When the server clears the cookie but cleanup fails, the page shows signed out and says why."""
    operator_portal.use(signed_in_account())  # A live operator session on the page.
    page.route("**/api/license-comparison/organizations", lambda route: route.fulfill(json=SIGNED_IN_DISCOVERY))
    page.route(
        "**/operator/logout",
        lambda route: route.fulfill(status=500, json={"ok": False, "reason": "cleanup_failed"}),
    )  # The backend cleared the browser cookie but reported an incomplete release.
    page.goto(operator_portal.url + "/license-history")  # Open the history page while signed in.
    expect(page.get_by_test_id("operator-account-panel")).to_have_attribute("data-state", "signed_in")  # Precondition
    page.get_by_test_id("operator-sign-out").click()  # Sign out.
    expect(page.get_by_test_id("operator-account-panel")).to_have_attribute("data-state", "signed_out")  # Not signed in
    expect(page.get_by_test_id("operator-sign-in-form")).to_be_visible()  # The form is offered again
    expect(page.get_by_test_id("operator-sentence")).to_contain_text("could not finish cleaning up")  # Fixed text
    expect(page.get_by_test_id("history-export-button")).to_be_disabled()  # No Mist-backed export while signed out
    assert page.url == operator_portal.url + "/license-history"  # The page did not navigate away silently


def test_unknown_logout_reply_keeps_the_session_state_and_shows_generic_text(
    page: Any, operator_portal: OperatorPortal
) -> None:
    """An unknown logout reply never shows server text, and the page does not claim the session ended."""
    operator_portal.use(signed_in_account())  # A live operator session on the page.
    page.route("**/api/license-comparison/organizations", lambda route: route.fulfill(json=SIGNED_IN_DISCOVERY))
    page.route(
        "**/operator/logout",
        lambda route: route.fulfill(
            status=500,
            content_type="application/json",
            body=json.dumps({"ok": False, "reason": "<b>internal stack detail</b>"}),
        ),
    )  # Markup in the reason, which must never render.
    page.goto(operator_portal.url + "/license-history")  # Open the history page while signed in.
    page.get_by_test_id("operator-sign-out").click()  # Sign out, which the server did not confirm.
    expect(page.get_by_test_id("operator-sentence")).to_contain_text("could not be completed")  # Generic text
    expect(page.get_by_test_id("operator-account-panel")).to_have_attribute("data-state", "signed_in")  # Unchanged
    assert page.locator("#operator-sentence b").count() == 0  # The markup never becomes an element
    assert "internal stack detail" not in page.content()  # Raw backend detail never reaches the page
    expect(page.get_by_test_id("operator-sign-out")).to_be_enabled()  # The operator can try again
