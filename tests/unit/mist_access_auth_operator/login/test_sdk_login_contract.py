"""Verify the mistapi login contract with mocked HTTP. No test reaches Mist.

These tests pin how ``APISession.login_with_return`` behaves for password and
two-factor logins, and which SDK paths can prompt on stdin.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from mistapi import APISession
from mistapi import __api_session as sdk_session_module

from src.mist.access.auth.operator.login.sdk_login import (
    classify_second_factor_response,
    complete_second_factor,
    login_operator_session,
)
from tests.unit.mist_access_auth_operator.worker.fake_mist_http import FakeHttpResponse, FakeHttpSession


def _make_session(
    monkeypatch: pytest.MonkeyPatch, routes: dict[str, FakeHttpResponse]
) -> tuple[APISession, FakeHttpSession]:
    """Create an APISession whose every HTTP request goes to the fake."""
    monkeypatch.delenv("MIST_APITOKEN", raising=False)  # An env token would take the token branch
    monkeypatch.delenv("MIST_API_TOKEN", raising=False)  # Same for the alternate name
    fake = FakeHttpSession(routes)  # One fake per test
    session = APISession(host="api.mist.com", show_cli_notif=False)  # No live request is sent here
    monkeypatch.setattr(session, "_new_session", lambda: fake)  # login_with_return builds a new session
    return session, fake  # Caller drives the login


def _no_prompt(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Make every SDK prompt fail the test, and return the record of prompts."""
    prompts: list[str] = []  # Each prompt the SDK tried to show

    def refuse(prompt: str = "") -> str:
        """Record the prompt and fail, so a test cannot wait on stdin."""
        prompts.append(prompt)  # Keep the evidence
        raise AssertionError(f"SDK prompted: {prompt!r}")  # Fail the test

    monkeypatch.setattr("builtins.input", refuse)  # Block input()
    monkeypatch.setattr(sdk_session_module, "getpass", refuse)  # Block getpass()
    return prompts  # Caller can assert on it


def test_a_refused_login_logs_a_fixed_label_and_never_the_sdk_error(caplog: pytest.LogCaptureFixture) -> None:
    """An SDK error that repeats the password stays out of the log, and the log names only the fixed reason."""
    caplog.set_level(logging.DEBUG)  # Capture every line that the login module logs

    class RejectingSession:
        """A stand-in session whose refusal repeats the password in its error text."""

        def login_with_return(self, email: str, password: str) -> dict[str, str]:
            """Refuse the login, and echo the password and the email in the error text, as an unsafe SDK could."""
            return {"authenticated": False, "error": f"denied {password} for {email}"}  # Unsafe text from the SDK

    outcome = login_operator_session(RejectingSession(), "op@example.com", "synthetic-secret")  # Password step only
    logs = " ".join(record.getMessage() for record in caplog.records)  # Everything the module logged
    assert outcome.reason == "worker_unavailable"  # Non-empty SDK error text is an unconfirmed upstream state
    assert "synthetic-secret" not in logs and "op@example.com" not in logs  # Neither value reaches the log
    assert "did not authenticate with reason worker_unavailable" in logs  # The fixed label is logged


def test_password_login_without_mfa_is_authenticated(monkeypatch: pytest.MonkeyPatch) -> None:
    """A password login with no MFA challenge returns authenticated."""
    prompts = _no_prompt(monkeypatch)  # Any prompt is a failure
    session, fake = _make_session(
        monkeypatch,
        {
            "/api/v1/login": FakeHttpResponse(200, {}),  # Password accepted
            "/api/v1/self": FakeHttpResponse(200, {"id": "u1", "two_factor_required": False}),  # No MFA
        },
    )
    result = session.login_with_return(email="op@example.com", password="pw")  # Password path
    assert result["authenticated"] is True  # Login succeeded
    assert prompts == []  # Nothing prompted
    assert fake.calls == [("POST", "/api/v1/login"), ("GET", "/api/v1/self")]  # Only the two planned requests


def test_mfa_account_without_code_is_not_authenticated(monkeypatch: pytest.MonkeyPatch) -> None:
    """An account that needs MFA is refused when no code is supplied, and the body is returned."""
    _no_prompt(monkeypatch)  # Any prompt is a failure
    session, _ = _make_session(
        monkeypatch,
        {
            "/api/v1/login": FakeHttpResponse(200, {}),  # Password accepted
            "/api/v1/self": FakeHttpResponse(
                200, {"id": "u1", "two_factor_required": True, "two_factor_passed": False}
            ),
        },
    )
    result = session.login_with_return(email="op@example.com", password="pw")  # No two_factor argument
    assert result["authenticated"] is False  # Fail closed without a code
    assert result["error"]["two_factor_required"] is True  # The raw self body is handed back as the error


