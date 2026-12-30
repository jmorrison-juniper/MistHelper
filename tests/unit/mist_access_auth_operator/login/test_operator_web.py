"""Tests for the operator sign-in blueprint: transport, cloud, limits, pending second factor, cookies, and redaction.

Most cases use a scripted service, so each Mist reply is chosen by the test. The real-worker cases use the
mocked worker process from the session tests. Synthetic data only, and no test sends a live Mist request.
"""

from __future__ import annotations

import ipaddress
import logging
import re
from collections.abc import Callable
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from flask import Flask
from flask_wtf.csrf import generate_csrf
from werkzeug.middleware.proxy_fix import ProxyFix

from src.mist.access.auth.operator.login.login_policy import (
    PENDING_COOKIE_NAME,
    AttemptOutcome,
    AttemptTicket,
    CodeAttempt,
    FixedWindowLoginThrottle,
    PendingSignIn,
    PendingSignInStore,
    is_loopback_address,
    name_digest,
    socket_peer_address,
)
from src.mist.access.auth.operator.login.web import (
    SESSION_CLEANUP_COOKIE_NAME,
    UNBOUND_COOKIE_NAME,
    RegistrationBlocked,
    create_operator_blueprint,
)
from src.mist.access.auth.operator.sessions.browser_attempts.identity import cookie_name_for_port
from src.mist.access.auth.operator.sessions.operator_sessions import (
    REASON_CLEANUP_FAILED,
    OpenedSession,
    OperatorChallenge,
    PasswordStep,
)
from src.mist.access.auth.operator.sessions.session_store import (
    SESSION_COOKIE_NAME,
    OperatorCleanupError,
    OperatorSessionStore,
)
from tests.unit.mist_access_auth_operator.sessions.test_operator_sessions import (
    EMAIL_A,
    EMAIL_B,
    EMAIL_C,
    GOOD_PASSWORD,
    ORG_A,
    WRONG_PASSWORD,
    Harness,
    _profiles,
)
from tests.unit.mist_access_auth_operator.worker.test_operator_worker import RAW_MARKER
from web_portal.services.config import SecurityMiddleware

SYNTHETIC_SECRET_KEY = "synthetic-test-key-not-real"  # Flask signing key for the test app only
SYNTHETIC_WEB_PORT = 8055  # Configured portal port of the test app, as the loader would validate it
IDENTITY_COOKIE = cookie_name_for_port(SYNTHETIC_WEB_PORT)  # The identity cookie name this app reads and sets
PORT_SCOPED_COOKIE_NAMES = frozenset(  # Base names that every operator portal must scope by its configured port
    {PENDING_COOKIE_NAME, SESSION_COOKIE_NAME, SESSION_CLEANUP_COOKIE_NAME, UNBOUND_COOKIE_NAME}
)
LOOPBACK_NETWORK = ipaddress.ip_network("127.0.0.0/8")  # Allowlist entry for the test client's address
REMOTE_NETWORK = ipaddress.ip_network("203.0.113.0/24")  # Documentation range, used as a remote operator address
REMOTE_PEER = "203.0.113.9"  # A remote socket peer that must never be treated as loopback
CLOUD = "api.mist.com"  # A catalog host, so the form accepts it
OTHER_CLOUD = "api.eu.mist.com"  # A second catalog host, used to test the cloud match
MFA_CODE = "482913"  # Synthetic second-factor code that the scripted Mist accepts
SESSION_TOKEN = "session-token-synthetic-0001"  # Token the scripted service issues on success
FIVE_MINUTES = 300  # Pending lifetime in seconds (DM-L4)
FIFTEEN_MINUTES = 900  # Window and second-factor lock in seconds (DM-L1w, DM-L3w)
UNKNOWN_EMAIL = "nobody@example.invalid"  # Synthetic account that Mist does not know
UNKNOWN_ACCOUNT_TEXT = "synthetic-unknown-account-upstream-text"  # Planted upstream text for the unknown account


class FakeClock:
    """A UTC clock that each test moves forward by hand."""

    def __init__(self) -> None:
        """Start at a fixed instant, so every expiry is predictable."""
        self.now = datetime(2026, 1, 1, tzinfo=UTC)  # Fixed start in UTC

    def __call__(self) -> datetime:
        """Return the current instant."""
        return self.now  # The clock reads the test's instant

    def advance(self, seconds: float) -> None:
        """Move the clock forward by the given number of seconds."""
        self.now = self.now + timedelta(seconds=seconds)  # Explicit forward movement


class FakeChallengeClient:
    """Stands in for the worker client of one open challenge. It carries only the number for the record."""

    def __init__(self, number: int) -> None:
        """Name the challenge with a number, so the release record can tell two challenges apart."""
        self.number = number  # Identifies this challenge in the release record


def _challenge(number: int) -> OperatorChallenge:
    """Build a real OperatorChallenge around the stub client, so the code path keeps its real type."""
    return OperatorChallenge(client=cast(Any, FakeChallengeClient(number)), reservation=object())  # Stub worker


class ScriptedService:
    """Stands in for the session service. Each step is recorded and answered by a responder."""

    def __init__(self, responder: Callable[[dict[str, Any]], OpenedSession], ttl_seconds: int = 28800) -> None:
        """Store the responder, the recorded calls, and the lifetime that the cookie must match."""
        self._responder = responder  # Chooses the reply for each step
        self._challenges = 0  # Counts challenges, so each one has its own number
        self._release: Callable[[object], None] | None = None  # Set by register_pending, as in the real service
        self.calls: list[dict[str, Any]] = []  # Every password or code step, in order
        self.closed: list[str | None] = []  # Every close call, in order
        self.released: list[int] = []  # Numbers of the challenges whose workers were released
        self.session_ttl_seconds = ttl_seconds  # Same value the real service reports
        self.live: set[str] = set()  # Tokens that the fake treats as live sessions
        self.session_workers: dict[str, int] = {}  # Worker number that each verified session keeps

    def register_pending(self, pending: PendingSignInStore) -> None:
        """Bind the pending store, as the real service does, so removed challenges are recorded."""
        self._release = self.release_challenge  # Removed records end their challenge through this method
        pending.set_release(self.release_challenge)  # The store calls it outside its lock

    def release_challenge(self, challenge: object) -> None:
        """Record that one challenge worker was ended."""
        self.released.append(challenge.client.number)  # type: ignore[attr-defined]  # The stub client holds the number

    def status(self, token: str | None) -> dict[str, Any]:
        """Report whether the token belongs to a live session in this fake, like the real status call."""
        return {"signed_in": token in self.live}  # Only live tokens are signed in

    def begin_sign_in(self, email: str, password: str, cloud_host: str | None = None) -> PasswordStep:
        """Record the password step, then return the scripted reply and an open challenge when one is asked."""
        call = {"step": "password", "email": email, "password": password, "two_factor": None, "cloud_host": cloud_host}
        self.calls.append(call)  # Kept for the assertions
        reply = self._responder(call)  # The scripted reply, never a live call
        if reply.reason == "mfa_required":  # Mist asked for a code, so one challenge stays open
            self._challenges += 1  # A new number for this challenge
            return PasswordStep(reply, _challenge(self._challenges))  # The caller keeps the challenge
        if reply.ok and reply.token:  # A successful login creates a live session in the fake
            self.live.add(reply.token)  # The token now resolves as signed in
        return PasswordStep(reply)  # Authenticated or refused, with no challenge

    def complete_sign_in(self, challenge: object, code: str) -> OpenedSession:
        """Record the code step with its challenge and no password, then return the scripted reply."""
        call = {"step": "code", "challenge": challenge.client.number, "password": None, "two_factor": code}  # type: ignore[attr-defined]
        self.calls.append(call)  # Kept for the assertions, with no password
        reply = self._responder(call)  # The scripted reply for the code step
        if reply.ok and reply.token:  # A verified code creates a live session in the fake
            self.live.add(reply.token)  # The token now resolves as signed in
            self.session_workers[reply.token] = challenge.client.number  # The session now owns this worker
        elif reply.reason != "code_not_confirmed":  # As the real service, every other outcome ends the challenge
            self.release_challenge(challenge)  # The worker is ended inside the code step
        return reply

    def open(self, email: str, password: str, cloud_host: str | None = None) -> OpenedSession:
        """Run one password step and report the challenge as a refusal, as the one-shot real call does."""
        step = self.begin_sign_in(email, password, cloud_host)  # The same password step
        return step.opened  # The fake keeps no challenge for the one-shot call

    def retry_close(self, handle: str | None) -> bool:
        """No failed close is retained in the scripted service, so every retry has nothing left to release."""
        return True  # Nothing is retained, so nothing stays open

    def consolidate_retained(self, handles: list[str | None]) -> str | None:
        """No failed close is retained in the scripted service, so no handle is kept."""
        return None  # Nothing is retained

    def retry_unbound(self, handle: str | None) -> bool:
        """No failed unbound release is retained in the scripted service, so nothing stays open."""
        return True  # Nothing is retained, so nothing stays open

    def close(self, token: str | None) -> None:
        """Record the close request, end the fake session, and release the worker the session owned."""
        self.closed.append(token)  # Evidence that logout reached the service
        self.live.discard(token or "")  # The session is no longer live
        number = self.session_workers.pop(token or "", None)  # The worker that this session kept, if any
        if number is not None:  # As the real session close, its worker is ended
            self.released.append(number)  # Recorded like every other worker release


def _mist(mfa_code: str | None = MFA_CODE) -> Callable[[dict[str, Any]], OpenedSession]:
    """Return a responder that behaves like the Mist login for one synthetic operator."""

    def respond(call: dict[str, Any]) -> OpenedSession:
        """Refuse a wrong password, then open a challenge that only the right code can finish."""
        if call["step"] == "code":  # The code step answers the open challenge only
            if call["two_factor"] == mfa_code:  # The right code completes the sign-in
                return OpenedSession(True, "authenticated", SESSION_TOKEN)  # Verified session
            return OpenedSession(False, "code_not_confirmed")  # Code not confirmed, and the challenge stays open
        if call["password"] != GOOD_PASSWORD:  # Wrong password is refused for every path
            return OpenedSession(False, "login_rejected")  # Same reason for an unknown account
        if mfa_code is None:  # The account has no second factor
            return OpenedSession(True, "authenticated", SESSION_TOKEN)  # Login accepted
        return OpenedSession(False, "mfa_required")  # Second factor needed, the challenge opens

    return respond


