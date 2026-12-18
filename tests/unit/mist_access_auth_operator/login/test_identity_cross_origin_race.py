"""Cross-origin identity tests: portal origins on one host share one cookie jar.

Cookies are host-scoped, so every port shares one jar. Each portal names its identity cookie with its own
configured port, so one origin never overwrites or cancels with another origin's identity. Session and attempt
state is process-local, so a sign-out on one process cannot reach another process's late session. No test sends
a Mist request.
"""

from __future__ import annotations

from typing import Any

from src.mist.access.auth.operator.login.login_policy import PENDING_COOKIE_NAME, PendingSignInStore
from src.mist.access.auth.operator.login.web import SESSION_CLEANUP_COOKIE_NAME, UNBOUND_COOKIE_NAME
from src.mist.access.auth.operator.sessions.browser_attempts.identity import cookie_name_for_port
from src.mist.access.auth.operator.sessions.operator_sessions import PasswordStep
from src.mist.access.auth.operator.sessions.session_store import SESSION_COOKIE_NAME
from tests.unit.mist_access_auth_operator.login.test_operator_web import (
    MFA_CODE,
    SESSION_TOKEN,
    ScriptedService,
    _app,
    _csrf,
    _deleted,
    _identify,
    _login,
    _mist,
    _raw_set_cookie,
    _set_cookie,
)

PORT_A = 8055  # Configured port of origin A, as the portal loader validates it
PORT_B = 8056  # Configured port of origin B, on the same host
COOKIE_A = cookie_name_for_port(PORT_A)  # Identity cookie that origin A reads and sets
COOKIE_B = cookie_name_for_port(PORT_B)  # Identity cookie that origin B reads and sets
ORIGIN_A_IDENTITY = "synthetic-origin-a-identity-0001-abcdefgh"  # Origin A's IndexedDB value, synthetic
ORIGIN_B_IDENTITY = "synthetic-origin-b-identity-0002-ijklmnop"  # Origin B's IndexedDB value, synthetic


class BeginHookService(ScriptedService):
    """A scripted service that runs one hook while the password call is still in flight."""

    def __init__(self, responder: Any, on_begin: Any = None) -> None:
        """Store the responder and a one-shot hook that runs inside the password call."""
        super().__init__(responder)  # Same scripted Mist replies as the shared fake
        self._on_begin = on_begin  # Runs once, inside begin_sign_in, before the reply is returned

    def begin_sign_in(self, email: str, password: str, cloud_host: str | None = None) -> PasswordStep:
        """Run the hook once, then answer the password step as the shared fake does."""
        hook, self._on_begin = self._on_begin, None  # One-shot, so a later request is not affected
        if hook is not None:  # The other origin's cookie and sign-out run while this password call is in flight
            hook()  # Real requests against the same app
        return super().begin_sign_in(email, password, cloud_host)  # Late Mist reply after the sign-out


def _logout(client: Any) -> Any:
    """Post the sign-out route with a fresh CSRF token from the same client."""
    return client.post("/operator/logout", data={"csrf_token": _csrf(client, {})})  # Real logout request


def test_sign_out_ends_the_in_flight_sign_in_even_after_another_origin_writes_its_cookie() -> None:
    """Origin A signs out while its password call runs. Origin B's cookie in the same jar must not hide A's identity."""
    service = BeginHookService(_mist(mfa_code=None))  # Password succeeds with no second factor
    app = _app(service, pending=PendingSignInStore(), web_port=PORT_A)  # Origin A's portal process
    browser = app.test_client()  # One browser jar, shared with origin B on the same host
    _identify(browser, identity=ORIGIN_A_IDENTITY)  # Origin A's handshake sets its own cookie
    hooked: dict[str, bool] = {"ran": False}  # Shows that the sign-out really ran inside the password call

    def other_origin_then_sign_out() -> None:
        """Origin B writes its cookie into the shared jar, then origin A signs out with its own cookie."""
        hooked["ran"] = True  # The sign-out is in flight, inside the password call
        browser.set_cookie(COOKIE_B, ORIGIN_B_IDENTITY)  # Origin B's cookie sits beside origin A's cookie
        _logout(browser)  # Origin A's sign-out reads only origin A's cookie

    service._on_begin = other_origin_then_sign_out  # Armed for the single password call below
    _login(browser)  # The late password reply arrives after the sign-out
    assert hooked["ran"] is True  # The sign-out really ran while the password call was in flight
    assert SESSION_TOKEN not in service.live  # The late session was cancelled, so it is not live


def test_two_origins_on_one_host_each_complete_their_own_handshake() -> None:
    """Origin B's handshake succeeds while origin A's cookie is present, and it sets only origin B's cookie."""
    app_a = _app(ScriptedService(_mist()), web_port=PORT_A)  # Origin A's portal process
    app_b = _app(ScriptedService(_mist()), web_port=PORT_B)  # Origin B's portal process
    first = _identify(app_a.test_client(), identity=ORIGIN_A_IDENTITY)  # Origin A's own handshake
    assert first.status_code == 200  # Origin A is accepted
    browser_b = app_b.test_client()  # Origin B's client, with origin A's cookie already in the shared jar
    browser_b.set_cookie(COOKIE_A, ORIGIN_A_IDENTITY)  # The cookie that origin A set, sent to the same host
    second = _identify(browser_b, identity=ORIGIN_B_IDENTITY)  # Origin B's handshake, not a conflict
    assert second.status_code == 200  # Accepted, because origin B's own cookie is absent
    assert _set_cookie(second, COOKIE_B) != ""  # Origin B sets its own cookie
    assert _set_cookie(second, COOKIE_A) == ""  # Origin A's cookie is never replaced by origin B


