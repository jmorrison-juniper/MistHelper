"""Serve the licensing pages with a synthetic operator account and no Mist access."""

from collections.abc import Iterator
from ipaddress import ip_network
from pathlib import Path
from threading import Thread
from typing import Any

import pytest
from flask import Flask
from jinja2 import ChoiceLoader, FileSystemLoader
from werkzeug.serving import make_server

from src.interfaces.portals.licensing_comparison import licensing_comparison_bp
from src.interfaces.portals.licensing_comparison.export.operator_access.operator_routes import (
    RUNTIME_KEY,
    OperatorPortalRuntime,
)
from web_portal.services.config import SecurityMiddleware

CLOUD_HOSTS = ["api.mist.com", "api.eu.mist.com"]  # Synthetic cloud list, as the server supplies it.
TEST_EMAIL = "operator@example.invalid"  # A reserved domain, so no real account is named.


class ForbiddenMistSession:
    """Fail on any use, so a test proves that the page made no Mist call."""

    def __getattr__(self, name: str) -> Any:
        """Raise on every attribute read.

        Args:
            name: The attribute that the code tried to read.

        Raises:
            AssertionError: Always, because a browser test must not reach Mist.
        """
        raise AssertionError(f"A browser test reached the Mist session through {name!r}.")


def signed_out_account() -> dict[str, Any]:
    """Describe an operator session that has not signed in.

    Returns:
        The account context that the server supplies for a signed-out operator.
    """
    return {
        "mode": "operator",
        "state": "signed_out",
        "account_email": None,
        "expires_at_utc": None,
        "cloud_hosts": CLOUD_HOSTS,
        "transport_secure": True,
    }  # Operator mode with no session.


def signed_in_account() -> dict[str, Any]:
    """Describe an operator session that has signed in.

    Returns:
        The account context that the server supplies for a signed-in operator.
    """
    return {
        "mode": "operator",
        "state": "signed_in",
        "account_email": TEST_EMAIL,
        "expires_at_utc": "2026-12-17T09:51:02Z",
        "cloud_hosts": CLOUD_HOSTS,
        "transport_secure": True,
    }  # Operator mode with a live session.


class OperatorPortal:
    """Hold the running server address and the account that the next page load renders."""

    def __init__(self, url: str, settings: dict[str, Any], runtime: OperatorPortalRuntime) -> None:
        """Store the address and the mutable page settings.

        Args:
            url: The base address of the running test server.
            settings: The dictionary that the context processor reads on each render.
        """
        self.url = url  # Base address for every browser navigation.
        self._settings = settings  # Shared with the context processor.
        self.runtime = runtime

    def use(self, account: dict[str, Any] | None) -> None:
        """Choose the account context for the next page load.

        Args:
            account: The account dictionary that the server supplies to the templates.
        """
        self._settings["account"] = account  # None selects the real browser-session runtime.


@pytest.fixture
def operator_portal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[OperatorPortal]:
    """Run the licensing blueprint and the sign-in page on a loopback port.

    Args:
        tmp_path: A temporary directory for the portal data.

    Yields:
        A handle with the server address and the account selector.
    """
    repository_root = Path(__file__).resolve().parents[5]  # The grouped browser fixture remains below the repository.
    portal_root = repository_root / "web_portal"  # Shared shell templates and static files.
    licensing_templates = (
        repository_root / "src/interfaces/portals/licensing_comparison/templates"
    )  # Feature templates.
    settings: dict[str, Any] = {"account": signed_out_account()}  # Default to a signed-out operator.
    app = Flask(
        __name__, static_folder=str(portal_root / "static"), static_url_path="/static"
    )  # Same shell as the portal.
    app.jinja_loader = ChoiceLoader(
        [FileSystemLoader(portal_root / "templates"), FileSystemLoader(licensing_templates)]
    )  # Load the shell and the licensing templates.
    app.config.update(
        TESTING=True,
        SECRET_KEY="operator-account-test-key",
        APISESSION=ForbiddenMistSession(),  # Any Mist use fails the test.
        ORG_ID="org-1",
        ORG_NAME="Primary",
        DATA_DIR=str(tmp_path),
        PORTAL={
            "title": "MistHelper",
            "theme": "magenta",
            "accent_color": "#E20074",
            "logo_url": "/static/img/logo-default.svg",
            "web_port": 8055,  # Trusted port, as the portal loader provides it
        },
        LICENSING_COMPARISON_NAV_ENABLED=True,
    )  # Keep every route inside a temporary directory.
    actual_account = OperatorPortalRuntime.account
    monkeypatch.setattr(
        OperatorPortalRuntime,
        "account",
        lambda runtime: settings["account"] if settings["account"] is not None else actual_account(runtime),
    )
    SecurityMiddleware().apply(app, allowed_ips=[ip_network("127.0.0.0/8")])
    app.register_blueprint(licensing_comparison_bp)  # Register the feature routes under test.
    runtime = app.extensions[RUNTIME_KEY]

    for endpoint, path in (
        ("dashboard.dashboard", "/"),
        ("data.data_browser", "/data"),
        ("operations.operations_page", "/operations"),
        ("maps.maps_page", "/maps"),
        ("websockets.page", "/websockets"),
    ):
        app.add_url_rule(path, endpoint, lambda: "Synthetic shell destination")  # Shell links need a target.
    server = make_server("127.0.0.1", 0, app, threaded=True)  # Bind to loopback on a free port.
    thread = Thread(target=server.serve_forever, daemon=True)  # Serve in the background.
    thread.start()  # Start the server for this test.
    try:
        yield OperatorPortal(f"http://127.0.0.1:{server.server_port}", settings, runtime)
    finally:
        server.shutdown()  # Stop the server.
        thread.join(timeout=5)  # Wait for the server thread.
        server.server_close()  # Release the port.
        runtime.close()