def _always(reason: str) -> Callable[[dict[str, Any]], OpenedSession]:
    """Return a responder that refuses every call with one fixed reason."""

    def respond(call: dict[str, Any]) -> OpenedSession:
        """Refuse with the fixed reason, whatever the arguments."""
        return OpenedSession(False, reason)  # Fixed refusal for this test

    return respond


def _app(
    service: Any,
    throttle: Any = None,
    pending: PendingSignInStore | None = None,
    allowed: tuple[ipaddress.IPv4Network, ...] = (LOOPBACK_NETWORK,),
    proxy: bool = False,
    web_port: int = SYNTHETIC_WEB_PORT,
) -> Flask:
    """Build a Flask app with the portal's real SecurityMiddleware, then register the operator blueprint."""
    app = Flask(__name__)  # A plain app, which the portal owner would register later
    app.config.update(
        SECRET_KEY=SYNTHETIC_SECRET_KEY, TESTING=True, PORTAL={"web_port": web_port}
    )  # Flask settings and the trusted port, as the portal loader provides them
    SecurityMiddleware().apply(app, allowed_ips=list(allowed))  # The portal's own CSRF and IP allowlist
    if proxy:  # Model the portal proxy that rewrites the client address from X-Forwarded-For and Host
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_host=1)  # No X-Forwarded-Proto, so scheme stays real

    @app.get("/csrf")
    def csrf_token() -> str:
        """Hand the test client a CSRF token for its form posts."""
        return generate_csrf()  # Token bound to the test client's session

    limiter = throttle or FixedWindowLoginThrottle(max_failures=5, window=timedelta(minutes=15))  # Default limit
    app.register_blueprint(
        create_operator_blueprint(service, limiter, pending)
    )  # Operator routes, unregistered upstream
    return app


def _csrf(client: Any, environ: dict[str, str], base_url: str = "http://localhost") -> str:
    """Return a fresh CSRF token from the test client, sent from the same peer address and scheme."""
    return client.get("/csrf", environ_base=environ, base_url=base_url).get_data(as_text=True)  # Token


SYNTHETIC_IDENTITY = "synthetic-identity-0001-abcdefghijklmnop"  # Valid shape, synthetic, never a real browser value


def _identify(
    client: Any,
    identity: str = SYNTHETIC_IDENTITY,
    environ: dict[str, str] | None = None,
    base_url: str = "http://localhost",
    headers: dict[str, str] | None = None,
) -> Any:
    """Run the browser identity handshake from the same peer, scheme, and referer as the request that follows it."""
    token = _csrf(client, environ or {}, base_url)  # CSRF token for the same scheme and peer
    return client.post(
        "/operator/identity",
        data={"identity": identity, "csrf_token": token},
        environ_base=environ or {},
        base_url=base_url,
        headers=headers or {},
    )  # The reply carries the identity cookie when the handshake is accepted


def _login(
    client: Any,
    email: str = EMAIL_A,
    password: str = GOOD_PASSWORD,
    cloud: str = CLOUD,
    two_factor: str | None = None,
    peer: str | None = None,
    headers: dict[str, str] | None = None,
    https: bool = False,
) -> Any:
    """Post the login form with a valid CSRF token, from an optional socket peer and scheme."""
    environ: dict[str, str] = {"REMOTE_ADDR": peer} if peer else {}  # Socket peer for this request only
    base_url = "https://portal.example" if https else "http://localhost"  # Scheme that request.is_secure reads
    # A browser sends Referer on an HTTPS form post, and Flask-WTF checks it over HTTPS
    sent_headers = {"Referer": f"{base_url}/operator/login"} if https else {}
    sent_headers.update(headers or {})  # Caller headers, such as a spoofed Host, come last
    _identify(  # The handshake uses the same peer and scheme, and only the referer the login needs
        client,
        environ=environ,
        base_url=base_url,
        headers={"Referer": f"{base_url}/operator/login"} if https else {},
    )
    data = {"email": email, "password": password, "cloud": cloud, "csrf_token": _csrf(client, environ, base_url)}
    if two_factor is not None:  # The optional second-factor code
        data["two_factor"] = two_factor  # Included only when the test supplies one
    return client.post(  # The request carries the scheme in its base URL
        "/operator/login", data=data, environ_base=environ, headers=sent_headers, base_url=base_url
    )


def _test_cookie_name(name: str) -> str:
    """Return a cookie name scoped to the default test portal, unless the caller supplied a scoped name."""
    if name in PORT_SCOPED_COOKIE_NAMES:  # Operator cookies use one name per configured portal port
        return cookie_name_for_port(SYNTHETIC_WEB_PORT, name)  # Match the Flask app's trusted configuration
    return name  # Identity names and explicit cross-port names already carry their port


def _raw_set_cookie(response: Any, name: str) -> str:
    """Return the exact Set-Cookie header name without applying test-portal scoping."""
    for header in response.headers.getlist("Set-Cookie"):  # Every cookie the response sets
        if header.startswith(f"{name}="):  # The named cookie only
            return header  # Its full attribute list
    return ""  # Not set


def _set_cookie(response: Any, name: str) -> str:
    """Return the Set-Cookie header for one cookie in the default test portal."""
    return _raw_set_cookie(response, _test_cookie_name(name))  # Match the configured test port


def _cookie_value(header: str) -> str:
    """Return the value of one Set-Cookie header."""
    return header.split(";", 1)[0].split("=", 1)[1]  # Text between the name and the first attribute


def _deleted(header: str) -> bool:
    """Return True when a Set-Cookie header expires the cookie."""
    return "Max-Age=0" in header  # The cookie is removed by the browser


def _cookie_header(response: Any) -> str:
    """Return the operator session cookie header, or an empty string when none was set."""
    return _set_cookie(response, SESSION_COOKIE_NAME)  # Session cookie only


def _logout(client: Any) -> Any:
    """Post the logout form with a valid CSRF token from the same browser."""
    return client.post("/operator/logout", data={"csrf_token": _csrf(client, {})})  # Ends the live session


def test_loopback_http_login_sets_a_http_only_cookie_without_secure(tmp_path: Path) -> None:
    """A loopback HTTP login works in a browser, and the cookie is not marked Secure over plain HTTP."""
    service = ScriptedService(_mist(mfa_code=None))  # The account has no second factor
    response = _login(_app(service).test_client())  # Plain HTTP from the loopback test client
    assert response.status_code == 200 and response.get_json() == {"ok": True, "reason": "authenticated"}  # Body
    cookie = _cookie_header(response)  # The session cookie
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie and "Path=/" in cookie  # Protective flags
    assert "Secure" not in cookie  # Local HTTP must not receive a Secure cookie, or the browser drops it
    assert _cookie_value(cookie) == SESSION_TOKEN  # The cookie holds only the opaque token


def test_https_login_sets_a_secure_cookie(tmp_path: Path) -> None:
    """Over HTTPS the session cookie carries Secure, with the store lifetime as its Max-Age."""
    service = ScriptedService(_mist(mfa_code=None), ttl_seconds=3600)  # One-hour store lifetime
    client = _app(service).test_client()  # Plain client, the scheme is set per request
    response = _login(client, https=True)  # Password only, over HTTPS
    cookie = _cookie_header(response)  # Session cookie
    assert "Secure" in cookie and "HttpOnly" in cookie and "SameSite=Strict" in cookie  # Protective flags
    assert "Max-Age=3600" in cookie  # The browser drops the cookie when the store ends the session


def test_failed_login_sets_no_session_cookie_and_returns_a_fixed_reason(tmp_path: Path) -> None:
    """A refused password returns one fixed reason, and no session cookie is set."""
    response = _login(_app(ScriptedService(_mist())).test_client(), password=WRONG_PASSWORD)  # Wrong password
    assert response.status_code == 401 and response.get_json() == {"ok": False, "reason": "login_rejected"}
    assert _cookie_header(response) == ""  # No session cookie on failure
    assert WRONG_PASSWORD not in response.get_data(as_text=True)  # The password is not echoed


@pytest.mark.parametrize(
    ("peer", "headers"),
    [
        (REMOTE_PEER, None),  # A remote socket peer over plain HTTP
        (REMOTE_PEER, {"Host": "localhost", "X-Forwarded-For": "127.0.0.1"}),  # Headers claim loopback
    ],
)
def test_remote_plain_http_is_refused_before_any_service_call(peer: str, headers: dict[str, str] | None) -> None:
    """A credential POST from a non-loopback peer over HTTP is refused, and the Host header cannot change that."""
    service = ScriptedService(_mist())  # Would accept the password if it were reached
    client = _app(service, allowed=(LOOPBACK_NETWORK, REMOTE_NETWORK)).test_client()  # Allowlist admits the peer
    response = _login(client, peer=peer, headers=headers)  # Credential POST from the remote peer
    assert response.status_code == 403 and response.get_json() == {"ok": False, "reason": "transport_insecure"}
    assert service.calls == []  # No worker or service call was made
    assert _cookie_header(response) == ""  # No session cookie
    assert response.headers["Cache-Control"] == "no-store"  # Refusals are not cached either


def test_forwarded_for_cannot_grant_loopback_when_proxy_fix_rewrites_the_peer() -> None:
    """ProxyFix rewrites REMOTE_ADDR from X-Forwarded-For. The refusal still uses the real socket peer."""
    service = ScriptedService(_mist())  # Must stay uncalled
    app = _app(service, allowed=(LOOPBACK_NETWORK, REMOTE_NETWORK), proxy=True)  # Proxy rewrite is active
    response = _login(app.test_client(), peer=REMOTE_PEER, headers={"X-Forwarded-For": "127.0.0.1"})  # Spoof attempt
    assert response.status_code == 403 and response.get_json()["reason"] == "transport_insecure"  # Refused
    assert service.calls == []  # The spoofed loopback address reached no worker


def test_loopback_socket_peer_stays_allowed_when_proxy_fix_rewrites_the_address() -> None:
    """A loopback socket peer is still loopback after ProxyFix rewrites REMOTE_ADDR to a forwarded address."""
    service = ScriptedService(_mist())  # Reached, because the real peer is loopback
    app = _app(service, allowed=(LOOPBACK_NETWORK, REMOTE_NETWORK), proxy=True)  # Proxy rewrite is active
    response = _login(app.test_client(), headers={"X-Forwarded-For": REMOTE_PEER}, password=WRONG_PASSWORD)
    assert response.status_code == 401 and response.get_json()["reason"] == "login_rejected"  # Not transport-refused
    assert len(service.calls) == 1  # The original loopback peer was allowed through


