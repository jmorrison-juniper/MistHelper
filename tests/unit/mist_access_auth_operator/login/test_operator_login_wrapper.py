"""Operator login wrapper tests with real mistapi code and mocked HTTP. No test reaches Mist.

Covers password and MFA failures, environment-token precedence, and the rule that a
failed login never returns raw Mist response data. The last test runs the login in a
child process, so the parent sees only the reason code and the console is isolated.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess  # nosec B404 - The test runs the current interpreter with a fixed argument list.
import sys
from pathlib import Path
from typing import Any

import pytest
from mistapi import APISession
from mistapi import __api_session as sdk_session_module

from src.mist.access.auth.operator.login.sdk_login import (
    REASON_AUTHENTICATED,
    REASON_CODE_ACCEPTED,
    REASON_CODE_NOT_CONFIRMED,
    REASON_CREDENTIALS_MISSING,
    REASON_MFA_REQUIRED,
    REASON_NOT_VERIFIED,
    REASON_WORKER_UNAVAILABLE,
    complete_second_factor,
    login_operator_session,
)
from tests.unit.mist_access_auth_operator.worker.fake_mist_http import FakeHttpResponse, FakeHttpSession, block_network

REPO_ROOT = Path(__file__).resolve().parents[4]  # Repository root, so the child process can import src and tests
RAW_MARKER = "RAW-MIST-BODY-MARKER-7f3a"  # Synthetic text that must never reach the parent-visible result
SYNTHETIC_EMAIL = "operator-synthetic@example.com"  # Synthetic login, not a real account
SYNTHETIC_PASSWORD = "synthetic-password-not-real"  # Synthetic secret, not a real credential


def _make_session(
    monkeypatch: pytest.MonkeyPatch, routes: dict[str, FakeHttpResponse]
) -> tuple[APISession, FakeHttpSession]:
    """Create an SDK session whose HTTP goes to the fake, with no environment token."""
    monkeypatch.delenv("MIST_APITOKEN", raising=False)  # Start without a shared token
    monkeypatch.delenv("MIST_API_TOKEN", raising=False)  # Same for the alternate name
    fake = FakeHttpSession(routes)  # One fake per test
    session = APISession(host="api.mist.com", show_cli_notif=False)  # No request is sent at construction
    monkeypatch.setattr(session, "_new_session", lambda: fake)  # The login builds its client through this hook
    return session, fake  # Caller drives the login


def _refuse_prompts(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Make every SDK prompt fail the test, and return the record of prompts."""
    prompts: list[str] = []  # Each prompt the SDK tried to show

    def refuse(prompt: str = "") -> str:
        """Record the prompt and fail, so a test cannot wait on stdin."""
        prompts.append(prompt)  # Keep the evidence
        raise AssertionError(f"SDK prompted: {prompt!r}")  # Fail the test

    monkeypatch.setattr("builtins.input", refuse)  # Block input()
    monkeypatch.setattr(sdk_session_module, "getpass", refuse)  # Block getpass()
    return prompts  # Caller can assert on it


def test_password_login_is_authenticated(monkeypatch: pytest.MonkeyPatch) -> None:
    """A correct password with no MFA challenge returns the authenticated reason."""
    _refuse_prompts(monkeypatch)  # No prompt is allowed
    session, _ = _make_session(
        monkeypatch,
        {
            "/api/v1/login": FakeHttpResponse(200, {}),  # Password accepted
            "/api/v1/self": FakeHttpResponse(200, {"id": "u1", "two_factor_required": False}),  # No MFA
        },
    )
    outcome = login_operator_session(session, SYNTHETIC_EMAIL, SYNTHETIC_PASSWORD)  # Password path
    assert outcome.authenticated is True and outcome.reason == REASON_AUTHENTICATED  # Login accepted


