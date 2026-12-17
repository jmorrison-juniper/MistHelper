"""Verify the mistapi login contract with mocked HTTP. No test reaches Mist.

These tests pin how ``APISession.login_with_return`` behaves for password and
two-factor logins, and which SDK paths can prompt on stdin.
"""

from __future__ import annotations

from typing import Any

import pytest
from mistapi import APISession
from mistapi import __api_session as sdk_session_module


class FakeHttpResponse:
    """Minimal stand-in for a requests response."""

    def __init__(self, status_code: int, body: Any) -> None:
        """Store the status and the JSON body."""
        self.status_code = status_code  # HTTP status returned by the fake
        self._body = body  # JSON body returned by the fake
        self.headers: dict[str, str] = {}  # No pagination link
        self.text = str(body)  # Raw text used by the SDK response parser

    def json(self) -> Any:
        """Return the stored JSON body."""
        return self._body  # Parsed body


class FakeHttpSession:
    """Routes each request to a canned response and records every call."""

    def __init__(self, routes: dict[str, FakeHttpResponse]) -> None:
        """Store the path-to-response map and an empty call log."""
        self.routes = routes  # Canned replies keyed by the URL path
        self.calls: list[tuple[str, str]] = []  # Method and path of each request
        self.headers: dict[str, str] = {}  # Accepted for SDK compatibility
        self.cookies: dict[str, str] = {"csrftoken": "mocked-csrf"}  # CSRF cookie the SDK reads after login
        self.proxies: dict[str, str] = {}  # Accepted for SDK compatibility

    def _reply(self, method: str, url: str) -> FakeHttpResponse:
        """Return the canned reply for a path, or fail on an unexpected path."""
        path = "/" + url.split("/", 3)[-1] if "://" in url else url  # Keep only the path
        self.calls.append((method, path))  # Record the request before answering
        if path not in self.routes:  # Any unplanned request is a test failure
            raise AssertionError(f"Unexpected {method} {path}")  # Fail the test loudly
        return self.routes[path]  # Canned reply

    def post(self, url: str, json: Any = None) -> FakeHttpResponse:  # pylint: disable=redefined-builtin
        """Answer a POST with the canned reply."""
        return self._reply("POST", url)  # Canned reply

    def get(self, url: str) -> FakeHttpResponse:
        """Answer a GET with the canned reply."""
        return self._reply("GET", url)  # Canned reply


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


def test_mfa_code_completes_login(monkeypatch: pytest.MonkeyPatch) -> None:
    """A correct MFA code completes the login when Mist no longer reports the challenge."""
    _no_prompt(monkeypatch)  # Any prompt is a failure
    session, fake = _make_session(
        monkeypatch,
        {
            "/api/v1/login": FakeHttpResponse(200, {}),  # Password accepted
            "/api/v1/login/two_factor": FakeHttpResponse(200, {}),  # Code accepted
            "/api/v1/self": FakeHttpResponse(200, {"id": "u1", "two_factor_required": False}),  # Challenge closed
        },
    )
    result = session.login_with_return(email="op@example.com", password="pw", two_factor="123456")  # Code supplied
    assert result["authenticated"] is True  # MFA login succeeded
    assert ("POST", "/api/v1/login/two_factor") in fake.calls  # The code was sent once


def test_wrong_mfa_code_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """A rejected MFA code stops the login before the self request."""
    _no_prompt(monkeypatch)  # Any prompt is a failure
    session, fake = _make_session(
        monkeypatch,
        {
            "/api/v1/login": FakeHttpResponse(200, {}),  # Password accepted
            "/api/v1/login/two_factor": FakeHttpResponse(401, {"detail": "bad code"}),  # Code rejected
        },
    )
    result = session.login_with_return(email="op@example.com", password="pw", two_factor="000000")  # Wrong code
    assert result == {"authenticated": False, "error": "2FA authentication failed"}  # Stated reason
    assert ("GET", "/api/v1/self") not in fake.calls  # No self request after a rejected code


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
