"""Fake HTTP objects shared by the mocked mistapi login tests. No test uses the network."""

from __future__ import annotations

from typing import Any


class FakeHttpResponse:
    """Minimal stand-in for a requests response."""

    def __init__(self, status_code: int, body: Any) -> None:
        """Store the status and the JSON body."""
        self.status_code = status_code  # HTTP status returned by the fake
        self._body = body  # JSON body returned by the fake
        self.headers: dict[str, str] = {}  # No pagination link
        self.text = str(body)  # Raw text used by the SDK response parser

    def json(self) -> Any:
        """Return the stored JSON body."""
        return self._body  # Parsed body


class FakeHttpSession:
    """Routes each request to a canned response and records every call."""

    def __init__(self, routes: dict[str, FakeHttpResponse]) -> None:
        """Store the path-to-response map and an empty call log."""
        self.routes = routes  # Canned replies keyed by the URL path
        self.calls: list[tuple[str, str]] = []  # Method and path of each request
        self.headers: dict[str, str] = {}  # Accepted for SDK compatibility
        self.cookies: dict[str, str] = {"csrftoken": "mocked-csrf"}  # CSRF cookie the SDK reads after login
        self.proxies: dict[str, str] = {}  # Accepted for SDK compatibility

    def _reply(self, method: str, url: str) -> FakeHttpResponse:
        """Return the canned reply for a path, or fail on an unexpected path."""
        path = "/" + url.split("/", 3)[-1] if "://" in url else url  # Keep only the path
        self.calls.append((method, path))  # Record the request before answering
        if path not in self.routes:  # Any unplanned request is a test failure
            raise AssertionError(f"Unexpected {method} {path}")  # Fail the test loudly
        return self.routes[path]  # Canned reply

    def post(self, url: str, json: Any = None) -> FakeHttpResponse:  # pylint: disable=redefined-builtin
        """Answer a POST with the canned reply."""
        return self._reply("POST", url)  # Canned reply

    def get(self, url: str) -> FakeHttpResponse:
        """Answer a GET with the canned reply."""
        return self._reply("GET", url)  # Canned reply