def test_unconfirmed_password_refusal_returns_fixed_reason_without_mist_detail(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The SDK discards the status, so the wrapper does not claim that the password is wrong."""
    _refuse_prompts(monkeypatch)  # No prompt is allowed
    caplog.set_level(logging.INFO, logger="src.mist.access.auth.operator.login.sdk_login")
    session, fake = _make_session(
        monkeypatch,
        {"/api/v1/login": FakeHttpResponse(401, {"detail": RAW_MARKER})},  # Mist echoes detail text
    )
    outcome = login_operator_session(session, SYNTHETIC_EMAIL, "wrong-synthetic")  # Bad password
    assert outcome.authenticated is False and outcome.reason == REASON_WORKER_UNAVAILABLE  # Unconfirmed refusal
    assert RAW_MARKER not in repr(outcome)  # Raw detail never leaves the wrapper
    assert fake.calls == [("POST", "/api/v1/login")]  # No self request after a rejected password
    records = [record for record in caplog.records if record.name.endswith(".sdk_login")]
    assert (records[-1].msg, records[-1].args) == (
        "Operator login did not authenticate with reason %s",
        (REASON_WORKER_UNAVAILABLE,),
    )
    assert all(RAW_MARKER not in record.getMessage() for record in records)


@pytest.mark.parametrize("status", [429, 500, 503])
def test_password_service_failures_are_not_reported_as_wrong_password(
    monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    """The SDK discards the status, so service failures must not blame the password."""
    _refuse_prompts(monkeypatch)  # A web login must not wait on a terminal
    session, fake = _make_session(
        monkeypatch, {"/api/v1/login": FakeHttpResponse(status, {"detail": RAW_MARKER})}
    )  # Use a synthetic response with no network
    outcome = login_operator_session(session, SYNTHETIC_EMAIL, SYNTHETIC_PASSWORD)  # Exercise the SDK path
    assert outcome.reason == REASON_WORKER_UNAVAILABLE and outcome.authenticated is False  # Do not blame credentials
    assert RAW_MARKER not in repr(outcome) and len(fake.calls) == 1  # Do not expose the upstream body


def test_mfa_account_without_code_returns_mfa_required(monkeypatch: pytest.MonkeyPatch) -> None:
    """An MFA account with no code gives mfa_required, and the raw self body is dropped."""
    _refuse_prompts(monkeypatch)  # No prompt is allowed
    body = {"id": "u1", "two_factor_required": True, "two_factor_passed": False, "note": RAW_MARKER}
    session, _ = _make_session(
        monkeypatch,
        {
            "/api/v1/login": FakeHttpResponse(200, {}),  # Password accepted
            "/api/v1/self": FakeHttpResponse(200, body),  # The MFA challenge is still open
        },
    )
    outcome = login_operator_session(session, SYNTHETIC_EMAIL, SYNTHETIC_PASSWORD)  # No code passed
    assert outcome.authenticated is False and outcome.reason == REASON_MFA_REQUIRED  # Fixed reason
    assert RAW_MARKER not in repr(outcome)  # The self body never leaves the wrapper


def test_an_unverified_code_answer_returns_code_not_confirmed(monkeypatch: pytest.MonkeyPatch) -> None:
    """A 401 from the code step is unconfirmed, so it is never reported as a rejected or wrong code."""
    _refuse_prompts(monkeypatch)  # No prompt is allowed
    session, fake = _make_session(
        monkeypatch,
        {
            "/api/v1/login": FakeHttpResponse(200, {}),  # Password accepted
            "/api/v1/self": FakeHttpResponse(
                200, {"id": "u1", "two_factor_required": True, "two_factor_passed": False}
            ),
            "/api/v1/login/two_factor": FakeHttpResponse(401, {"detail": RAW_MARKER}),  # Status not yet verified
        },
    )
    assert login_operator_session(session, SYNTHETIC_EMAIL, SYNTHETIC_PASSWORD).reason == REASON_MFA_REQUIRED
    reason = complete_second_factor(session, "000000")  # The code step on the open challenge
    assert reason == REASON_CODE_NOT_CONFIRMED  # Unconfirmed 401, so the code is not blamed and the challenge stays
    assert RAW_MARKER not in reason  # The detail never leaves the wrapper
    assert fake.calls[-1] == (
        "POST",
        "/api/v1/login/two_factor",
    )  # The code answer was the last request, no identity read


def test_correct_mfa_code_answer_is_code_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    """A 200 from the code step is accepted for the identity check, and no password is posted again."""
    _refuse_prompts(monkeypatch)  # No prompt is allowed
    session, fake = _make_session(
        monkeypatch,
        {
            "/api/v1/login": FakeHttpResponse(200, {}),  # Password accepted
            "/api/v1/self": FakeHttpResponse(
                200, {"id": "u1", "two_factor_required": True, "two_factor_passed": False}
            ),
            "/api/v1/login/two_factor": FakeHttpResponse(200, {}),  # Code accepted
        },
    )
    assert login_operator_session(session, SYNTHETIC_EMAIL, SYNTHETIC_PASSWORD).reason == REASON_MFA_REQUIRED
    assert complete_second_factor(session, "123456") == REASON_CODE_ACCEPTED  # Identity check still follows
    assert fake.calls.count(("POST", "/api/v1/login")) == 1  # The password was never sent again


@pytest.mark.parametrize(
    ("email", "password"), [("", SYNTHETIC_PASSWORD), ("   ", SYNTHETIC_PASSWORD), (SYNTHETIC_EMAIL, "")]
)
def test_blank_credentials_make_no_mist_call(monkeypatch: pytest.MonkeyPatch, email: str, password: str) -> None:
    """A blank email or password is refused before any request or prompt."""
    prompts = _refuse_prompts(monkeypatch)  # No prompt is allowed
    session, fake = _make_session(monkeypatch, {})  # Any request would fail the fake
    outcome = login_operator_session(session, email, password)  # Blank input
    assert outcome.reason == REASON_CREDENTIALS_MISSING and outcome.authenticated is False  # Refused
    assert fake.calls == [] and prompts == []  # No request and no prompt


def _env_token_session(monkeypatch: pytest.MonkeyPatch) -> APISession:
    """Build a session that loads MIST_APITOKEN, with the Mist validation call replaced by a stub."""
    monkeypatch.setenv("MIST_APITOKEN", "synthetic-env-token")  # Shared token in the environment
    monkeypatch.setattr(APISession, "_check_api_tokens", lambda self, tokens: list(tokens))  # No Mist validation call
    return APISession(host="api.mist.com", show_cli_notif=False)  # The constructor loads the token


def test_environment_token_selects_the_token_branch_without_the_wrapper(monkeypatch: pytest.MonkeyPatch) -> None:
    """An inherited MIST_APITOKEN makes login_with_return skip the password POST. This is the trap."""
    _refuse_prompts(monkeypatch)  # No prompt is allowed
    session = _env_token_session(monkeypatch)  # Constructor loads the token through the stubbed validation
    assert session._apitoken == ["synthetic-env-token"]  # Evidence that the SDK holds the environment token
    fake = FakeHttpSession({"/api/v1/self": FakeHttpResponse(200, {"id": "u1", "two_factor_required": False})})
    monkeypatch.setattr(session, "_new_session", lambda: fake)  # Route the call to the fake
    session.login_with_return(email=SYNTHETIC_EMAIL, password=SYNTHETIC_PASSWORD)  # Raw SDK call
    assert fake.calls == [("GET", "/api/v1/self")]  # Password was ignored: no login POST


def test_wrapper_clears_environment_token_before_password_login(monkeypatch: pytest.MonkeyPatch) -> None:
    """The wrapper resets the inherited token, so the password POST runs for this operator."""
    _refuse_prompts(monkeypatch)  # No prompt is allowed
    session = _env_token_session(monkeypatch)  # Constructor loads the token through the stubbed validation
    fake = FakeHttpSession(
        {
            "/api/v1/login": FakeHttpResponse(200, {}),  # Password accepted
            "/api/v1/self": FakeHttpResponse(200, {"id": "u1", "two_factor_required": False}),  # No MFA
        }
    )
    monkeypatch.setattr(session, "_new_session", lambda: fake)  # Route the call to the fake
    outcome = login_operator_session(session, SYNTHETIC_EMAIL, SYNTHETIC_PASSWORD)  # Wrapper path
    assert outcome.authenticated is True  # Login accepted
    assert fake.calls[0] == ("POST", "/api/v1/login")  # The password POST ran, not the token branch
    assert session._apitoken == []  # The inherited token was cleared


def test_unreadable_self_response_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """A 200 self response that is not an object is not verified."""
    _refuse_prompts(monkeypatch)  # No prompt is allowed
    session, _ = _make_session(
        monkeypatch,
        {
            "/api/v1/login": FakeHttpResponse(200, {}),  # Password accepted
            "/api/v1/self": FakeHttpResponse(200, [RAW_MARKER]),  # A list is not an identity
        },
    )
    outcome = login_operator_session(session, SYNTHETIC_EMAIL, SYNTHETIC_PASSWORD)  # Bad self body
    assert outcome.authenticated is False and outcome.reason == REASON_NOT_VERIFIED  # Fails closed
    assert RAW_MARKER not in repr(outcome)  # The body never leaves the wrapper


CHILD_SCRIPT = """
import json, sys
from tests.unit.mist_access_auth_operator.worker.fake_mist_http import (
    FakeHttpResponse, FakeHttpSession, install_network_block,
)
install_network_block()  # Any socket use in the child fails at once
from mistapi import APISession
from src.mist.access.auth.operator.login.sdk_login import login_operator_session

payload = json.loads(sys.stdin.read())  # Synthetic inputs arrive on stdin, not on the command line
routes = {path: FakeHttpResponse(status, body) for path, (status, body) in payload["routes"].items()}
fake = FakeHttpSession(routes)
session = APISession(host="api.mist.com", show_cli_notif=False)
session._new_session = lambda: fake
outcome = login_operator_session(session, payload["email"], payload["password"])
print("RESULT " + json.dumps({"authenticated": outcome.authenticated, "reason": outcome.reason}), flush=True)
# The script ends here. The interpreter exits, and the in-memory HTTP session ends with it.
"""


def _run_child(payload: dict[str, Any]) -> subprocess.CompletedProcess[str]:
    """Run the login in a child interpreter and return its streams."""
    environment = {key: value for key, value in os.environ.items() if not key.startswith("MIST_")}  # Drop shared tokens
    environment["PYTHONPATH"] = str(REPO_ROOT)  # Let the child import src and tests
    return subprocess.run(  # Fixed argument list, the child receives only the synthetic payload on stdin
        [sys.executable, "-c", CHILD_SCRIPT],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
        env=environment,
        timeout=60,
        check=False,
    )


def test_network_guard_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any socket use in a mocked test raises, so an unmocked request cannot pass silently."""
    import socket  # Local import keeps the guard check self-contained

    block_network(monkeypatch)  # Re-apply the guard so this test proves the mechanism itself
    with pytest.raises(AssertionError, match="Unexpected network access"):  # The guard must raise
        socket.create_connection(("api.mist.com", 443), timeout=1)  # A real connection attempt is refused


def test_child_exits_after_returning_the_result() -> None:
    """The child prints one result and exits, so no authenticated session outlives the call."""
    payload = {
        "email": SYNTHETIC_EMAIL,
        "password": SYNTHETIC_PASSWORD,
        "routes": {
            "/api/v1/login": [200, {}],  # Password accepted inside the child
            "/api/v1/self": [200, {"id": "u1", "two_factor_required": False}],  # No MFA
        },
    }
    completed = _run_child(payload)  # subprocess.run returns only after the child interpreter exits
    assert completed.returncode == 0, completed.stderr  # The child ended normally
    result_lines = [line for line in completed.stdout.splitlines() if line.startswith("RESULT ")]
    assert result_lines == ['RESULT {"authenticated": true, "reason": "authenticated"}']  # One result, no session data

    """The parent sees the reason code. The child console may show Mist detail, but never the result."""
    payload = {
        "email": SYNTHETIC_EMAIL,
        "password": "wrong-synthetic",
        "routes": {"/api/v1/login": [401, {"detail": RAW_MARKER}]},
    }
    completed = _run_child(payload)  # Run the failed login in isolation
    result_lines = [
        line for line in completed.stdout.splitlines() if line.startswith("RESULT ")
    ]  # Only the result line
    assert len(result_lines) == 1, completed.stdout + completed.stderr  # Exactly one result
    result = json.loads(result_lines[0][len("RESULT ") :])  # Parse the fixed fields
    assert result == {"authenticated": False, "reason": REASON_WORKER_UNAVAILABLE}  # Fixed reason only
    assert RAW_MARKER not in result_lines[0]  # The parent-visible result holds no Mist text
    assert RAW_MARKER in completed.stdout + completed.stderr  # Evidence: the SDK console still prints the detail
