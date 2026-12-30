"""Synthetic tests for the worker's second-factor challenge. No test reaches Mist.

The worker runs in process here, against a fake HTTP session that answers the password step, the
second-factor step, and the identity read. The tests show that the password is posted once, that a
code step uses the open session, that only a verified identity completes the sign-in, and that every
unconfirmed outcome ends the worker.
"""

from __future__ import annotations

from typing import Any

import pytest
import requests
from mistapi import APISession

from src.mist.access.auth.operator.worker.worker import OperatorWorker
from tests.unit.mist_access_auth_operator.worker.fake_mist_http import FakeHttpResponse, FakeHttpSession

SYNTHETIC_EMAIL = "op-challenge@example.com"  # Synthetic operator login
SYNTHETIC_PASSWORD = "synthetic-challenge-password"  # Synthetic password, never sent again after the first step
SYNTHETIC_CODE = "482913"  # Synthetic second-factor code
SYNTHETIC_USER = "eeeeeeee-0000-0000-0000-00000000000e"  # Synthetic Mist user id
SYNTHETIC_ORG = "33333333-3333-3333-3333-333333333333"  # Synthetic organization grant
SYNTHETIC_MSP = "44444444-4444-4444-4444-444444444444"  # Synthetic MSP that the MSP privilege names
CLOUD = "api.mist.com"  # A catalog host, so the worker accepts the login
TWO_FACTOR_PATH = "/api/v1/login/two_factor"  # The public second-factor endpoint
SELF_PATH = "/api/v1/self"  # The identity read
LOGIN_PATH = "/api/v1/login"  # The password endpoint


def _self_body(two_factor_required: bool, two_factor_passed: bool) -> dict[str, Any]:
    """Return a synthetic self body with the two-factor flags and an MSP grant."""
    return {  # A complete identity, so only the challenge flags decide the outcome
        "id": SYNTHETIC_USER,
        "email": SYNTHETIC_EMAIL,
        "two_factor_required": two_factor_required,
        "two_factor_passed": two_factor_passed,
        "privileges": [
            {"org_id": SYNTHETIC_ORG, "role": "admin", "scope": "org"},
            {"msp_id": SYNTHETIC_MSP, "role": "admin", "scope": "msp"},
        ],
    }


class ChallengeHttpSession(FakeHttpSession):
    """Answers the challenge routes, and changes the identity read once an accepted code arrives."""

    def __init__(self, code_status: int, identity_after_code: dict[str, Any]) -> None:
        """Open a challenge on the password step, then answer the code step with the given status."""
        super().__init__(
            {
                LOGIN_PATH: FakeHttpResponse(200, {}),  # Password accepted
                SELF_PATH: FakeHttpResponse(200, _self_body(two_factor_required=True, two_factor_passed=False)),
                TWO_FACTOR_PATH: FakeHttpResponse(code_status, {"detail": "synthetic"}),  # Code answer under test
            }
        )
        self._identity_after_code = identity_after_code  # The identity read after an accepted code

    def _reply(self, method: str, url: str) -> FakeHttpResponse:
        """Answer one request, and switch the identity read after a 200 from the code step."""
        reply = super()._reply(method, url)  # Records the call and returns the canned answer
        if url.endswith(TWO_FACTOR_PATH) and reply.status_code == 200:  # Mist accepted the code
            self.routes[SELF_PATH] = FakeHttpResponse(200, self._identity_after_code)  # Next read is the verdict
        return reply


def _worker(http: ChallengeHttpSession) -> OperatorWorker:
    """Build one in-process worker whose SDK session uses the fake HTTP session and no retry sleeps."""
    api = APISession(host=CLOUD, show_cli_notif=False, console_log_level=40)  # No network: fake transport below
    api._new_session = lambda: http  # type: ignore[method-assign]  # Every SDK request goes to the fake
    api._MAX_429_RETRIES = 0  # A throttled answer must not sleep inside the test
    return OperatorWorker(api, request_timeout_seconds=5.0)  # The same worker class the process runs