def test_remote_https_login_is_allowed() -> None:
    """HTTPS is protected transport for any peer that the portal allowlist admits."""
    service = ScriptedService(_mist(mfa_code=None))  # Password accepted, no second factor
    app = _app(service, allowed=(LOOPBACK_NETWORK, REMOTE_NETWORK))  # The remote peer is on the allowlist
    client = app.test_client()  # HTTPS is set per request
    response = _login(client, peer=REMOTE_PEER, https=True)  # Remote peer over HTTPS
    assert response.status_code == 200 and "Secure" in _cookie_header(response)  # Allowed, cookie is Secure


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("127.0.0.1", True),  # IPv4 loopback
        ("127.255.0.9", True),  # Whole 127.0.0.0/8 block
        ("::1", True),  # IPv6 loopback
        ("::ffff:127.0.0.1", True),  # IPv4-mapped loopback
        ("203.0.113.9", False),  # Documentation remote address
        ("::ffff:203.0.113.9", False),  # Mapped remote address
        ("localhost", False),  # A name is never loopback on its own
        ("", False),  # Missing address fails closed
    ],
)
def test_loopback_check_accepts_only_loopback_addresses(address: str, expected: bool) -> None:
    """Only a real loopback address passes the loopback check."""
    assert is_loopback_address(address) is expected  # Exact result per input


def test_socket_peer_uses_the_proxy_fix_original_address() -> None:
    """The socket peer is the address that ProxyFix saved, and REMOTE_ADDR is the fallback without ProxyFix."""
    rewritten = {"REMOTE_ADDR": REMOTE_PEER, "werkzeug.proxy_fix.orig": {"REMOTE_ADDR": "127.0.0.1"}}  # Rewritten
    assert socket_peer_address(rewritten) == "127.0.0.1"  # The saved socket peer wins
    assert socket_peer_address({"REMOTE_ADDR": REMOTE_PEER}) == REMOTE_PEER  # No ProxyFix, no saved value


@pytest.mark.parametrize("cloud", ["api.evil.example", "API.MIST.COM", "api.mist.com.", "", "api.mistsys.com"])
def test_a_cloud_outside_the_catalog_is_refused_before_any_worker(cloud: str) -> None:
    """Only exact catalog hosts reach the worker. Case, trailing dots, and other hosts are refused."""
    service = ScriptedService(_mist())  # Must stay uncalled
    response = _login(_app(service).test_client(), cloud=cloud)  # Non-catalog cloud
    assert response.status_code == 400 and response.get_json() == {"ok": False, "reason": "cloud_rejected"}
    assert service.calls == []  # No worker was started


def test_a_missing_cloud_field_is_refused_as_cloud_rejected() -> None:
    """A form without a cloud is refused, because the cloud is required and never guessed."""
    service = ScriptedService(_mist())  # Must stay uncalled
    app = _app(service)  # Real blueprint
    client = app.test_client()  # Client with a session for the CSRF token
    data = {"email": EMAIL_A, "password": GOOD_PASSWORD, "csrf_token": _csrf(client, {})}  # No cloud field
    response = client.post("/operator/login", data=data)  # Post without the cloud
    assert response.status_code == 400 and response.get_json()["reason"] == "cloud_rejected"  # Refused
    assert service.calls == []  # No fallback region was tried


@pytest.mark.parametrize("cloud", [CLOUD, OTHER_CLOUD])
def test_the_selected_catalog_host_is_passed_explicitly_to_the_service(cloud: str) -> None:
    """The chosen host is passed as cloud_host, and another region is never substituted."""
    service = ScriptedService(_mist(mfa_code=None))  # Password accepted
    response = _login(_app(service).test_client(), cloud=cloud)  # Selected region
    assert response.status_code == 200  # Login accepted
    assert service.calls[0]["cloud_host"] == cloud  # The exact selected host reached the service


@pytest.mark.parametrize(
    ("email", "password", "reason"),
    [
        ("", GOOD_PASSWORD, "credentials_missing"),  # Empty email
        ("   ", GOOD_PASSWORD, "credentials_missing"),  # Blank email after trimming
        (EMAIL_A, "", "credentials_missing"),  # Empty password
        ("x" * 400 + "@example.com", GOOD_PASSWORD, "invalid_input"),  # Oversized email
        ("no-at-sign.example.com", GOOD_PASSWORD, "invalid_input"),  # Not an email shape
        ("a@@b.c", GOOD_PASSWORD, "invalid_input"),
        ("a@.b", GOOD_PASSWORD, "invalid_input"),
        ("a@b.", GOOD_PASSWORD, "invalid_input"),
        ("a b@c.d", GOOD_PASSWORD, "invalid_input"),
        ("a@b\u00a0.c", GOOD_PASSWORD, "invalid_input"),
        ("a@" + "!" * 318, GOOD_PASSWORD, "invalid_input"),
        (EMAIL_A, "p" * 1025, "invalid_input"),  # Oversized password
    ],
)
def test_invalid_login_input_is_rejected_before_any_worker(email: str, password: str, reason: str) -> None:
    """Each bad field returns its fixed reason and starts no worker."""
    service = ScriptedService(_mist())  # Must stay uncalled
    response = _login(_app(service).test_client(), email=email, password=password)  # Bad field
    assert response.status_code == 400 and response.get_json() == {"ok": False, "reason": reason}  # Fixed reason
    assert service.calls == []  # No worker was started for bad input


@pytest.mark.parametrize(
    "email",
    [" a@b.c ", "a@..b", "a@b..", "a!@b!.c!", "\u00fc@\u4f8b.\u6d4b\u8bd5", "a@" + "!" * 315 + ".xx"],
)
def test_linear_email_validation_preserves_existing_accepted_shapes(email: str) -> None:
    """Keep accepted shapes and the 320-character boundary unchanged without pattern backtracking."""
    service = ScriptedService(_mist(mfa_code=None))
    response = _login(_app(service).test_client(), email=email)
    assert response.status_code == 200 and response.get_json()["reason"] == "authenticated"
    assert len(service.calls) == 1 and service.calls[0]["email"] == email.strip()


@pytest.mark.parametrize("two_factor", ["12", "12ab34", "1" * 17])
def test_a_malformed_second_factor_code_is_refused_before_any_worker(two_factor: str) -> None:
    """A code must be 4 to 16 digits. Anything else is refused without a Mist call."""
    service = ScriptedService(_mist())  # Must stay uncalled
    response = _login(_app(service).test_client(), two_factor=two_factor)  # Malformed code
    assert response.status_code == 400 and response.get_json()["reason"] == "invalid_input"  # Refused
    assert service.calls == []  # No code reached the worker


def test_name_limit_refuses_the_sixth_attempt_and_allows_the_fifth() -> None:
    """Five failures per login name are allowed. The sixth attempt is refused before any worker starts."""
    service = ScriptedService(_mist())  # Every attempt is a wrong password
    client = _app(service).test_client()  # One browser for the whole run
    statuses = [_login(client, password=WRONG_PASSWORD).status_code for _ in range(6)]  # Six wrong attempts
    assert statuses == [401, 401, 401, 401, 401, 429]  # Exact boundary of DM-L1
    assert _login(client).get_json() == {"ok": False, "reason": "rate_limited"}  # Still refused, fixed reason
    assert len(service.calls) == 5  # The refused attempts never reached the service


def test_name_limit_is_case_insensitive_and_shared_across_browsers() -> None:
    """The same login name in another letter case shares the limit, from another browser."""
    service = ScriptedService(_mist())  # Every attempt is refused
    app = _app(service)  # One app, two browsers
    first, second = app.test_client(), app.test_client()  # Two separate cookie jars
    for _ in range(3):  # Three failures from the first browser
        _login(first, email=EMAIL_A, password=WRONG_PASSWORD)  # Counted against the name
    for _ in range(2):  # Two failures from the second browser, with a different letter case
        _login(second, email=EMAIL_A.upper(), password=WRONG_PASSWORD)  # Same name, other case
    assert _login(second, email=EMAIL_A).status_code == 429  # The fifth failure is reached by the name


def test_address_limit_refuses_across_names_and_ignores_rotated_forwarded_for() -> None:
    """Twenty failures per address is the limit. Rotating X-Forwarded-For does not reset the count."""
    service = ScriptedService(_mist())  # Every attempt is refused
    throttle = FixedWindowLoginThrottle(max_failures=5, window=timedelta(minutes=15), max_address_failures=3)
    app = _app(service, throttle=throttle, allowed=(LOOPBACK_NETWORK,), proxy=True)  # Proxy rewrite is active
    client = app.test_client()  # One socket peer, whatever the header says
    names = [f"op{index}@example.com" for index in range(4)]  # Four different names, so only the address counts
    statuses = [
        _login(client, email=name, password=WRONG_PASSWORD, headers={"X-Forwarded-For": f"127.0.0.{index + 2}"})
        for index, name in enumerate(names)
    ]  # Forwarded address changes on every attempt
    assert [response.status_code for response in statuses] == [401, 401, 401, 429]  # Fourth is refused
    assert statuses[3].get_json()["reason"] == "rate_limited"  # Fixed reason
    assert len(service.calls) == 3  # The refused attempt reached no worker


def test_a_success_clears_the_failure_count_for_the_name() -> None:
    """After a success, the name gets its full allowance of failures again."""
    service = ScriptedService(_mist(mfa_code=None))  # Right password succeeds, wrong one fails
    client = _app(service).test_client()  # One browser
    assert [_login(client, password=WRONG_PASSWORD).status_code for _ in range(4)] == [401, 401, 401, 401]
    assert _login(client).status_code == 200  # Success clears the four failures
    assert _logout(client).status_code == 200  # The browser must sign out before it tries again
    assert [_login(client, password=WRONG_PASSWORD).status_code for _ in range(5)] == [401] * 5  # Full allowance
    assert _login(client, password=WRONG_PASSWORD).status_code == 429  # The sixth failure after the clear


