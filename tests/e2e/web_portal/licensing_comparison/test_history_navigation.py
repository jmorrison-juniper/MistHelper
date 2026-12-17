"""Verify that menu 238 opens the organization license history page from the operations portal."""

from __future__ import annotations

import re
import socket
import threading
from collections.abc import Iterator
from typing import Any

import pytest
from playwright.sync_api import expect

READY_TIMEOUT_MS = 15000  # One page load must not block the suite.


def _free_port() -> int:
    """Return a port that no other process holds right now."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))  # Port zero asks the operating system for a free port.
        return int(probe.getsockname()[1])


@pytest.fixture(scope="module")
def portal_url(flask_app: Any) -> Iterator[str]:
    """Serve the real portal in this process and return its base address."""
    from werkzeug.serving import make_server

    server = make_server("127.0.0.1", _free_port(), flask_app, threaded=True)  # Never a fixed port.
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()  # Release the port for later tests.
        thread.join(timeout=10)


class _RecordingExecutor:
    """Fail the test if the generic operation runner is ever asked to start menu 238."""

    def __init__(self) -> None:
        """Record each start request so the test can check that none arrived."""
        self.started: list[str] = []  # Menu numbers that reached the generic runner.

    def start_operation(self, menu_number: str, _parameters: dict) -> dict:
        """Record the start request and report success, so a missing refusal is visible."""
        self.started.append(menu_number)  # A started menu 238 means the refusal is missing.
        return {"run_id": "should-not-run"}


def test_generic_run_of_menu_238_is_refused_and_names_the_history_page(
    client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A direct POST for menu 238 returns 400 with the history URL and never starts the runner."""
    executor = _RecordingExecutor()  # Stands in for the real runner, so no operation can start.
    monkeypatch.setitem(client.application.config, "OPERATION_EXECUTOR", executor)
    page = client.get("/operations").get_data(as_text=True)  # Read a page so the CSRF token exists.
    tokens = re.findall(r'<meta name="csrf-token" content="([^"]+)"', page)
    assert len(tokens) == 1  # The page must provide exactly one token for the POST.
    response = client.post("/api/operations/run", json={"menu_number": "238"}, headers={"X-CSRFToken": tokens[0]})
    body = response.get_json()
    assert response.status_code == 400  # A generic run is refused, not accepted.
    assert body["workflow_url"] == "/license-history"  # The refusal names the dedicated page.
    assert "license history page" in body["error"]  # The operator sees why the run stopped.
    assert executor.started == []  # The generic runner never received menu 238.


def test_clicking_menu_238_on_the_operations_page_opens_the_history_page(page: Any, portal_url: str) -> None:
    """From the operations page, menu 238 navigates to the organization license history page."""
    page.goto(f"{portal_url}/operations", wait_until="networkidle", timeout=READY_TIMEOUT_MS)
    page.wait_for_selector(".op-item", state="attached", timeout=READY_TIMEOUT_MS)
    menu_item = page.get_by_test_id("msp-license-menu")
    headers = page.locator("[data-testid='operation-accordion'] button")
    for index in range(headers.count()):  # Open each category until the menu row is visible to a user.
        if menu_item.is_visible():
            break
        headers.nth(index).click()
        page.wait_for_timeout(250)  # Let the accordion animation settle.
    expect(menu_item).to_be_visible()  # The operator can see the menu row before clicking it.
    menu_item.click()
    page.wait_for_url("**/license-history", timeout=READY_TIMEOUT_MS)  # Navigation, not a generic run panel.
    expect(page.get_by_test_id("license-history-root")).to_be_visible()  # The dedicated page is shown.
    assert page.url.endswith("/license-history")  # The address is the history page.
