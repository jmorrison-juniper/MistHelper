"""Exercise the browser route through the session lifecycle with synthetic Mist responses."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest

from src.mist.access.auth.operator.login.login_policy import PENDING_COOKIE_NAME
from src.mist.access.auth.operator.sessions.browser_attempts.identity import cookie_name_for_port
from src.mist.access.auth.operator.sessions.operator_sessions import OperatorSessionService
from src.mist.access.auth.operator.sessions.session_store import SESSION_COOKIE_NAME, OperatorSessionStore
from src.mist.access.auth.operator.worker.worker_client import WorkerClient
from tests.unit.mist_access_auth_operator.login.test_operator_web import (
    SYNTHETIC_WEB_PORT,
    _app,
    _csrf,
    _login,
    _set_cookie,
)
from tests.unit.mist_access_auth_operator.sessions.test_operator_sessions import _open_with_child_login_reply
from tests.unit.mist_access_auth_operator.worker.fake_mist_http import block_network
from tests.unit.mist_access_auth_operator.worker.test_challenge_worker import (
    CLOUD,
    LOGIN_PATH,
    SELF_PATH,
    SYNTHETIC_CODE,
    SYNTHETIC_EMAIL,
    SYNTHETIC_PASSWORD,
    TWO_FACTOR_PATH,
    ChallengeHttpSession,
    _self_body,
    _worker,
)


class InProcessClient:
    """Keep the real worker and its synthetic HTTP session behind the session service interface."""

    def __init__(self, session_id: str, directory: Path, http: ChallengeHttpSession) -> None:
        """Bind one worker to the private directory that the service owns."""
        self.session_id = session_id  # The service uses this identifier for each request
        self.export_directory = directory  # The service removes this folder on sign-out
        self.worker = _worker(http)  # The real worker retains one synthetic SDK session

    def request(
        self, session_id: str, operation: dict[str, Any], timeout_seconds: float | None = None
    ) -> dict[str, Any]:
        """Send a service request to the retained worker."""
        assert session_id == self.session_id  # A different session must not reach this worker
        return self.worker.handle(operation)  # Use the real worker protocol

    def close(self) -> None:
        """Stop the retained worker when the service releases it."""
        self.worker.handle({"op": "shutdown"})  # Use the normal shutdown command


@pytest.mark.parametrize(
    ("code_status", "expected_status", "expected_reason"),
    [(200, 200, "authenticated"), (500, 503, "worker_unavailable")],
)
def test_browser_challenge_uses_the_retained_sdk_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code_status: int, expected_status: int, expected_reason: str
) -> None:
    """A code goes to the same worker and only a verified identity receives an operator cookie."""
    block_network(monkeypatch)  # Any accidental live request must fail
    http = ChallengeHttpSession(code_status, _self_body(True, True))  # The synthetic provider accepts or fails
    workers: list[InProcessClient] = []  # Record worker creation to prove that the same worker is used

    def factory(session_id: str, email: str, directory: Path) -> WorkerClient:
        """Create one real in-process worker for the session service."""
        client = InProcessClient(session_id, directory, http)  # One worker holds the challenge
        workers.append(client)  # Keep the worker for the assertions
        return cast(WorkerClient, client)  # The client implements the service methods used here

    service = OperatorSessionService(OperatorSessionStore(), factory, tmp_path)  # Real lifecycle and storage
    browser = _app(service).test_client()  # Real route, middleware, and browser cookies
    first = _login(browser, email=SYNTHETIC_EMAIL, password=SYNTHETIC_PASSWORD, cloud=CLOUD)  # Password step
    assert first.status_code == 401 and first.json["reason"] == "mfa_required"  # Challenge is shown
    assert _set_cookie(first, PENDING_COOKIE_NAME) and not _set_cookie(first, SESSION_COOKIE_NAME)  # No session yet
    second = _login(browser, email=SYNTHETIC_EMAIL, password="", cloud=CLOUD, two_factor=SYNTHETIC_CODE)  # Code only
    assert second.status_code == expected_status and second.json["reason"] == expected_reason  # Fixed result
    assert bool(_set_cookie(second, SESSION_COOKIE_NAME)) is (code_status == 200)  # Only verified users get a session
    assert len(workers) == 1 and http.calls.count(("POST", LOGIN_PATH)) == 1  # Password was not sent again
    assert ("POST", TWO_FACTOR_PATH) in http.calls  # The retained SDK session sent the code
    assert http.calls[-1] == (("GET", SELF_PATH) if code_status == 200 else ("POST", TWO_FACTOR_PATH))  # Verify last
    if code_status == 200:  # A successful test must release its session and folder
        token = browser.get_cookie(cookie_name_for_port(SYNTHETIC_WEB_PORT, SESSION_COOKIE_NAME))  # Scoped cookie
        assert token is not None and len(token.value) > 20  # The service issued an opaque token
        service.close(token.value)  # Release the session and its worker


def _send_invalid_body(tmp_path: Path, body: str) -> tuple[Any, list[str]]:
    """Submit an invalid form and return the response and worker start record."""
    starts: list[str] = []  # Record any worker start that would bypass input validation

    def factory(session_id: str, email: str, directory: Path) -> WorkerClient:
        """Record an unexpected worker start."""
        starts.append(session_id)  # A malformed form must never reach this factory
        raise AssertionError("Invalid input started a worker")

    service = OperatorSessionService(OperatorSessionStore(), factory, tmp_path)  # Use the real service
    browser = _app(service).test_client()  # Use the real route and CSRF middleware
    csrf = _csrf(browser, {})  # A valid token isolates form validation from CSRF validation
    response = browser.post(
        "/operator/login", data=body, content_type="application/json", headers={"X-CSRFToken": csrf}
    )  # Send a malformed or empty body, not credentials
    return response, starts  # The test checks the refusal and the worker record


def test_empty_body_does_not_start_a_worker(tmp_path: Path) -> None:
    """An empty sign-in body cannot start a worker."""
    response, starts = _send_invalid_body(tmp_path, "")  # An empty JSON body has no form credentials
    assert response.status_code == 400 and response.json["reason"] == "credentials_missing"  # Refused early
    assert starts == [] and not _set_cookie(response, SESSION_COOKIE_NAME)  # No worker or session was created


def test_malformed_json_does_not_start_a_worker(tmp_path: Path) -> None:
    """A malformed JSON body cannot start a worker."""
    response, starts = _send_invalid_body(tmp_path, "{")  # Malformed JSON cannot supply form credentials
    assert response.status_code == 400 and response.json["reason"] == "credentials_missing"  # Refused early
    assert starts == [] and not _set_cookie(response, SESSION_COOKIE_NAME)  # No worker or session was created


def test_empty_worker_reply_refuses_the_session(tmp_path: Path) -> None:
    """An empty worker reply cannot create a session or retain a private folder."""
    opened, store, worker = _open_with_child_login_reply(tmp_path, b"")  # An empty worker reply
    assert opened.reason == "malformed_reply" and opened.token is None  # The reply cannot authenticate
    assert not store._sessions and not worker.export_directory.exists()  # No session or folder remains


def test_malformed_worker_json_refuses_the_session(tmp_path: Path) -> None:
    """A malformed worker reply cannot create a session or retain a private folder."""
    opened, store, worker = _open_with_child_login_reply(tmp_path, b"bad json")  # Invalid worker JSON
    assert opened.reason == "malformed_reply" and opened.token is None  # The reply cannot authenticate
    assert not store._sessions and not worker.export_directory.exists()  # No session or folder remains