def test_the_name_limit_window_ends_after_fifteen_minutes() -> None:
    """A refused login name is allowed again once its fixed window has passed."""
    clock = FakeClock()  # Controls the window
    throttle = FixedWindowLoginThrottle(max_failures=5, window=timedelta(seconds=FIFTEEN_MINUTES), clock=clock)
    service = ScriptedService(_mist())  # Every attempt is refused
    client = _app(service, throttle=throttle).test_client()  # Limited by the fake clock
    for _ in range(5):  # Reach the limit
        _login(client, password=WRONG_PASSWORD)  # Counted against the name
    assert _login(client, password=WRONG_PASSWORD).status_code == 429  # Still inside the window
    clock.advance(FIFTEEN_MINUTES)  # The window ends
    assert _login(client, password=WRONG_PASSWORD).status_code == 401  # Allowed again


def test_concurrent_attempts_cannot_exceed_the_limit_while_they_run() -> None:
    """Running attempts count toward the limit, so parallel requests cannot all pass the check."""
    throttle = FixedWindowLoginThrottle(max_failures=2, window=timedelta(minutes=15))  # Two per name
    with ExitStack() as stack:  # Hold every reservation open, as parallel requests would
        tickets = [stack.enter_context(throttle.attempt("name-digest", "address-digest")) for _ in range(5)]
    admitted = [ticket for ticket in tickets if ticket is not None]  # Reservations that were granted
    assert len(admitted) == 2  # Exactly the limit, not one more


def test_an_attempt_that_raises_still_counts_as_a_failure() -> None:
    """A worker error ends the attempt as a failure, so the slot is released without an extra free pass."""
    throttle = FixedWindowLoginThrottle(max_failures=1, window=timedelta(minutes=15))  # One failure allowed
    with pytest.raises(RuntimeError):  # The worker call fails unexpectedly
        with throttle.attempt("name-digest", "address-digest") as ticket:  # Reserved slot
            assert isinstance(ticket, AttemptTicket)  # The first attempt is admitted with a ticket
            assert (ticket.name_key, ticket.address_key) == ("name-digest", "address-digest")  # Keys of this request
            raise RuntimeError("synthetic worker error")  # Leaves the block without an outcome
    with throttle.attempt("name-digest", "address-digest") as ticket:  # Next attempt
        assert ticket is None  # The earlier failure reached the limit


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"max_failures": 0}, "max_failures"),  # Below DM-L1 bounds
        ({"max_failures": 21}, "max_failures"),  # Above DM-L1 bounds
        ({"max_address_failures": 201}, "max_address_failures"),  # Above DM-L2 bounds
        ({"max_keys": 99}, "max_keys"),  # Below DM-L6 bounds
    ],
)
def test_throttle_refuses_limits_outside_the_documented_bounds(kwargs: dict[str, int], message: str) -> None:
    """A limit outside its documented range is refused when the throttle is built."""
    with pytest.raises(ValueError, match=message):  # Named limit only
        FixedWindowLoginThrottle(**{"max_failures": 5, "window": timedelta(minutes=15), **kwargs})


def test_throttle_refuses_a_window_outside_sixty_to_3600_seconds() -> None:
    """The window must be between one minute and one hour."""
    with pytest.raises(ValueError, match="window"):  # Thirty seconds is too short
        FixedWindowLoginThrottle(max_failures=5, window=timedelta(seconds=30))


def test_throttle_tables_stay_bounded_and_purge_ended_windows() -> None:
    """The tables never hold more keys than the bound, and an ended window is removed on the next attempt."""
    clock = FakeClock()  # Controls expiry
    throttle = FixedWindowLoginThrottle(
        max_failures=5, window=timedelta(seconds=60), clock=clock, max_address_failures=200, max_keys=100
    )
    for index in range(150):  # More distinct names than the table holds
        with throttle.attempt(f"name-{index}", "address-shared") as ticket:  # One failure per name
            assert isinstance(ticket, AttemptTicket)  # Every name is admitted with a ticket
            assert ticket.name_key == f"name-{index}"  # The ticket belongs to this name, not another
    assert throttle.tracked_keys()[0] <= 100  # The oldest windows were evicted
    clock.advance(61)  # Every window has ended
    with throttle.attempt("name-new", "address-shared") as ticket:  # A new attempt runs the purge
        assert isinstance(ticket, AttemptTicket)  # Admitted with a ticket
        assert ticket.name_key == "name-new" and ticket.address_key == "address-shared"  # Keys of the new attempt
        ticket.outcome = AttemptOutcome.SUCCESS  # Clears its own window on release
    assert throttle.tracked_keys() == (0, 0)  # Only ended and empty windows remain, so nothing is held


def test_pending_store_holds_at_most_one_hundred_records() -> None:
    """The pending table is bounded, and the oldest record leaves first."""
    store = PendingSignInStore(max_records=100)  # DM-L5 default
    tokens = [store.issue(name_digest(f"op{index}@example.com"), CLOUD) for index in range(105)]  # Five too many
    assert store.tracked_count() == 100  # The bound holds
    assert store.find(tokens[0]) is None  # The oldest record was removed
    newest = store.find(tokens[-1])  # The record for the last token issued
    assert isinstance(newest, PendingSignIn)  # The newest record is kept as a pending sign-in
    assert newest.name_digest == name_digest("op104@example.com") and newest.cloud == CLOUD  # Its own login and host


def test_a_pending_record_expires_after_five_minutes() -> None:
    """A pending record is removed when its lifetime ends, and an expired record never matches."""
    clock = FakeClock()  # Controls expiry
    store = PendingSignInStore(clock=clock)  # Same clock for the record
    token = store.issue(name_digest(EMAIL_A), CLOUD)  # Created now
    clock.advance(FIVE_MINUTES - 1)  # One second before the end
    live = store.find(token)  # The record one second before its end
    assert isinstance(live, PendingSignIn)  # Still live as a pending sign-in
    assert live.name_digest == name_digest(EMAIL_A) and live.wrong_code_count == 0  # Fresh record for this login
    clock.advance(1)  # The lifetime ends
    assert store.find(token) is None  # Expired, and removed
    assert store.tracked_count() == 0  # Nothing is held


def test_missing_or_empty_pending_token_matches_no_record_and_reserves_no_code_slot() -> None:
    """A missing or empty pending cookie matches no record, so a code post cannot use a slot."""
    store = PendingSignInStore()  # Real store with one live record
    store.issue(name_digest(EMAIL_A), CLOUD)  # A live record that no empty token may reach
    assert store.find(None) is None and store.find("") is None  # Neither missing nor empty token matches
    with store.code_attempt("") as attempt:  # A code post with an empty pending cookie
        assert attempt is None  # Refused before any code is counted
    assert store.tracked_count() == 1  # The live record is untouched


def test_an_empty_environment_has_no_peer_and_is_not_loopback() -> None:
    """An empty request environment has no socket peer, so the loopback check fails closed."""
    peer = socket_peer_address({})  # No REMOTE_ADDR and no proxy record
    assert peer == ""  # The peer is empty text, not a guessed address
    assert is_loopback_address(peer) is False  # An empty peer never counts as loopback


def test_a_second_factor_code_slot_is_limited_while_attempts_run() -> None:
    """One code step runs at a time, so a parallel code is refused and never shares the worker of a session."""
    store = PendingSignInStore()  # Default clock is fine for this check
    token = store.issue(name_digest(EMAIL_A), CLOUD, "synthetic-challenge")  # One pending sign-in
    with ExitStack() as stack:  # Hold every code slot open
        slots = [stack.enter_context(store.code_attempt(token)) for _ in range(4)]  # Four parallel codes
    assert sum(slot is not None for slot in slots) == 1  # Only the first runs, the rest are busy


def test_the_third_wrong_code_ends_the_pending_sign_in_and_refuses_the_name() -> None:
    """The last allowed wrong code removes the record and refuses the name for the lock window."""
    clock = FakeClock()  # Controls the lock window
    store = PendingSignInStore(clock=clock)  # Same clock for the lock
    digest = name_digest(EMAIL_A)  # The login name
    token = store.issue(digest, CLOUD)  # One pending sign-in
    outcomes = []  # Whether each wrong code ended the sign-in
    for number in range(3):  # Three wrong codes in a row
        record = store.find(token)  # The record before this code
        assert isinstance(record, PendingSignIn) and record.wrong_code_count == number  # Count equals codes refused
        with store.code_attempt(token) as attempt:  # One code slot
            assert isinstance(attempt, CodeAttempt)  # Each code is admitted with a slot
            attempt.wrong = True  # Mist refused the code
        outcomes.append(attempt.limit_reached)  # Read after the release
    assert outcomes == [False, False, True]  # Only the third ends it
    assert store.find(token) is None  # The pending record is gone
    assert store.is_name_locked(digest) is True  # The name is refused
    clock.advance(FIFTEEN_MINUTES)  # The lock window ends
    assert store.is_name_locked(digest) is False  # Allowed again


def test_a_pending_sign_in_is_created_on_mfa_and_its_cookie_holds_only_a_token(tmp_path: Path) -> None:
    """Mist asks for a code. The browser gets a pending cookie, and the cookie holds no secret."""
    service = ScriptedService(_mist())  # The account asks for a code
    response = _login(_app(service).test_client())  # Password only
    assert response.status_code == 401 and response.get_json() == {"ok": False, "reason": "mfa_required"}
    pending = _set_cookie(response, PENDING_COOKIE_NAME)  # The pending cookie
    assert "HttpOnly" in pending and "SameSite=Strict" in pending and "Max-Age=300" in pending  # Attributes
    assert "Secure" not in pending  # Plain HTTP over loopback
    token = _cookie_value(pending)  # The opaque pending token
    assert token not in (GOOD_PASSWORD, EMAIL_A) and len(token) >= 40  # Random token, no secret inside
    assert _cookie_header(response) == ""  # No session is created while the second factor is open


def test_the_code_with_a_matching_pending_record_completes_the_sign_in() -> None:
    """The password and the current code, sent from the same browser, end in a session and no pending cookie."""
    service = ScriptedService(_mist())  # Needs a code
    client = _app(service).test_client()  # One browser that keeps the pending cookie
    assert _login(client).status_code == 401  # Step one opens the pending sign-in
    response = _login(client, two_factor=MFA_CODE)  # Step two sends the code only
    assert response.status_code == 200 and response.get_json() == {"ok": True, "reason": "authenticated"}  # Done
    assert _cookie_value(_cookie_header(response)) == SESSION_TOKEN  # The session token is set
    assert _deleted(_set_cookie(response, PENDING_COOKIE_NAME))  # The pending cookie is cleared
    assert service.calls[-1]["step"] == "code" and service.calls[-1]["password"] is None  # No second password


