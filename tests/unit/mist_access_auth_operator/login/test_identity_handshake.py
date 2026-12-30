"""Synthetic tests for the browser identity handshake route: POST /operator/identity.

The route binds a browser to one identity. The server issues the identity cookie value when the browser holds no
cookie, and it never writes a posted value into a cookie. It never replaces a different cookie, and it never mints an
identity on a page load. No test sends a Mist request.
"""

from __future__ import annotations

from typing import Any

import pytest

from src.mist.access.auth.operator.sessions.browser_attempts.identity import BrowserIdentity
from tests.unit.mist_access_auth_operator.login.test_operator_web import (
    IDENTITY_COOKIE,
    SYNTHETIC_IDENTITY,
    ScriptedService,
    _app,
    _cookie_value,
    _csrf,
    _identify,
    _mist,
    _set_cookie,
)

OTHER_IDENTITY = "synthetic-identity-0002-qrstuvwxyzabcdef"  # A second valid, synthetic identity
HTTPS_BASE = "https://portal.example"  # Scheme that request.is_secure reads as HTTPS
IDENTITY_PATH = "/operator/identity"  # Handshake route under test


def _client() -> Any:
    """Return a test client for a fresh operator app with a scripted service."""
    return _app(ScriptedService(_mist())).test_client()  # One browser, no identity yet


def _reason(response: Any) -> str:
    """Return the fixed reason of one JSON reply."""
    return response.get_json()["reason"]  # Fixed reason only


def _issued(response: Any) -> str:
    """Return the identity that the server issued in one JSON reply."""
    return response.get_json()["identity"]  # Present only when the server issued one


def test_missing_identity_field_is_refused_without_a_cookie() -> None:
    """A handshake with no identity field is a 400 invalid_input, and the browser gets no identity."""
    client = _client()  # Fresh browser
    csrf = _csrf(client, {})  # A valid CSRF token, so only the missing field is wrong
    response = client.post(IDENTITY_PATH, data={"csrf_token": csrf})  # No identity field at all
    assert response.status_code == 400  # Refused as invalid input
    assert _reason(response) == "invalid_input"  # Fixed reason only
    assert _set_cookie(response, IDENTITY_COOKIE) == ""  # No identity cookie was set


def test_invalid_identity_is_refused_without_a_cookie() -> None:
    """An empty or oversized identity is refused with the same reason, and the cookie is not set."""
    for value in ("", "x" * 300):  # Empty and oversized values, both outside the accepted shape
        client = _client()  # Fresh browser for each value
        response = _identify(client, identity=value)  # Handshake with the invalid value
        assert response.status_code == 400  # Refused
        assert _reason(response) == "invalid_input"  # Fixed reason, value never echoed
        assert _set_cookie(response, IDENTITY_COOKIE) == ""  # No identity cookie was set


@pytest.mark.parametrize(
    "value",
    [
        "synthetic identity with a space",  # A space is outside the token alphabet
        "synthetic.identity.with.dots",  # A dot is outside the token alphabet
        "synthetic/identity/with/slash",  # A slash could start a path in a cookie or a URL
        "<script>synthetic</script>",  # Markup is refused before it can reach a cookie
        "synthetic=identity;Path=/",  # A cookie delimiter could add attributes to the Set-Cookie header
    ],
)
def test_identity_outside_the_token_shape_is_refused_without_a_cookie(value: str) -> None:
    """An identity with a space, a dot, a slash, markup, or a cookie delimiter is refused, and no cookie is set."""
    client = _client()  # Fresh browser for each value
    response = _identify(client, identity=value)  # Handshake with the foreign characters
    assert response.status_code == 400  # Refused before any cookie
    assert _reason(response) == "invalid_input"  # Fixed reason, value never echoed
    assert _set_cookie(response, IDENTITY_COOKIE) == ""  # No identity cookie was set


def test_handshake_without_a_csrf_token_is_refused() -> None:
    """The portal's CSRF check refuses a handshake that carries no token, so no cookie is set."""
    client = _client()  # Fresh browser
    response = client.post(IDENTITY_PATH, data={"identity": SYNTHETIC_IDENTITY})  # Valid identity, no token
    assert response.status_code == 400  # The CSRF check refuses the request
    assert _set_cookie(response, IDENTITY_COOKIE) == ""  # No identity cookie was set