def _login(worker: OperatorWorker) -> dict[str, Any]:
    """Send the password step with the synthetic cloud host."""
    return worker.handle(  # The request the parent sends for a password step
        {"op": "login", "credentials": {"email": SYNTHETIC_EMAIL, "password": SYNTHETIC_PASSWORD, "cloud_host": CLOUD}}
    )


def _second_factor(worker: OperatorWorker, code: str = SYNTHETIC_CODE) -> dict[str, Any]:
    """Send the code step, which carries the code and no password."""
    return worker.handle({"op": "second_factor", "credentials": {"two_factor": code}})  # Code only


def test_a_challenge_keeps_the_worker_open_for_the_code_step() -> None:
    """Mist asks for a code, the worker stays open, and a second password step is refused."""
    http = ChallengeHttpSession(200, _self_body(True, True))
    worker = _worker(http)
    assert _login(worker) == {"ok": False, "reason": "mfa_required"}  # Challenge open, not a refusal
    assert worker.is_closed is False  # The SDK session stays alive for the code step
    assert _login(worker)["reason"] == "already_logged_in"  # A second password step cannot replace it
    assert http.calls.count(("POST", LOGIN_PATH)) == 1  # The password was posted once only


def test_an_accepted_code_completes_only_after_the_identity_confirms_the_factor() -> None:
    """Code 200 plus a passed identity read returns the verified identity, and no password is sent again."""
    http = ChallengeHttpSession(200, _self_body(True, True))
    worker = _worker(http)
    _login(worker)  # Opens the challenge
    reply = _second_factor(worker)
    assert reply["ok"] is True and reply["reason"] == "authenticated"  # Verified
    assert reply["identity"]["mist_user_id"] == SYNTHETIC_USER  # The identity from the self read
    assert http.calls.count(("POST", LOGIN_PATH)) == 1  # The password was not posted for the code step
    assert http.calls[-1] == ("GET", SELF_PATH)  # The last request is the identity check
    assert worker.is_closed is False  # The worker now serves the verified session


def test_an_accepted_code_with_an_open_identity_fails_closed() -> None:
    """A 200 with two_factor_passed false does not complete the sign-in, and the worker ends."""
    http = ChallengeHttpSession(200, _self_body(True, False))
    worker = _worker(http)
    _login(worker)  # Opens the challenge
    reply = _second_factor(worker)
    assert reply == {"ok": False, "reason": "not_verified"}  # Identity still gated by Mist
    assert worker.is_closed is True  # The unverified worker ends


@pytest.mark.parametrize("passed", [False, None, "true", 1])
def test_an_accepted_code_requires_explicit_factor_confirmation(passed: Any) -> None:
    """A code response alone cannot establish that the account passed the challenge."""
    identity = _self_body(False, False)  # An identity without a pending flag is not proof
    identity["two_factor_passed"] = passed  # Check absent and malformed confirmation values
    if passed is None:  # A missing field must also fail closed
        del identity["two_factor_passed"]  # Mist did not provide confirmation
    worker = _worker(ChallengeHttpSession(200, identity))  # The code endpoint reports success
    _login(worker)  # Open the challenge
    assert _second_factor(worker) == {"ok": False, "reason": "not_verified"}  # No verified session
    assert worker.is_closed is True  # The unverified worker is stopped


@pytest.mark.parametrize(("status", "reason"), [(500, "worker_unavailable"), (429, "rate_limited")])
def test_an_unconfirmed_code_answer_ends_the_worker_without_a_wrong_code_claim(status: int, reason: str) -> None:
    """A server fault or a throttle ends the worker. Neither is reported as a rejected code."""
    http = ChallengeHttpSession(status, _self_body(True, True))
    worker = _worker(http)
    _login(worker)  # Opens the challenge
    reply = _second_factor(worker)
    assert reply == {"ok": False, "reason": reason}  # Fixed reason, never a wrong code
    assert worker.is_closed is True  # Every other unconfirmed outcome ends the worker
    assert http.calls[-1] == ("POST", TWO_FACTOR_PATH)  # The code answer was the last request, so no identity read