def test_a_code_with_no_pending_record_is_never_sent_to_mist() -> None:
    """A code from a browser with no pending record is refused, so Mist sees nothing."""
    service = ScriptedService(_mist())  # Would accept the code if it were sent
    response = _login(_app(service).test_client(), two_factor=MFA_CODE)  # Fresh browser, code included
    assert service.calls == []  # No Mist call of any kind
    assert response.status_code == 401 and response.get_json()["reason"] == "session_not_found"  # Start again


def test_another_browser_cannot_use_a_pending_sign_in_it_did_not_open() -> None:
    """Browser B cannot finish browser A's pending sign-in. A's sign-in still works afterwards."""
    service = ScriptedService(_mist())  # Needs the code
    app = _app(service)  # One app, two browsers
    first, second = app.test_client(), app.test_client()  # Two cookie jars
    assert _login(first).status_code == 401  # A opens its pending sign-in
    response_b = _login(second, two_factor=MFA_CODE)  # B sends the code without A's cookie
    assert [call["step"] for call in service.calls] == ["password"]  # The code never reached Mist for B
    assert response_b.get_json()["reason"] == "session_not_found"  # B must start its own sign-in
    assert _login(first, two_factor=MFA_CODE).status_code == 200  # A still completes its own sign-in


def test_a_pending_sign_in_expires_after_five_minutes_and_its_challenge_is_released() -> None:
    """After five minutes the pending record is gone, its worker is released, and the next code is refused."""
    clock = FakeClock()  # Controls the pending lifetime
    store = PendingSignInStore(clock=clock)  # Same clock for the record
    service = ScriptedService(_mist())  # Needs a code
    client = _app(service, pending=store).test_client()  # One browser
    assert _login(client).status_code == 401  # Opens the pending sign-in
    clock.advance(FIVE_MINUTES)  # The lifetime ends
    response = _login(client, two_factor=MFA_CODE)  # Late code
    assert service.released == [1]  # The expired challenge released its worker
    assert all(call["step"] != "code" for call in service.calls)  # The code never reached Mist
    assert response.status_code == 401 and response.get_json()["reason"] == "session_not_found"


def test_a_wrong_code_keeps_the_pending_sign_in_until_the_third_wrong_code() -> None:
    """Two wrong codes keep the pending sign-in open. The third ends it and refuses the name."""
    service = ScriptedService(_mist())  # Needs MFA_CODE
    client = _app(service).test_client()  # One browser
    _login(client)  # Opens the pending sign-in
    wrong = [_login(client, two_factor=code) for code in ("111111", "222222")]  # Two wrong codes
    assert [response.get_json()["reason"] for response in wrong] == ["code_not_confirmed", "code_not_confirmed"]
    assert all(not _deleted(_set_cookie(response, PENDING_COOKIE_NAME)) for response in wrong)  # Still open
    third = _login(client, two_factor="333333")  # The third wrong code
    assert third.status_code == 429 and third.get_json() == {"ok": False, "reason": "second_factor_limited"}
    assert _deleted(_set_cookie(third, PENDING_COOKIE_NAME))  # The pending cookie is cleared


def test_a_refused_name_gets_second_factor_limited_until_the_lock_window_ends() -> None:
    """After the wrong-code limit, the same name is refused for fifteen minutes with no worker call."""
    clock = FakeClock()  # One clock for the store and the throttle
    store = PendingSignInStore(clock=clock)  # Lock window
    throttle = FixedWindowLoginThrottle(max_failures=5, window=timedelta(seconds=FIFTEEN_MINUTES), clock=clock)
    service = ScriptedService(_mist())  # Needs MFA_CODE
    client = _app(service, throttle=throttle, pending=store).test_client()  # One browser
    _login(client)  # Opens the pending sign-in
    for code in ("111111", "222222", "333333"):  # Three wrong codes
        _login(client, two_factor=code)  # Each one counted
    calls_before = len(service.calls)  # Worker calls before the refused attempt
    refused = _login(client)  # Password only, inside the lock window
    assert refused.status_code == 429 and refused.get_json()["reason"] == "second_factor_limited"
    assert len(service.calls) == calls_before  # No worker call while refused
    clock.advance(FIFTEEN_MINUTES)  # Lock window ends
    assert _login(client).status_code == 401  # The name is allowed to start again


def test_a_code_step_never_sends_a_password_even_when_one_is_posted() -> None:
    """A password posted with a live challenge is ignored, so Mist receives only the code."""
    service = ScriptedService(_mist())  # Needs MFA_CODE
    client = _app(service).test_client()  # One browser
    _login(client)  # Opens the pending sign-in
    response = _login(client, password=WRONG_PASSWORD, two_factor=MFA_CODE)  # A stale password is posted too
    assert response.get_json()["reason"] == "authenticated"  # The code alone completes the sign-in
    assert service.calls[-1]["step"] == "code" and service.calls[-1]["password"] is None  # Never sent


def test_a_wrong_code_counts_toward_the_limit_and_a_password_is_never_involved() -> None:
    """Two wrong codes keep the challenge open, and the third ends it with the limit reason."""
    service = ScriptedService(_mist())  # Needs MFA_CODE
    client = _app(service).test_client()  # One browser
    _login(client)  # Opens the pending sign-in
    wrong = [_login(client, two_factor=code).get_json()["reason"] for code in ("111111", "222222")]  # Two codes
    assert wrong == ["code_not_confirmed", "code_not_confirmed"]  # Still open after two unconfirmed codes
    assert _login(client, two_factor="333333").status_code == 429  # Third wrong code ends it


def test_code_cleanup_retry_does_not_consume_the_login_limit() -> None:
    """A cleanup retry handle does not count as a credential failure against the operator."""

    def respond(call: dict[str, Any]) -> OpenedSession:
        """Return a challenge for the password and an unknown code result when cleanup fails."""
        if call["step"] == "code":  # The worker cannot confirm the code result after cleanup fails
            return OpenedSession(False, REASON_CLEANUP_FAILED, retry_token="synthetic-cleanup-retry")
        return OpenedSession(False, "mfa_required")  # The next password request must reach the service

    throttle = FixedWindowLoginThrottle(max_failures=1, window=timedelta(minutes=15))  # One credential failure
    service = ScriptedService(respond)  # Only synthetic replies
    client = _app(service, throttle=throttle).test_client()  # One browser with the strict limit
    assert _login(client).get_json()["reason"] == "mfa_required"  # Start the original challenge
    cleanup = _login(client, two_factor=MFA_CODE)  # The code call cannot confirm because cleanup failed
    assert cleanup.get_json()["reason"] == REASON_CLEANUP_FAILED  # The browser receives a retry handle
    retry = _login(client)  # A fresh password step must not be rate-limited by cleanup
    assert retry.status_code == 401 and retry.get_json()["reason"] == "mfa_required"
    assert service.calls[-1]["step"] == "password"  # The retry reached the scripted service


def test_a_different_login_name_on_the_pending_cookie_releases_the_challenge_and_sends_no_code() -> None:
    """The pending record belongs to one login name. Another name ends that challenge and sends no code."""
    service = ScriptedService(_mist())  # Needs MFA_CODE
    client = _app(service).test_client()  # One browser
    _login(client, email=EMAIL_A)  # Opens the pending sign-in for EMAIL_A in this browser
    response = _login(client, email=EMAIL_B, two_factor=MFA_CODE)  # Different name, same cookie
    assert response.get_json()["reason"] == "session_not_found"  # No challenge matches this name
    assert service.released == [1]  # The earlier challenge released its worker
    assert all(call["step"] != "code" for call in service.calls)  # The code never reached Mist


def test_a_different_cloud_on_the_pending_cookie_releases_the_challenge_and_sends_no_code() -> None:
    """The pending record belongs to one cloud. Another cloud ends that challenge and sends no code."""
    service = ScriptedService(_mist())  # Needs MFA_CODE
    client = _app(service).test_client()  # One browser
    _login(client)  # Pending for CLOUD
    response = _login(client, cloud=OTHER_CLOUD, two_factor=MFA_CODE)  # Same name, other region
    assert response.get_json()["reason"] == "session_not_found"  # No challenge matches this cloud
    assert service.released == [1]  # The challenge for the first cloud released its worker
    assert all(call["step"] != "code" for call in service.calls)  # No code for another region


def test_a_forged_pending_cookie_sends_no_code() -> None:
    """A pending cookie that the server never issued matches nothing, so the code is dropped."""
    service = ScriptedService(_mist())  # Would accept the code
    client = _app(service).test_client()  # One browser
    client.set_cookie(
        _test_cookie_name(PENDING_COOKIE_NAME), "forged-pending-token-value"
    )  # A value the store never issued
    response = _login(client, two_factor=MFA_CODE)  # Code with the forged cookie
    assert all(call["step"] != "code" for call in service.calls)  # The code never left the portal
    assert response.get_json()["reason"] == "session_not_found"  # Start again


def test_logout_ends_the_session_and_any_pending_sign_in_and_clears_both_cookies() -> None:
    """Logout reaches the service and clears the session and the pending cookies."""
    service = ScriptedService(_mist(mfa_code=None))  # Password accepted, no MFA
    app = _app(service)  # Real blueprint with a scripted service
    client = app.test_client()  # One browser
    _login(client)  # Session created
    response = client.post("/operator/logout", data={"csrf_token": _csrf(client, {})})  # Logout with CSRF
    assert response.status_code == 200 and response.get_json() == {"ok": True, "reason": "logged_out"}
    assert _deleted(_set_cookie(response, SESSION_COOKIE_NAME))  # Session cookie cleared
    assert _deleted(_set_cookie(response, PENDING_COOKIE_NAME))  # Pending cookie cleared
    assert service.closed == [SESSION_TOKEN]  # The service received the session token from the cookie


def test_every_blueprint_reply_is_no_store_including_refusals() -> None:
    """Success, failure, transport refusal, and CSRF refusal all carry no-store.

    The portal allowlist refusal comes from SecurityMiddleware, before this blueprint runs, so it is not covered.
    """
    service = ScriptedService(_mist(mfa_code=None))  # Simple account
    app = _app(service, allowed=(LOOPBACK_NETWORK, REMOTE_NETWORK))  # Remote peer on the allowlist
    client = app.test_client()  # Loopback browser
    replies = [
        _login(client, password=WRONG_PASSWORD),  # Failure, before this browser holds a session
        _login(client),  # Success
        _login(client, peer=REMOTE_PEER),  # Transport refusal, checked before the live-session rule
        client.post("/operator/login", data={"email": EMAIL_A}),  # CSRF refusal
    ]
    assert [reply.status_code for reply in replies] == [401, 200, 403, 400]  # Each refusal path
    for index, reply in enumerate(replies):  # Each reply is checked on its own
        assert reply.headers.get("Cache-Control") == "no-store", f"reply {index} lacks no-store"  # Named on failure


