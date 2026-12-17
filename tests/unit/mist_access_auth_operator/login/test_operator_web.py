"""Tests for the unregistered operator blueprint. Flask test client, mocked worker processes, synthetic data only.

The tests cover CSRF enforcement, cookie attributes, input bounds, status mapping, logout,
expiry, read-only routes, cache headers, and redaction. No test sends a live Mist request.
"""

from __future__ import annotations

import ipaddress
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from flask import Flask
from flask_wtf.csrf import generate_csrf

from src.mist.access.auth.operator.login.web import (
    FixedWindowLoginThrottle,
    RegistrationBlocked,
    create_operator_blueprint,
)
from src.mist.access.auth.operator.sessions.operator_sessions import OperatorSessionService
from src.mist.access.auth.operator.sessions.session_store import SESSION_COOKIE_NAME, OperatorSessionStore
from tests.unit.mist_access_auth_operator.sessions.test_operator_sessions import (
    EMAIL_A,
    EMAIL_B,
    EMAIL_C,
    GOOD_PASSWORD,
    ORG_A,
    ORG_B,
    WRONG_PASSWORD,
    Harness,
    _profiles,
)
from tests.unit.mist_access_auth_operator.worker.test_operator_worker import RAW_MARKER
from web_portal.services.config import SecurityMiddleware

SYNTHETIC_SECRET_KEY = "synthetic-test-key-not-real"  # Flask signing key for the test app only
LOOPBACK_NETWORK = ipaddress.ip_network("127.0.0.0/8")  # The allowlist entry the test client's address falls in


def _app(service: OperatorSessionService, throttle: Any = None) -> Flask:
    """Build a Flask app with the portal's real SecurityMiddleware, then register the operator blueprint."""
    app = Flask(__name__)  # A plain app, which the portal owner would register later
    app.config.update(SECRET_KEY=SYNTHETIC_SECRET_KEY, TESTING=True)  # Flask settings for the test app only
    SecurityMiddleware().apply(app, allowed_ips=[LOOPBACK_NETWORK])  # The portal's own CSRF and IP allowlist

    @app.get("/csrf")
    def csrf_token() -> str:
        """Hand the test client a CSRF token for its form posts."""
        return generate_csrf()  # Token bound to the test client's session

    limiter = throttle or FixedWindowLoginThrottle(max_failures=5, window=timedelta(minutes=15))  # Default limit
    app.register_blueprint(
        create_operator_blueprint(service, throttle=limiter)
    )  # Operator routes, unregistered upstream
    return app


def _csrf(client: Any) -> str:
    """Return a fresh CSRF token from the test client."""
    return client.get("/csrf").get_data(as_text=True)  # The token for the next form post


def _login(client: Any, email: str, password: str, two_factor: str | None = None) -> Any:
    """Post the login form with a valid CSRF token."""
    data = {"email": email, "password": password, "csrf_token": _csrf(client)}  # Form fields plus token
    if two_factor is not None:  # The optional MFA code
        data["two_factor"] = two_factor  # Included only when the test supplies one
    return client.post("/operator/login", data=data)  # The login request


def _cookie_header(response: Any) -> str:
    """Return the operator cookie's Set-Cookie header, or an empty string when none was set."""
    for header in response.headers.getlist("Set-Cookie"):  # Every cookie the response sets
        if header.startswith(f"{SESSION_COOKIE_NAME}="):  # The operator cookie only
            return header  # Its full attribute list
    return ""  # No operator cookie


def test_post_without_a_csrf_token_is_rejected_and_starts_no_worker(tmp_path: Path) -> None:
    """A login post without a CSRF token is refused before any worker starts."""
    harness = Harness(tmp_path, _profiles())
    client = _app(harness.service).test_client()
    response = client.post("/operator/login", data={"email": EMAIL_A, "password": GOOD_PASSWORD})  # No token
    assert response.status_code == 400  # CSRF protection refused the form
    assert harness.clients == {}  # No worker was started


def test_successful_login_sets_a_strict_secure_http_only_cookie_with_only_the_token(tmp_path: Path) -> None:
    """The cookie carries the opaque token, with the protective flags, and the body carries no identity."""
    harness = Harness(tmp_path, _profiles())
    client = _app(harness.service).test_client()
    response = _login(client, EMAIL_A, GOOD_PASSWORD)
    assert response.status_code == 200 and response.get_json() == {"ok": True, "reason": "authenticated"}  # Body
    cookie = _cookie_header(response)
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie and "Secure" in cookie  # Protective flags
    token = cookie.split(";", 1)[0].split("=", 1)[1]  # The value the browser keeps
    assert EMAIL_A not in token and "aaaaaaaa" not in token  # The cookie is not an identity
    assert "Cache-Control" in response.headers and response.headers["Cache-Control"] == "no-store"  # No caching