def test_a_401_code_keeps_the_challenge_and_a_retry_on_the_same_session_can_verify() -> None:
    """HTTP 401 may mean a wrong code or no login, so the challenge stays open for a retry on the same session."""
    http = ChallengeHttpSession(401, _self_body(True, True))  # The first code answer is 401
    worker = _worker(http)
    _login(worker)  # Opens the challenge
    first = _second_factor(worker, "111111")  # A code that Mist did not confirm
    assert first == {"ok": False, "reason": "code_not_confirmed"}  # Generic, never called a wrong code
    assert worker.is_closed is False  # The challenge and its session stay open for a retry
    http.routes[TWO_FACTOR_PATH] = FakeHttpResponse(200, {})  # Mist accepts the next code
    second = _second_factor(worker, SYNTHETIC_CODE)  # Retry on the same session, with no password
    assert second["ok"] is True and second["reason"] == "authenticated"  # Verified by the identity read
    assert http.calls.count(("POST", LOGIN_PATH)) == 1  # The password was never posted again


class FailingCodeTransport(ChallengeHttpSession):
    """Opens the challenge normally, then fails the code step at the transport layer instead of answering it."""

    def __init__(self, failure: Exception) -> None:
        """Keep the normal challenge routes, and store the transport failure that the code step raises."""
        super().__init__(200, _self_body(True, True))  # Password opens a challenge, and the code step fails
        self._failure = failure  # Raised instead of a Mist answer for the second-factor route

    def _reply(self, method: str, url: str) -> FakeHttpResponse:
        """Raise the stored transport failure on the code route, and answer every other route as before."""
        if url.endswith(TWO_FACTOR_PATH):  # The code never reaches Mist, so no answer exists
            raise self._failure  # Transport failure, raised the way the requests library raises it
        return super()._reply(method, url)  # Password and identity routes keep their canned answers


def test_a_connection_error_on_the_code_step_is_unconfirmed_and_ends_the_challenge() -> None:
    """A refused connection on the code step is never a wrong code, and it ends the challenge and its worker."""
    worker = _worker(FailingCodeTransport(requests.exceptions.ConnectionError("synthetic connection refused")))
    assert _login(worker) == {"ok": False, "reason": "mfa_required"}  # The challenge opened before the failure
    reply = _second_factor(worker)  # The code step meets the refused connection
    assert reply == {"ok": False, "reason": "worker_unavailable"}  # Unconfirmed, never blamed on the code
    assert worker.is_closed is True  # The unconfirmed step ends the challenge and its worker


def test_a_connect_timeout_on_the_code_step_is_unconfirmed_and_ends_the_challenge() -> None:
    """A connect timeout on the code step is never a wrong code, and it ends the challenge and its worker."""
    worker = _worker(FailingCodeTransport(requests.exceptions.ConnectTimeout("synthetic connect timeout")))
    assert _login(worker) == {"ok": False, "reason": "mfa_required"}  # The challenge opened before the failure
    reply = _second_factor(worker)  # The code step meets the connect timeout
    assert reply == {"ok": False, "reason": "worker_unavailable"}  # Unconfirmed, never blamed on the code
    assert worker.is_closed is True  # The unconfirmed step ends the challenge and its worker


def test_a_code_without_an_open_challenge_ends_the_worker() -> None:
    """A code step with no open challenge closes the worker, so no later command runs."""
    worker = _worker(ChallengeHttpSession(200, _self_body(True, True)))
    assert _second_factor(worker) == {"ok": False, "reason": "no_challenge"}  # Nothing was open
    assert worker.is_closed is True  # Closed, so nothing continues


@pytest.mark.parametrize("credentials", [{}, {"two_factor": "12"}, {"two_factor": "12ab34"}, {"two_factor": 482913}])
def test_a_malformed_code_is_refused_and_the_challenge_stays_open(credentials: dict[str, Any]) -> None:
    """A malformed code never reaches Mist, and the open challenge is kept for a correct code."""
    http = ChallengeHttpSession(200, _self_body(True, True))
    worker = _worker(http)
    _login(worker)  # Opens the challenge
    assert worker.handle({"op": "second_factor", "credentials": credentials}) == {
        "ok": False,
        "reason": "malformed_request",
    }  # Refused before any request
    assert worker.is_closed is False  # The challenge is still open
    assert ("POST", TWO_FACTOR_PATH) not in http.calls  # Nothing was sent to Mist