def test_no_secret_reaches_a_reply_a_cookie_body_or_a_log(caplog: pytest.LogCaptureFixture) -> None:
    """The password, the code, the email, and the tokens never appear in a body or a log line."""
    caplog.set_level(logging.DEBUG)  # Capture every log line, including the debug lines
    service = ScriptedService(_mist())  # Full flow: wrong password, code, and success
    client = _app(service).test_client()  # One browser
    replies = [
        _login(client, password=WRONG_PASSWORD),  # Wrong password
        _login(client),  # Password step, pending opens
        _login(client, two_factor="111111"),  # Wrong code
        _login(client, two_factor=MFA_CODE),  # Right code, success
        client.post("/operator/logout", data={"csrf_token": _csrf(client, {})}),  # Logout
    ]
    bodies = " ".join(reply.get_data(as_text=True) for reply in replies)  # Every response body
    cookies = " ".join(header for reply in replies for header in reply.headers.getlist("Set-Cookie"))  # Cookies
    logs = " ".join(record.getMessage() for record in caplog.records)  # Every log line
    for marker in (WRONG_PASSWORD, GOOD_PASSWORD, MFA_CODE, "111111", EMAIL_A, RAW_MARKER):  # Planted secrets
        assert marker not in bodies and marker not in logs  # Never in a reply body or a log
        assert marker not in cookies  # Never in a cookie
    assert SESSION_TOKEN not in bodies and SESSION_TOKEN not in logs  # The session token stays in its cookie


def test_only_the_two_post_routes_exist_and_the_sites_read_is_gone(tmp_path: Path) -> None:
    """The blueprint exposes login and logout as POST only. The old sites read is not registered."""
    app = _app(ScriptedService(_mist()))  # Blueprint registered on the test app
    operator_rules = [rule for rule in app.url_map.iter_rules() if rule.rule.startswith("/operator")]  # Our rules
    methods = {(rule.rule, method) for rule in operator_rules for method in rule.methods - {"HEAD", "OPTIONS"}}
    assert methods == {  # The handshake route is the third and only other POST route
        ("/operator/login", "POST"),
        ("/operator/logout", "POST"),
        ("/operator/identity", "POST"),
    }  # Exactly three POST routes
    assert app.test_client().get(f"/operator/orgs/{ORG_A}/sites").status_code == 404  # Not registered


def test_get_on_the_login_route_is_not_allowed() -> None:
    """Login accepts POST only, so a GET cannot start a worker."""
    service = ScriptedService(_mist())  # Must stay uncalled
    response = _app(service).test_client().get("/operator/login")  # GET attempt
    assert response.status_code == 405 and service.calls == []  # Refused before any call


def test_registration_is_blocked_without_a_login_throttle() -> None:
    """The blueprint refuses to build its routes until login throttling is supplied."""
    with pytest.raises(RegistrationBlocked):  # No throttle means no limit on password guessing
        create_operator_blueprint(ScriptedService(_mist()), None)


def test_the_parent_positional_calls_still_build_the_blueprint() -> None:
    """The licensing hook passes the throttle and the service by position, and that must keep working."""
    limiter = FixedWindowLoginThrottle(5, timedelta(minutes=15))  # Positional constructor used by the parent
    blueprint = create_operator_blueprint(ScriptedService(_mist()), limiter)  # Positional blueprint call
    assert blueprint.name == "operator_auth" and blueprint.url_prefix == "/operator"  # Same blueprint identity


@pytest.mark.parametrize(
    ("ttl_field", "expected_max_age"),
    [
        (900, 900),  # Profile-capped lifetime from the session service wins
        (None, 28800),  # Explicit None falls back to the store lifetime
        (0, 28800),  # A non-positive value is not a lifetime
        (True, 28800),  # A boolean is not a whole number of seconds
        ("600", 28800),  # Text is not a lifetime
    ],
)
def test_session_cookie_max_age_uses_the_effective_ttl_and_falls_back_otherwise(
    ttl_field: object, expected_max_age: int
) -> None:
    """The cookie lifetime is the positive effective TTL from the reply, else the store lifetime."""
    stub = SimpleNamespace(ok=True, reason="authenticated", token=SESSION_TOKEN, ttl_seconds=ttl_field)  # Reply stub
    service = ScriptedService(lambda call: stub, ttl_seconds=28800)  # Store lifetime is the fallback
    response = _login(_app(service).test_client())  # Password accepted
    assert response.status_code == 200  # Login succeeded
    assert f"Max-Age={expected_max_age}" in _cookie_header(response)  # Cookie matches the effective lifetime


def test_session_cookie_max_age_falls_back_for_a_reply_without_ttl_field() -> None:
    """An older reply that has no ttl_seconds attribute still sets the store lifetime cookie."""
    service = ScriptedService(_mist(mfa_code=None), ttl_seconds=3600)  # Real OpenedSession has no ttl field yet
    response = _login(_app(service).test_client())  # Password accepted
    assert "Max-Age=3600" in _cookie_header(response)  # Fallback to the store lifetime


def test_a_second_sign_in_with_a_live_cookie_is_refused_and_opens_no_worker() -> None:
    """A stale tab cannot replace a working session. The refusal opens no worker and keeps the first token."""
    service = ScriptedService(_mist(mfa_code=None))  # The first login succeeds
    client = _app(service).test_client()  # One browser that holds the live cookie
    assert _login(client, email=EMAIL_A).status_code == 200  # First session is live
    response = _login(client, email=EMAIL_B)  # Second sign-in from the same browser
    assert response.status_code == 409 and response.get_json() == {"ok": False, "reason": "already_signed_in"}
    assert len(service.calls) == 1  # No second worker was asked to log in
    assert _cookie_header(response) == ""  # The live cookie was not overwritten
    assert service.status(SESSION_TOKEN) == {"signed_in": True}  # The original session still works


def test_a_failed_password_with_a_live_cookie_does_not_close_the_working_session() -> None:
    """Wrong credentials from a signed-in browser change nothing, and the first session stays live."""
    service = ScriptedService(_mist(mfa_code=None))  # First login succeeds
    client = _app(service).test_client()  # One browser
    _login(client)  # Live session
    response = _login(client, password=WRONG_PASSWORD)  # Bad credentials on the same browser
    assert response.status_code == 409 and response.get_json()["reason"] == "already_signed_in"
    assert service.closed == []  # Nothing was closed
    assert service.status(SESSION_TOKEN) == {"signed_in": True}  # Working session untouched


def test_a_stale_or_unknown_cookie_still_allows_sign_in() -> None:
    """An expired or unknown session cookie does not block a new sign-in."""
    service = ScriptedService(_mist(mfa_code=None))  # Login succeeds
    client = _app(service).test_client()  # One browser
    client.set_cookie(
        _test_cookie_name(SESSION_COOKIE_NAME), "stale-token-value-never-issued"
    )  # Cookie with no live session
    response = _login(client)  # Sign-in must proceed
    assert response.status_code == 200 and response.get_json()["reason"] == "authenticated"  # Accepted
    assert len(service.calls) == 1  # The worker was asked once
    assert _cookie_value(_cookie_header(response)) == SESSION_TOKEN  # New cookie replaces the stale one


def test_real_worker_second_sign_in_opens_no_second_worker_and_keeps_the_first(tmp_path: Path) -> None:
    """Through the real service, the refused second sign-in starts no worker and the first token still reads."""
    harness = Harness(tmp_path, _profiles())  # Mocked worker processes only
    client = _app(harness.service).test_client()  # One browser
    first_token = _cookie_value(_cookie_header(_login(client, email=EMAIL_A)))  # Live session for operator one
    refused = _login(client, email=EMAIL_B)  # Second operator from the same browser
    assert refused.status_code == 409 and refused.get_json()["reason"] == "already_signed_in"
    assert set(harness.clients) == {EMAIL_A}  # No worker was started for operator two
    assert harness.service.status(first_token)["signed_in"] is True  # Original token remains usable


def test_real_worker_stale_cookie_sign_in_still_works(tmp_path: Path) -> None:
    """A stale cookie is ignored, so a new sign-in opens its own worker."""
    harness = Harness(tmp_path, _profiles())  # Mocked worker processes only
    client = _app(harness.service).test_client()  # One browser
    client.set_cookie(_test_cookie_name(SESSION_COOKIE_NAME), "stale-token-value-never-issued")  # Unknown cookie
    response = _login(client, email=EMAIL_B)  # Sign-in must not be blocked by the stale cookie
    assert response.status_code == 200 and EMAIL_B in harness.clients  # Accepted with its own worker


def test_real_no_mfa_sign_in_sets_a_43_character_session_cookie_and_no_active_pending_cookie(tmp_path: Path) -> None:
    """A real sign-in without a second factor sets only the opaque session token and leaves no pending cookie."""
    harness = Harness(tmp_path, _profiles())  # Mocked worker that accepts the password, with no second factor
    response = _login(_app(harness.service).test_client(), email=EMAIL_A)  # Real service path, plain HTTP loopback
    assert response.status_code == 200 and response.get_json() == {"ok": True, "reason": "authenticated"}
    token = _cookie_value(_cookie_header(response))  # The session cookie value
    assert len(token) == 43 and re.fullmatch(r"[A-Za-z0-9_-]{43}", token)  # token_urlsafe(32), opaque
    pending = _set_cookie(response, PENDING_COOKIE_NAME)  # Pending cookie header, if the reply touched it
    assert pending == "" or _deleted(pending)  # No active pending cookie is left in the browser