def test_first_handshake_issues_the_cookie_value_and_a_repeat_keeps_it() -> None:
    """A browser with no cookie gets a server-issued identity, and a repeat with that value writes no cookie."""
    client = _client()  # Fresh browser
    first = _identify(client)  # The first handshake posts the value from the page storage
    assert first.status_code == 200  # Accepted
    assert _reason(first) == "identity_ready"  # Fixed reason
    issued = _issued(first)  # The identity that the server issued for this browser
    assert _cookie_value(_set_cookie(first, IDENTITY_COOKIE)) == issued  # The cookie holds the issued value
    repeat = _identify(client, identity=issued)  # The page reloads and posts the stored issued value
    assert repeat.status_code == 200  # Still accepted
    assert _reason(repeat) == "identity_ready"  # Same reason on the repeat
    assert _set_cookie(repeat, IDENTITY_COOKIE) == ""  # The cookie already holds it, so none is written
    assert "identity" not in repeat.get_json()  # Only an issued identity is returned


def test_a_posted_value_never_reaches_a_cookie_or_the_reply() -> None:
    """The posted value is only compared. The cookie and the reply carry a value that the server issued."""
    client = _client()  # Fresh browser
    response = _identify(client, identity=SYNTHETIC_IDENTITY)  # A first handshake with a posted value
    header = _set_cookie(response, IDENTITY_COOKIE)  # The identity cookie that the server set
    assert SYNTHETIC_IDENTITY not in header  # The posted value is never written into the cookie
    assert _issued(response) != SYNTHETIC_IDENTITY  # The reply carries the issued value, not the posted one
    assert BrowserIdentity.is_valid(_issued(response))  # The issued value has the accepted shape


def test_each_browser_without_a_cookie_is_issued_its_own_identity() -> None:
    """Two browsers that hold no cookie get different identities, so one issued value never serves both."""
    first = _issued(_identify(_client()))  # The first browser, with its own cookie jar
    second = _issued(_identify(_client()))  # The second browser, with its own cookie jar
    assert first != second  # Each browser gets a distinct identity


def test_conflicting_identity_is_refused_and_the_cookie_is_unchanged() -> None:
    """A different identity while another is set is a 409 conflict, and no identity cookie is replaced."""
    client = _client()  # Fresh browser
    _identify(client, identity=SYNTHETIC_IDENTITY)  # The browser receives its issued identity
    conflict = _identify(client, identity=OTHER_IDENTITY)  # A second identity from the same browser
    assert conflict.status_code == 409  # Refused as a conflict
    assert _reason(conflict) == "browser_identity_conflict"  # Fixed reason
    assert _set_cookie(conflict, IDENTITY_COOKIE) == ""  # The held identity is not replaced
    assert "identity" not in conflict.get_json()  # A refused reply never returns an identity


def test_conflict_with_no_cookie_change_keeps_the_issued_identity_for_a_repeat() -> None:
    """After a conflict, the issued identity still matches, so its own handshake keeps succeeding."""
    client = _client()  # Fresh browser
    issued = _issued(_identify(client))  # The server issues this browser its identity
    _identify(client, identity=OTHER_IDENTITY)  # Refused conflict, nothing changed
    again = _identify(client, identity=issued)  # The issued identity still matches
    assert again.status_code == 200  # Still accepted
    assert _reason(again) == "identity_ready"  # Fixed reason


def test_handshake_reply_is_marked_no_store() -> None:
    """Every handshake reply, accepted or refused, carries Cache-Control no-store."""
    client = _client()  # Fresh browser
    accepted = _identify(client)  # Accepted handshake
    refused = _identify(client, identity=OTHER_IDENTITY)  # Refused conflict
    assert accepted.headers.get("Cache-Control") == "no-store"  # Accepted replies are not cached
    assert refused.headers.get("Cache-Control") == "no-store"  # Refused replies are not cached either


def test_identity_cookie_is_secure_on_https_and_httponly_strict_always() -> None:
    """The identity cookie is HttpOnly and SameSite=Strict, and Secure exactly when the request is HTTPS."""
    plain = _identify(_client())  # Plain HTTP handshake
    plain_header = _set_cookie(plain, IDENTITY_COOKIE)  # Its identity cookie
    assert "HttpOnly" in plain_header and "SameSite=Strict" in plain_header  # Same flags as the other cookies
    assert "Secure" not in plain_header  # Not Secure on plain HTTP
    secure = _identify(_client(), base_url=HTTPS_BASE, headers={"Referer": f"{HTTPS_BASE}/operator/identity"})
    secure_header = _set_cookie(secure, IDENTITY_COOKIE)  # Its identity cookie over HTTPS
    assert "Secure" in secure_header  # Secure over HTTPS
    assert "HttpOnly" in secure_header and "SameSite=Strict" in secure_header  # Same flags over HTTPS