def test_mfa_code_is_posted_on_the_same_session_and_the_password_is_not_sent_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The code step uses the public twoFactor method, and the password is posted only once."""
    _no_prompt(monkeypatch)  # Any prompt is a failure
    session, fake = _make_session(
        monkeypatch,
        {
            "/api/v1/login": FakeHttpResponse(200, {}),  # Password accepted
            "/api/v1/self": FakeHttpResponse(
                200, {"id": "u1", "two_factor_required": True, "two_factor_passed": False}
            ),
            "/api/v1/login/two_factor": FakeHttpResponse(200, {}),  # Code accepted by Mist
        },
    )
    login = login_operator_session(session, "op@example.com", "pw")  # Password step opens the challenge
    assert login.reason == "mfa_required"  # The challenge is open on this session object
    reason = complete_second_factor(session, "123456")  # Code step on the same session
    assert reason == "code_accepted"  # Mist answered 200, identity verification still follows
    assert fake.calls.count(("POST", "/api/v1/login")) == 1  # The password was posted exactly once
    assert fake.calls[-1] == ("POST", "/api/v1/login/two_factor")  # The code was the last request


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (200, "code_accepted"),  # Accepted, then verified by the identity check
        (429, "rate_limited"),  # Throttled, which is never a wrong code
        (400, "worker_unavailable"),  # Unverified status, so it is not called a wrong code
        (401, "code_not_confirmed"),  # Unconfirmed: a wrong code or no login, so the code is not blamed
        (403, "worker_unavailable"),  # Unverified status, so it is not called a wrong code
        (500, "worker_unavailable"),  # Upstream failure
        (503, "worker_unavailable"),  # Upstream failure
    ],
)
def test_second_factor_status_is_classified_without_guessing_a_wrong_code(
    monkeypatch: pytest.MonkeyPatch, status: int, expected: str
) -> None:
    """Only HTTP 401 keeps the challenge as code_not_confirmed. Every other unverified status stays unavailable."""
    _no_prompt(monkeypatch)  # Any prompt is a failure
    session, _ = _make_session(
        monkeypatch,
        {
            "/api/v1/login": FakeHttpResponse(200, {}),  # Password accepted
            "/api/v1/self": FakeHttpResponse(
                200, {"id": "u1", "two_factor_required": True, "two_factor_passed": False}
            ),
            "/api/v1/login/two_factor": FakeHttpResponse(status, {"detail": "synthetic"}),  # Status under test
        },
    )
    session._MAX_429_RETRIES = 0  # The portal setting, so a throttle is returned at once and not retried
    login_operator_session(session, "op@example.com", "pw")  # Open the challenge first
    assert complete_second_factor(session, "000000") == expected  # The status decides, never the text


def test_a_missing_answer_from_mist_is_worker_unavailable() -> None:
    """A transport fault or an absent status is unconfirmed, so it is never a wrong code."""
    assert classify_second_factor_response(SimpleNamespace(proxy_error=True, status_code=None)) == (
        "worker_unavailable"
    )  # Proxy fault
    assert classify_second_factor_response(SimpleNamespace(proxy_error=False, status_code=None)) == (
        "worker_unavailable"
    )  # No status at all


def test_wrong_password_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """A rejected password returns the Mist detail and sends no self request."""
    _no_prompt(monkeypatch)  # Any prompt is a failure
    session, fake = _make_session(
        monkeypatch,
        {"/api/v1/login": FakeHttpResponse(401, {"detail": "invalid credentials"})},  # Password rejected
    )
    result = session.login_with_return(email="op@example.com", password="bad")  # Wrong password
    assert result == {"authenticated": False, "error": "invalid credentials"}  # Mist detail returned
    assert fake.calls == [("POST", "/api/v1/login")]  # Stopped after the login


def test_missing_password_does_not_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a password, login_with_return refuses without prompting. The portal still checks first."""
    prompts = _no_prompt(monkeypatch)  # Any prompt is a failure
    session, fake = _make_session(monkeypatch, {})  # No HTTP is expected
    result = session.login_with_return(email="op@example.com", password=None)  # Password omitted
    assert result == {"authenticated": False, "error": "credentials are missing"}  # Refused by the SDK
    assert prompts == [] and fake.calls == []  # No prompt and no request


def test_login_method_prompts_after_failed_self(monkeypatch: pytest.MonkeyPatch) -> None:
    """The login() method calls _getself, which asks on stdin when self fails. The portal must not use it."""
    prompts: list[str] = []  # Each prompt the SDK tried to show

    def record(prompt: str = "") -> str:
        """Record the prompt and answer no, so the SDK ends the retry."""
        prompts.append(prompt)  # Keep the evidence
        return "n"  # Decline the retry

    monkeypatch.setattr("builtins.input", record)  # Block input()
    session, _ = _make_session(monkeypatch, {"/api/v1/self": FakeHttpResponse(401, {"detail": "no"})})  # Self fails
    session.set_api_token("token-value", validate=False)  # Authenticated state without a network check
    session._cloud_uri = "api.mist.com"  # Skip the interactive cloud selection
    with pytest.raises(ValueError):  # The SDK refuses after the prompt is declined
        session.login()  # The method under test
    assert prompts and "new credentials" in prompts[0]  # The SDK asked the operator on stdin