def test_unknown_account_and_wrong_password_get_the_same_fixed_reply(tmp_path: Path) -> None:
    """Mist's two different upstream bodies produce one identical fixed reply, with no upstream text."""
    profiles = _profiles(password_ok=False)  # Wrong-password upstream for operator one
    profiles[UNKNOWN_EMAIL] = {"/api/v1/login": [401, {"detail": UNKNOWN_ACCOUNT_TEXT}]}  # Unknown account upstream
    harness = Harness(tmp_path, profiles)  # Mocked workers only
    app = _app(harness.service)  # One app, two separate browsers
    unknown = _login(app.test_client(), email=UNKNOWN_EMAIL, password=GOOD_PASSWORD)  # Unknown account
    wrong = _login(app.test_client(), email=EMAIL_A, password=GOOD_PASSWORD)  # Known account, wrong password
    assert unknown.status_code == wrong.status_code == 503  # Same status, and no claim of a wrong password
    assert unknown.get_json() == wrong.get_json() == {"ok": False, "reason": "worker_unavailable"}  # Same fixed body
    for response in (unknown, wrong):  # Neither reply carries any upstream text or a cookie
        assert UNKNOWN_ACCOUNT_TEXT not in response.get_data(as_text=True)  # Unknown-account text absent
        assert RAW_MARKER not in response.get_data(as_text=True)  # Wrong-password text absent
        assert _cookie_header(response) == "" and _set_cookie(response, PENDING_COOKIE_NAME) == ""  # No cookie


def test_a_successful_sign_in_does_not_reset_the_address_failure_count() -> None:
    """A known account's success clears its name only. The address keeps its failures, so the quota holds."""
    service = ScriptedService(_mist(mfa_code=None))  # Right password succeeds, wrong one fails
    throttle = FixedWindowLoginThrottle(max_failures=5, window=timedelta(minutes=15), max_address_failures=2)
    app = _app(service, throttle=throttle)  # One socket peer for every attempt
    statuses = [
        _login(app.test_client(), email=EMAIL_A, password=WRONG_PASSWORD).status_code,  # Address failure 1
        _login(app.test_client(), email=EMAIL_B).status_code,  # Known account succeeds, address keeps failure 1
        _login(app.test_client(), email=EMAIL_C, password=WRONG_PASSWORD).status_code,  # Address failure 2
        _login(app.test_client(), email="op-d@example.com", password=WRONG_PASSWORD).status_code,  # Refused
    ]
    assert statuses == [401, 200, 401, 429]  # A success did not hand back the address quota


@pytest.mark.parametrize(
    ("kwargs", "name"),
    [
        ({"max_records": 9}, "max_records"),  # Below DM-L5 bounds
        ({"max_records": 1001}, "max_records"),  # Above DM-L5 bounds
        ({"max_locked_names": 99}, "max_locked_names"),  # Below DM-L6 bounds
        ({"max_locked_names": 100001}, "max_locked_names"),  # Above DM-L6 bounds
    ],
)
def test_pending_store_refuses_limits_outside_the_documented_bounds(kwargs: dict[str, int], name: str) -> None:
    """The pending store refuses a configured size outside its documented range when it is built."""
    with pytest.raises(ValueError, match=name):  # The named limit only
        PendingSignInStore(**kwargs)


@pytest.mark.parametrize("error_type", [OperatorCleanupError, RuntimeError])
def test_logout_with_failed_close_clears_cookies_and_replies_cleanup_failed(error_type: type[Exception]) -> None:
    """A failed close on logout is explicit, returns 500, and still clears both browser cookies."""
    service = ScriptedService(_mist(mfa_code=None))  # Password accepted
    service.close = _raiser(error_type)  # type: ignore[method-assign]  # The owner reports a failed release
    client = _app(service).test_client()  # One browser
    _login(client)  # Session cookie set
    response = client.post("/operator/logout", data={"csrf_token": _csrf(client, {})})  # Logout
    assert response.status_code == 500 and response.get_json() == {"ok": False, "reason": "cleanup_failed"}
    assert _deleted(_set_cookie(response, SESSION_COOKIE_NAME))  # Browser cookie cleared anyway
    assert _deleted(_set_cookie(response, PENDING_COOKIE_NAME))  # Pending cookie cleared anyway
    assert response.headers["Cache-Control"] == "no-store"  # Explicit failure is not cached either


def _raiser(error_type: type[Exception]) -> Callable[[str | None], None]:
    """Return a close function that fails with the given error type and no detail."""

    def close(token: str | None) -> None:
        """Simulate the session service failing to release the session."""
        raise error_type("synthetic close failure")  # Message is never returned to the browser

    return close


@pytest.mark.parametrize(
    ("reason", "status"),
    [("worker_limit_exceeded", 503), ("cleanup_failed", 500)],
)
def test_capacity_and_cleanup_refusals_from_open_keep_their_reason_and_status(reason: str, status: int) -> None:
    """Explicit refusals from the session service keep their reason and a safe status, and set no cookie."""
    service = ScriptedService(_always(reason))  # The service refuses before any Mist login
    response = _login(_app(service).test_client())  # Ordinary sign-in
    assert response.status_code == status and response.get_json() == {"ok": False, "reason": reason}
    assert _cookie_header(response) == ""  # No session was created


def test_capacity_refusals_do_not_count_against_the_operator_name() -> None:
    """A full session table is not the operator's fault, so it never triggers the name limit."""
    state = {"reason": "worker_limit_exceeded"}  # Switches the service reply without replacing the fake
    service = ScriptedService(lambda call: OpenedSession(False, state["reason"]))  # Capacity refusal
    client = _app(service, throttle=FixedWindowLoginThrottle(2, timedelta(minutes=15))).test_client()  # Limit two
    statuses = [_login(client).status_code for _ in range(4)]  # Four capacity refusals
    assert statuses == [503, 503, 503, 503]  # None became rate_limited
    state["reason"] = "login_rejected"  # Capacity frees up and the password is wrong
    assert _login(client, password=WRONG_PASSWORD).status_code == 401  # Still allowed, not 429


def test_post_without_a_csrf_token_is_rejected_and_starts_no_worker(tmp_path: Path) -> None:
    """A login post without a CSRF token is refused before any worker starts."""
    harness = Harness(tmp_path, _profiles())  # Real service with mocked workers
    client = _app(harness.service).test_client()  # App with the portal CSRF protection
    response = client.post("/operator/login", data={"email": EMAIL_A, "password": GOOD_PASSWORD, "cloud": CLOUD})
    assert response.status_code == 400  # CSRF protection refused the form
    assert harness.clients == {}  # No worker was started


def test_real_worker_login_sets_a_strict_cookie_and_the_body_carries_no_identity(tmp_path: Path) -> None:
    """Through the mocked worker, the cookie carries the token and the body carries no identity."""
    harness = Harness(tmp_path, _profiles())  # Mocked worker that accepts the password
    response = _login(_app(harness.service).test_client())  # Real service path
    assert response.status_code == 200 and response.get_json() == {"ok": True, "reason": "authenticated"}
    cookie = _cookie_header(response)  # Session cookie
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie and "Secure" not in cookie  # Loopback HTTP
    assert EMAIL_A not in response.get_data(as_text=True)  # The identity is not in the body
    assert response.headers["Cache-Control"] == "no-store"  # No caching


