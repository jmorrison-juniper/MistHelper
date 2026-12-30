"""Real two-tab browser tests for the browser identity handshake on the sign-in page.

Two tabs of one origin read one IndexedDB identifier, so both enable sign-in with the same value. Blocked storage and
a conflicting cookie keep sign-in disabled and show a fixed sentence. Each case uses its own browser context, so its
cookies and storage do not leak into another case. The portal uses the synthetic service from conftest. No Mist call.
"""

from __future__ import annotations

from typing import Any

from src.mist.access.auth.operator.sessions.browser_attempts.identity import cookie_name_for_port
from tests.e2e.web_portal.licensing_comparison.operator_journeys.conftest import OperatorPortal

SIGN_IN_PATH = "/operator/sign-in"  # Page that runs the handshake on load
SUBMIT_SELECTOR = "#operator-sign-in-submit"  # Sign-in submit button, enabled only after the handshake
SENTENCE_SELECTOR = "#operator-sentence"  # The one fixed-sentence element on the page
COOKIE_NAME = cookie_name_for_port(8055)  # Identity cookie of this portal's configured port, as the handshake sets it
IDENTITY_DB = "misthelper-operator-identity"  # Origin-scoped IndexedDB database used by the page
READ_IDENTITY_SCRIPT = """
() => new Promise((resolve, reject) => {
  const open = indexedDB.open("misthelper-operator-identity", 1);
  open.onsuccess = () => {
    const database = open.result;
    const read = database.transaction("identity", "readonly").objectStore("identity").get("browser-identity");
    read.onsuccess = () => { database.close(); resolve(read.result ?? null); };
    read.onerror = () => reject(new Error("read failed"));
  };
  open.onerror = () => reject(new Error("open failed"));
})
"""  # Reads the shared identifier without writing to storage


def _enabled(page: Any) -> None:
    """Wait until the sign-in submit button is enabled, which only the handshake does."""
    page.wait_for_selector(f"{SUBMIT_SELECTOR}:not([disabled])", timeout=10000)  # Fails when it never enables


def test_two_tabs_of_one_origin_share_one_identity_and_enable_sign_in(
    page: Any,
    operator_portal: OperatorPortal,
) -> None:
    """Both tabs end with sign-in enabled, and both read the same shared identifier."""
    second = page.context.new_page()  # A second tab in the same browser context
    page.goto(operator_portal.url + SIGN_IN_PATH)  # First tab loads and runs the handshake
    second.goto(operator_portal.url + SIGN_IN_PATH)  # Second tab loads while the first is ready
    _enabled(page)  # First tab enables sign-in
    _enabled(second)  # Second tab enables sign-in too
    first_value = page.evaluate(READ_IDENTITY_SCRIPT)  # Identifier that the first tab reads
    second_value = second.evaluate(READ_IDENTITY_SCRIPT)  # Identifier that the second tab reads
    assert isinstance(first_value, str) and first_value != ""  # A real identifier exists
    assert first_value == second_value  # Both tabs share the one identifier
    cookies = [cookie for cookie in page.context.cookies() if cookie["name"] == COOKIE_NAME]  # Browser cookies
    assert len(cookies) == 1  # Exactly one identity cookie in this context
    assert cookies[0]["httpOnly"] is True  # Scripts cannot read the cookie
    assert cookies[0]["value"] == first_value  # The cookie holds the shared identifier
    second.close()  # Tidy up the second tab


def test_blocked_storage_keeps_sign_in_disabled_with_a_fixed_sentence(
    page: Any,
    operator_portal: OperatorPortal,
) -> None:
    """When IndexedDB cannot open, sign-in stays disabled and the fixed storage sentence is shown."""
    context = page.context.browser.new_context()  # Isolated context, so the block does not leak elsewhere
    context.add_init_script(
        "Object.defineProperty(window, 'indexedDB', { value: { open() { throw new Error('blocked'); } } });"
    )
    blocked = context.new_page()  # A tab whose storage is unavailable
    blocked.goto(operator_portal.url + SIGN_IN_PATH)  # The handshake cannot read an identifier
    blocked.wait_for_selector(f"{SENTENCE_SELECTOR}[data-reason='identity_unavailable']", timeout=10000)
    assert blocked.is_disabled(SUBMIT_SELECTOR) is True  # Sign-in stays disabled
    assert "identity_unavailable" in blocked.get_attribute(SENTENCE_SELECTOR, "data-reason")  # Fixed reason shown
    context.close()  # The isolated context is removed


def test_conflicting_cookie_keeps_sign_in_disabled_and_leaves_the_cookie_unchanged(
    page: Any,
    operator_portal: OperatorPortal,
) -> None:
    """A cookie that differs from the shared identifier is refused with a fixed sentence, and is never replaced."""
    context = page.context.browser.new_context()  # Isolated context with a stale identity cookie
    context.add_cookies(
        [{"name": COOKIE_NAME, "value": "synthetic-conflict-identity-0001-abcdefgh", "url": operator_portal.url}]
    )
    conflicted = context.new_page()  # A tab whose cookie disagrees with its storage
    conflicted.goto(operator_portal.url + SIGN_IN_PATH)  # The handshake is refused with a conflict
    conflicted.wait_for_selector(f"{SENTENCE_SELECTOR}[data-reason='browser_identity_conflict']", timeout=10000)
    assert conflicted.is_disabled(SUBMIT_SELECTOR) is True  # Sign-in stays disabled
    cookies = [cookie for cookie in context.cookies() if cookie["name"] == COOKIE_NAME]  # The browser's cookies
    assert [cookie["value"] for cookie in cookies] == ["synthetic-conflict-identity-0001-abcdefgh"]  # Unchanged
    context.close()  # The isolated context is removed