def test_failed_login_sets_no_cookie_and_leaks_no_detail(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A rejected password returns a fixed reason, sets no cookie, and no secret reaches the response or logs."""
    caplog.set_level(logging.DEBUG)  # Capture every log line
    harness = Harness(tmp_path, _profiles(password_ok=False))
    client = _app(harness.service).test_client()
    response = _login(client, EMAIL_A, WRONG_PASSWORD)  # Planted password, Mist detail in the worker
    assert response.status_code == 401 and response.get_json() == {"ok": False, "reason": "login_rejected"}
    assert _cookie_header(response) == ""  # No session cookie on failure
    logs = " ".join(record.getMessage() for record in caplog.records)  # Every log line
    for marker in (WRONG_PASSWORD, RAW_MARKER):  # Every planted secret
        assert marker not in response.get_data(as_text=True)  # Not in the response
        assert marker not in logs  # Not in the logs


def test_missing_msp_evidence_is_forbidden(tmp_path: Path) -> None:
    """An operator without MSP evidence gets 403 and no cookie."""
    harness = Harness(tmp_path, _profiles())
    client = _app(harness.service).test_client()
    response = _login(client, EMAIL_C, GOOD_PASSWORD)
    assert response.status_code == 403 and response.get_json()["reason"] == "msp_evidence_missing"  # Fails closed
    assert _cookie_header(response) == ""


@pytest.mark.parametrize(
    ("email", "password"),
    [("", GOOD_PASSWORD), ("   ", GOOD_PASSWORD), (EMAIL_A, ""), ("x" * 400 + "@example.com", GOOD_PASSWORD)],
)
def test_invalid_login_input_is_rejected_before_any_worker(tmp_path: Path, email: str, password: str) -> None:
    """A blank or oversized field returns 400 and starts no worker."""
    harness = Harness(tmp_path, _profiles())
    client = _app(harness.service).test_client()
    response = _login(client, email, password)
    assert response.status_code == 400 and response.get_json() == {"ok": False, "reason": "invalid_input"}
    assert harness.clients == {}  # No worker was started for bad input


def test_read_uses_the_cookie_and_returns_only_the_granted_org(tmp_path: Path) -> None:
    """A valid cookie reads its own org, and a foreign org gets 403 without any worker read for it."""
    harness = Harness(tmp_path, _profiles())
    client = _app(harness.service).test_client()
    assert _login(client, EMAIL_A, GOOD_PASSWORD).status_code == 200  # Operator one logs in
    own = client.get(f"/operator/orgs/{ORG_A}/sites")
    assert own.status_code == 200 and own.get_json()["ok"] is True  # The granted org reads
    assert RAW_MARKER not in own.get_data(as_text=True)  # Nested planted field never leaves the worker
    foreign = client.get(f"/operator/orgs/{ORG_B}/sites")
    assert foreign.status_code == 403 and foreign.get_json() == {"ok": False, "reason": "org_not_permitted"}


def test_read_without_or_with_a_forged_cookie_is_unauthorized(tmp_path: Path) -> None:
    """A request without the cookie, or with a forged value, gets 401 and reaches no worker."""
    harness = Harness(tmp_path, _profiles())
    app = _app(harness.service)
    assert app.test_client().get(f"/operator/orgs/{ORG_A}/sites").status_code == 401  # No cookie
    forged = app.test_client()
    forged.set_cookie(SESSION_COOKIE_NAME, "forged-token-value")  # A value the store never issued
    assert forged.get(f"/operator/orgs/{ORG_A}/sites").status_code == 401  # Forged value refused


def test_logout_ends_the_worker_and_clears_the_cookie(tmp_path: Path) -> None:
    """Logout closes the session and its worker, and the next read is refused."""
    harness = Harness(tmp_path, _profiles())
    client = _app(harness.service).test_client()
    _login(client, EMAIL_A, GOOD_PASSWORD)
    worker = harness.clients[EMAIL_A]
    response = client.post("/operator/logout", data={"csrf_token": _csrf(client)})  # Logout needs the CSRF token
    assert response.status_code == 200 and response.get_json()["reason"] == "logged_out"
    assert "Max-Age=0" in _cookie_header(response) or "expires=" in _cookie_header(response).lower()  # Cleared
    assert worker._process is None  # The worker was ended
    assert client.get(f"/operator/orgs/{ORG_A}/sites").status_code == 401  # Later reads are refused


def test_expired_session_is_unauthorized_and_ends_the_worker(tmp_path: Path) -> None:
    """A session past its lifetime returns 401, and its worker is ended."""
    clock_now = [datetime(2026, 1, 1, tzinfo=UTC)]  # Mutable clock for the test
    store = OperatorSessionStore(ttl=timedelta(hours=1), clock=lambda: clock_now[0])  # One-hour lifetime
    harness = Harness(tmp_path, _profiles(), store=store)
    client = _app(harness.service).test_client()
    _login(client, EMAIL_A, GOOD_PASSWORD)
    worker = harness.clients[EMAIL_A]
    clock_now[0] = clock_now[0] + timedelta(hours=2)  # Move past the lifetime
    assert client.get(f"/operator/orgs/{ORG_A}/sites").status_code == 401  # Expired session refused
    assert worker._process is None  # The expired session ended its worker


def test_only_read_and_session_routes_exist(tmp_path: Path) -> None:
    """The blueprint exposes login, logout, and one GET read. No write route exists."""
    harness = Harness(tmp_path, _profiles())
    app = _app(harness.service)
    operator_rules = [rule for rule in app.url_map.iter_rules() if rule.rule.startswith("/operator")]  # Our routes
    methods = {(rule.rule, method) for rule in operator_rules for method in rule.methods - {"HEAD", "OPTIONS"}}
    assert methods == {
        ("/operator/login", "POST"),
        ("/operator/logout", "POST"),
        ("/operator/orgs/<org_id>/sites", "GET"),
    }  # Exactly three routes, and only one of them reads


def test_get_on_the_login_route_is_not_allowed(tmp_path: Path) -> None:
    """Login accepts POST only, so a GET cannot start a worker."""
    harness = Harness(tmp_path, _profiles())
    response = _app(harness.service).test_client().get("/operator/login")
    assert response.status_code == 405 and harness.clients == {}  # Refused before any worker starts


def test_one_operator_cookie_cannot_read_another_operators_org(tmp_path: Path) -> None:
    """Two browsers, two cookies: each reads only its own organization."""
    harness = Harness(tmp_path, _profiles())
    app = _app(harness.service)
    first, second = app.test_client(), app.test_client()
    assert _login(first, EMAIL_A, GOOD_PASSWORD).status_code == 200  # Operator one
    assert _login(second, EMAIL_B, GOOD_PASSWORD).status_code == 200  # Operator two
    assert first.get(f"/operator/orgs/{ORG_B}/sites").status_code == 403  # One cannot reach two's org
    assert second.get(f"/operator/orgs/{ORG_A}/sites").status_code == 403  # Two cannot reach one's org
    assert first.get(f"/operator/orgs/{ORG_A}/sites").status_code == 200  # Each still reads its own
    assert second.get(f"/operator/orgs/{ORG_B}/sites").status_code == 200


def test_registration_is_blocked_without_a_login_throttle(tmp_path: Path) -> None:
    """The blueprint refuses to build its routes until login throttling is supplied."""
    harness = Harness(tmp_path, _profiles())
    with pytest.raises(RegistrationBlocked):  # No throttle means no limit on password guessing
        create_operator_blueprint(harness.service, throttle=None)


def test_cookie_lifetime_is_the_store_lifetime(tmp_path: Path) -> None:
    """The cookie's Max-Age equals the store's absolute lifetime, and the cookie is always Secure."""
    store = OperatorSessionStore(ttl=timedelta(seconds=3600))
    harness = Harness(tmp_path, _profiles(), store=store)
    response = _login(_app(harness.service).test_client(), EMAIL_A, GOOD_PASSWORD)
    cookie = _cookie_header(response)
    assert "Max-Age=3600" in cookie  # The browser drops the cookie when the store expires the session
    assert "Secure" in cookie and "HttpOnly" in cookie and "SameSite=Strict" in cookie  # Protective flags


def test_throttle_refuses_after_repeated_failures_before_any_worker_starts(tmp_path: Path) -> None:
    """After the failure limit, a login name is refused with 429 and no worker is started for it."""
    harness = Harness(tmp_path, _profiles(password_ok=False))
    starts: list[str] = []  # Each login the service actually started
    original_open = harness.service.open

    def counting_open(email: str, password: str, two_factor: str | None = None) -> Any:
        """Record the start, then run the real login."""
        starts.append(email)  # Evidence that a worker was started
        return original_open(email, password, two_factor)  # The real path

    harness.service.open = counting_open  # type: ignore[method-assign]  # Spy on the real service for this test
    throttle = FixedWindowLoginThrottle(max_failures=2, window=timedelta(minutes=15))
    client = _app(harness.service, throttle=throttle).test_client()
    responses = [_login(client, EMAIL_A, WRONG_PASSWORD) for _ in range(3)]
    assert [response.status_code for response in responses] == [401, 401, 429]  # Third attempt refused
    assert responses[2].get_json() == {"ok": False, "reason": "rate_limited"}  # Fixed reason
    assert len(starts) == 2  # The refused attempt never reached the worker


def test_portal_ip_allowlist_refuses_other_addresses_before_any_worker(tmp_path: Path) -> None:
    """The portal's own allowlist refuses an address outside the allowed networks, with no worker started."""
    harness = Harness(tmp_path, _profiles())
    client = _app(harness.service).test_client()
    response = client.get(f"/operator/orgs/{ORG_A}/sites", environ_base={"REMOTE_ADDR": "203.0.113.9"})
    assert response.status_code == 403  # The IP allowlist answered before the route ran
    assert harness.clients == {}  # No worker was started for the refused address