def test_real_worker_failure_sets_no_cookie_and_leaks_no_detail(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A password the SDK does not confirm gets the fixed worker_unavailable reason. Secrets stay out of output."""
    caplog.set_level(logging.DEBUG)  # Capture every log line
    harness = Harness(tmp_path, _profiles(password_ok=False))  # Mocked worker that does not confirm the password
    response = _login(_app(harness.service).test_client(), password=WRONG_PASSWORD)  # Planted password
    assert response.status_code == 503 and response.get_json() == {"ok": False, "reason": "worker_unavailable"}
    assert _cookie_header(response) == ""  # No session cookie on failure
    logs = " ".join(record.getMessage() for record in caplog.records)  # Every log line
    for marker in (WRONG_PASSWORD, RAW_MARKER):  # Every planted secret
        assert marker not in response.get_data(as_text=True) and marker not in logs  # Never leaked


def test_real_worker_missing_msp_evidence_is_forbidden(tmp_path: Path) -> None:
    """An operator without MSP evidence gets 403 and no cookie."""
    harness = Harness(tmp_path, _profiles())  # Mocked worker for an account without MSP evidence
    response = _login(_app(harness.service).test_client(), email=EMAIL_C)  # No MSP privilege
    assert response.status_code == 403 and response.get_json()["reason"] == "msp_evidence_missing"  # Fails closed
    assert _cookie_header(response) == ""  # No cookie


def test_real_worker_logout_ends_the_worker_and_the_token_stops_working(tmp_path: Path) -> None:
    """Logout closes the worker. The old token no longer resolves to a session."""
    harness = Harness(tmp_path, _profiles())  # Mocked worker
    client = _app(harness.service).test_client()  # One browser
    token = _cookie_value(_cookie_header(_login(client)))  # Token from the cookie
    worker = harness.clients[EMAIL_A]  # The worker bound to this login
    response = client.post("/operator/logout", data={"csrf_token": _csrf(client, {})})  # Logout
    assert response.status_code == 200 and _deleted(_cookie_header(response))  # Cleared
    assert worker._process is None  # The worker was ended
    assert harness.service.status(token) == {"signed_in": False}  # The old token is dead


def test_real_worker_expired_session_resolves_to_signed_out(tmp_path: Path) -> None:
    """A session past its lifetime is not signed in, and its worker is ended."""
    clock_now = [datetime(2026, 1, 1, tzinfo=UTC)]  # Mutable clock for the store
    store = OperatorSessionStore(ttl=timedelta(hours=1), clock=lambda: clock_now[0])  # One-hour lifetime
    harness = Harness(tmp_path, _profiles(), store=store)  # Mocked worker
    token = _cookie_value(_cookie_header(_login(_app(harness.service).test_client())))  # Session token
    worker = harness.clients[EMAIL_A]  # The worker bound to this login
    clock_now[0] = clock_now[0] + timedelta(hours=2)  # Move past the lifetime
    assert harness.service.status(token) == {"signed_in": False}  # Expired session is not signed in
    assert worker._process is None  # The expired session ended its worker


def test_real_worker_session_cookie_lifetime_is_the_store_lifetime(tmp_path: Path) -> None:
    """The cookie's Max-Age equals the store's absolute lifetime."""
    store = OperatorSessionStore(ttl=timedelta(seconds=3600))  # One-hour store
    harness = Harness(tmp_path, _profiles(), store=store)  # Mocked worker
    cookie = _cookie_header(_login(_app(harness.service).test_client(), https=True))
    assert "Max-Age=3600" in cookie and "Secure" in cookie  # Browser and store end together


def test_a_busy_code_attempt_keeps_the_pending_cookie_and_sends_no_code() -> None:
    """A code that arrives while another code attempt runs gets busy, and the challenge stays open."""
    service = ScriptedService(_mist())  # Needs MFA_CODE
    store = PendingSignInStore()  # The store is shared, so the test can hold a running attempt
    client = _app(service, pending=store).test_client()  # One browser
    token = _cookie_value(_set_cookie(_login(client), PENDING_COOKIE_NAME))  # The open challenge's token
    with store.code_attempt(token) as running:  # Another code attempt holds the slot
        assert isinstance(running, CodeAttempt)  # The slot was taken by this test
        response = _login(client, two_factor=MFA_CODE)  # The concurrent code
    assert response.get_json()["reason"] == "busy"  # Retry later, with no Mist call
    assert not _deleted(_set_cookie(response, PENDING_COOKIE_NAME))  # The challenge cookie is kept
    assert all(call["step"] != "code" for call in service.calls)  # No code reached Mist


def test_an_unconfirmed_code_answer_ends_the_challenge_and_clears_the_pending_cookie() -> None:
    """worker_unavailable ends the challenge, releases its worker, and clears the cookie."""

    def respond(call: dict[str, Any]) -> OpenedSession:
        """Open the challenge, then answer every code with an unconfirmed upstream failure."""
        if call["step"] == "code":  # The code step fails without a verified status
            return OpenedSession(False, "worker_unavailable")
        return OpenedSession(False, "mfa_required")

    service = ScriptedService(respond)  # Scripted replies only
    client = _app(service).test_client()  # One browser
    _login(client)  # Opens the challenge
    response = _login(client, two_factor=MFA_CODE)  # The code step ends in an unconfirmed failure
    assert response.get_json() == {"ok": False, "reason": "worker_unavailable"}  # Fixed reason
    assert _deleted(_set_cookie(response, PENDING_COOKIE_NAME))  # The challenge cookie is cleared
    assert service.released == [1]  # The challenge worker was released


def test_a_second_password_step_replaces_the_open_challenge_and_releases_its_worker() -> None:
    """A new password step while a challenge is open replaces it, and the replaced worker is released."""
    service = ScriptedService(_mist())  # Needs MFA_CODE
    client = _app(service).test_client()  # One browser
    _login(client)  # The first challenge opens
    _login(client)  # The password is posted again, so a second challenge opens
    assert service.released == [1]  # The first worker ended when it was replaced
    assert _login(client, two_factor=MFA_CODE).get_json()["reason"] == "authenticated"  # The new challenge works


def _code_hook(hook: Callable[[], None], reply: OpenedSession) -> Callable[[dict[str, Any]], OpenedSession]:
    """Return a responder that runs one hook inside the code step, then answers with the given reply."""
    password_step = _mist()  # The password step behaves as the normal Mist login

    def respond(call: dict[str, Any]) -> OpenedSession:
        """Run the hook while the code is in flight, so the race happens at a known point."""
        if call["step"] != "code":  # Only the code step is interleaved
            return password_step(call)  # The password step opens the challenge as usual
        hook()  # The concurrent request runs here, while the worker call is still open
        return reply  # The scripted outcome of the code

    return respond


def test_sign_out_during_a_code_step_leaves_no_session_and_releases_the_worker_once() -> None:
    """A verified code that loses the race to sign-out must not leave a session behind."""
    store = PendingSignInStore()  # Shared, so the test can reach the record from the hook
    holder: dict[str, str] = {}  # Holds the browser token once the challenge exists

    def sign_out_now() -> None:
        """Sign-out removes the pending record while the verified code is still in flight."""
        store.discard(holder["token"])  # Same call as the logout route makes for the pending cookie

    verified = OpenedSession(True, "authenticated", SESSION_TOKEN, ttl_seconds=FIFTEEN_MINUTES)
    service = ScriptedService(_code_hook(sign_out_now, verified))  # The code finishes with a verified session
    client = _app(service, pending=store).test_client()  # One browser
    holder["token"] = _cookie_value(_set_cookie(_login(client), PENDING_COOKIE_NAME))  # The open challenge
    response = _login(client, two_factor=MFA_CODE)  # The code that loses the race
    assert response.get_json() == {"ok": False, "reason": "session_not_found"}  # No session is reported
    assert _cookie_header(response) == ""  # The browser never receives a session cookie
    assert _deleted(_set_cookie(response, PENDING_COOKIE_NAME))  # The pending cookie is cleared
    assert service.closed == [SESSION_TOKEN] and service.live == set()  # The new session was closed
    assert service.released == [1]  # Its worker was released exactly once
    assert store.find(holder["token"]) is None  # The pending record is gone


def test_cleanup_failure_after_sign_out_during_code_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed session cleanup after sign-out must not be reported as a missing session."""
    store = PendingSignInStore()  # The hook retires the in-flight challenge
    holder: dict[str, str] = {}  # The test stores only the synthetic pending token

    def sign_out_now() -> None:
        """Retire the challenge before the code response returns."""
        store.discard(holder["token"])  # Sign-out wins the race

    verified = OpenedSession(True, "authenticated", SESSION_TOKEN, ttl_seconds=FIFTEEN_MINUTES)
    service = ScriptedService(_code_hook(sign_out_now, verified))  # The code returns a verified session
    monkeypatch.setattr(service, "close", _raiser(OperatorCleanupError))  # Simulate incomplete session cleanup
    client = _app(service, pending=store).test_client()  # Use a synthetic browser
    holder["token"] = _cookie_value(_set_cookie(_login(client), PENDING_COOKIE_NAME))  # Open the challenge
    response = _login(client, two_factor=MFA_CODE)  # Complete the code after sign-out
    assert response.status_code == 500  # Cleanup failure is a server error
    assert response.get_json() == {"ok": False, "reason": "cleanup_failed"}  # Report the failed cleanup
    assert _cookie_header(response) == ""  # Never give the browser the session token
    assert not _deleted(_set_cookie(response, PENDING_COOKIE_NAME))  # Open cleanup keeps a retry-only token


def test_expiry_during_a_code_step_refuses_the_session_and_releases_the_worker_once() -> None:
    """A code that completes after the five-minute lifetime must not become a session."""
    clock = FakeClock()  # Moves only when the hook says so
    store = PendingSignInStore(clock=clock)  # The store checks expiry with the test clock
    holder: dict[str, str] = {}  # Holds the browser token once the challenge exists

    def expire_now() -> None:
        """The lifetime ends and the sweep runs while the verified code is in flight."""
        clock.advance(FIVE_MINUTES)  # The record reaches its end time
        store.purge_expired()  # The sweep retires the in-flight record without releasing it

    verified = OpenedSession(True, "authenticated", SESSION_TOKEN, ttl_seconds=FIFTEEN_MINUTES)
    service = ScriptedService(_code_hook(expire_now, verified))  # The code would finish with a session
    client = _app(service, pending=store).test_client()  # One browser
    holder["token"] = _cookie_value(_set_cookie(_login(client), PENDING_COOKIE_NAME))  # The open challenge
    response = _login(client, two_factor=MFA_CODE)  # The code that completes too late
    assert response.get_json() == {"ok": False, "reason": "session_not_found"}  # Expiry wins
    assert _cookie_header(response) == ""  # No session cookie is set
    assert _deleted(_set_cookie(response, PENDING_COOKIE_NAME))  # The pending cookie is cleared
    assert service.live == set() and service.released == [1]  # The session closed, its worker released once


def test_a_verified_code_with_no_interference_transfers_the_challenge_to_the_session() -> None:
    """The normal path: the code passes, the session keeps its worker, and nothing is released."""
    store = PendingSignInStore()  # Shared, so the test can check that the record is gone
    service = ScriptedService(_mist())  # The code passes with no interference
    client = _app(service, pending=store).test_client()  # One browser
    token = _cookie_value(_set_cookie(_login(client), PENDING_COOKIE_NAME))  # The open challenge
    response = _login(client, two_factor=MFA_CODE)  # The right code
    assert response.get_json() == {"ok": True, "reason": "authenticated"}  # Session created
    assert _cookie_value(_cookie_header(response)) == SESSION_TOKEN  # The session cookie is set
    assert _deleted(_set_cookie(response, PENDING_COOKIE_NAME))  # The pending cookie is cleared
    assert service.released == [] and service.closed == []  # The session keeps the worker
    assert store.find(token) is None  # The pending record left the store


def test_a_refused_code_whose_sign_in_was_ended_mid_code_replies_session_not_found() -> None:
    """A refused code that lost its record to sign-out gets one fixed reply, and its worker is released once."""
    store = PendingSignInStore()  # Shared, so the hook can remove the record
    holder: dict[str, str] = {}  # Holds the browser token once the challenge exists

    def sign_out_now() -> None:
        """Sign-out removes the record while Mist refuses the code."""
        store.discard(holder["token"])  # Removed during the attempt

    refused = OpenedSession(False, "code_not_confirmed")  # Code not confirmed by Mist
    service = ScriptedService(_code_hook(sign_out_now, refused))  # The refusal arrives after the removal
    client = _app(service, pending=store).test_client()  # One browser
    holder["token"] = _cookie_value(_set_cookie(_login(client), PENDING_COOKIE_NAME))  # The open challenge
    response = _login(client, two_factor=MFA_CODE)  # The refused code
    assert response.get_json() == {"ok": False, "reason": "session_not_found"}  # Not a plain wrong code
    assert _deleted(_set_cookie(response, PENDING_COOKIE_NAME))  # The stale pending cookie is cleared
    assert service.released == [1]  # The worker is released once, when the attempt ends


def test_a_code_that_raises_leaves_no_record_and_no_second_release() -> None:
    """An unexpected error in the code step drops the record, and the store adds no second release."""
    store = PendingSignInStore()  # Shared, so the test can check the record
    holder: dict[str, str] = {}  # Holds the browser token once the challenge exists

    def crash() -> None:
        """Simulate an unexpected failure inside the worker call."""
        raise RuntimeError("synthetic worker crash")  # The caller must still see the error

    service = ScriptedService(_code_hook(crash, OpenedSession(False, "code_not_confirmed")))  # Crashes in the code step
    client = _app(service, pending=store).test_client()  # One browser
    holder["token"] = _cookie_value(_set_cookie(_login(client), PENDING_COOKIE_NAME))  # The open challenge
    with pytest.raises(RuntimeError):  # The error reaches the caller, as before
        _login(client, two_factor=MFA_CODE)
    assert store.find(holder["token"]) is None  # The record is forgotten after the failure
    assert service.released == []  # The fake did not end the worker, and the store released nothing