def test_operator_cookies_are_scoped_to_the_configured_port() -> None:
    """Pending, session, and cleanup cookies from one portal never use another portal's cookie names."""
    app = _app(ScriptedService(_mist()), pending=PendingSignInStore(), web_port=PORT_A)  # Origin A owns this flow
    browser = app.test_client()  # One browser jar for the configured origin
    first = _login(browser)  # The password step opens a pending second-factor challenge
    pending_a = cookie_name_for_port(PORT_A, PENDING_COOKIE_NAME)  # Origin A's pending cookie name
    pending_b = cookie_name_for_port(PORT_B, PENDING_COOKIE_NAME)  # Origin B's pending cookie name
    assert _set_cookie(first, pending_a) != ""  # Origin A receives its pending token
    assert _set_cookie(first, pending_b) == ""  # Origin A never writes Origin B's pending token
    assert _raw_set_cookie(first, PENDING_COOKIE_NAME) == ""  # No portal writes the unscoped pending name
    completed = _login(browser, password="", two_factor=MFA_CODE)  # The second factor completes the same challenge
    session_a = cookie_name_for_port(PORT_A, SESSION_COOKIE_NAME)  # Origin A's session cookie name
    session_b = cookie_name_for_port(PORT_B, SESSION_COOKIE_NAME)  # Origin B's session cookie name
    assert _set_cookie(completed, session_a) != ""  # Origin A receives its opaque session token
    assert _set_cookie(completed, session_b) == ""  # Origin A never writes Origin B's session token
    assert _raw_set_cookie(completed, SESSION_COOKIE_NAME) == ""  # No portal writes the unscoped session name
    logged_out = _logout(browser)  # The owner cleanup clears its own cookie namespace
    operator_cookie_names = (  # Every cookie can hold a session, challenge, or cleanup handle
        SESSION_COOKIE_NAME,
        PENDING_COOKIE_NAME,
        SESSION_CLEANUP_COOKIE_NAME,
        UNBOUND_COOKIE_NAME,
    )
    for base_name in operator_cookie_names:  # Check the namespace and deletion behavior for each cookie
        name_a = cookie_name_for_port(PORT_A, base_name)  # Origin A's name must be cleared
        name_b = cookie_name_for_port(PORT_B, base_name)  # Origin B's name must remain untouched
        assert _deleted(_set_cookie(logged_out, name_a))  # Origin A expires its own cookie
        assert _set_cookie(logged_out, name_b) == ""  # Origin A never expires Origin B's cookie
        assert _raw_set_cookie(logged_out, base_name) == ""  # No portal expires an unscoped cookie


def _two_process_scenario() -> tuple[BeginHookService, Any, dict[str, bool]]:
    """Two separate portal processes share one browser jar. Origin A's sign-in is in flight while origin B signs out."""
    service_a = BeginHookService(_mist(mfa_code=None))  # Origin A's own process, with its own session store
    service_b = ScriptedService(_mist(mfa_code=None))  # Origin B's own process, with a separate store
    app_a = _app(service_a, pending=PendingSignInStore(), web_port=PORT_A)  # Process A
    app_b = _app(service_b, pending=PendingSignInStore(), web_port=PORT_B)  # Process B
    browser = app_a.test_client()  # The one browser jar that both origins share
    _identify(browser, identity=ORIGIN_A_IDENTITY)  # Origin A's identity is set before the sign-in
    hooked: dict[str, bool] = {"ran": False}  # Shows that origin B's sign-out ran inside the password call

    def sign_out_on_origin_b() -> None:
        """Origin B's cookie is set, and its sign-out runs against process B, not process A."""
        hooked["ran"] = True  # The other origin's sign-out is in flight
        browser.set_cookie(COOKIE_B, ORIGIN_B_IDENTITY)  # Origin B's cookie sits beside origin A's cookie
        other = app_b.test_client()  # A request to origin B, which has its own state
        other.set_cookie(COOKIE_B, ORIGIN_B_IDENTITY)  # Origin B sees its own identity
        _logout(other)  # Process B ends only what process B holds

    service_a._on_begin = sign_out_on_origin_b  # Armed for the single password call on process A
    response = _login(browser)  # Process A's late reply arrives after origin B's sign-out
    return service_a, response, hooked


def test_cross_origin_sign_out_does_not_reach_the_other_process_session_boundary() -> None:
    """Boundary: a sign-out on origin B ends only process B's state. Process A's late session stays live.

    Session and attempt state is process-local, so no cookie namespace lets one origin cancel another process's
    in-flight attempt. Closing this needs shared cross-process state, which is outside this change. This test records
    that boundary, so a future change that alters it is visible.
    """
    service_a, _response, hooked = _two_process_scenario()  # Two independent stores
    assert hooked["ran"] is True  # Origin B's sign-out really ran while origin A's password call was in flight
    assert SESSION_TOKEN in service_a.live  # Process A's late session is live, because process B cannot reach it
