"""Fake HTTP objects and a fail-closed network guard for the mocked mistapi login tests."""

from __future__ import annotations

import socket
import threading
from typing import Any

import requests


def _refuse_network(*args: Any, **kwargs: Any) -> None:
    """Fail any socket use, so a mocked test that reaches the network stops at once."""
    raise AssertionError("Unexpected network access in a mocked mistapi test")


def block_network(monkeypatch: Any) -> None:
    """Patch the socket entry points for one test, and restore them after the test."""
    monkeypatch.setattr(socket.socket, "connect", _refuse_network)  # Direct connections
    monkeypatch.setattr(socket, "create_connection", _refuse_network)  # Library connections, such as requests
    monkeypatch.setattr(socket, "getaddrinfo", _refuse_network)  # Name lookups before any connection


def install_network_block() -> None:
    """Patch the socket entry points for the life of a child process."""
    socket.socket.connect = _refuse_network  # type: ignore[method-assign]  # Child processes have no monkeypatch
    socket.create_connection = _refuse_network  # type: ignore[assignment]  # Same guard in the child
    socket.getaddrinfo = _refuse_network  # type: ignore[assignment]  # Same guard in the child


class FakeHttpResponse(requests.Response):
    """Minimal stand-in for a requests response."""

    def __init__(self, status_code: int, body: Any) -> None:
        """Store the status and the JSON body."""
        super().__init__()  # Supply the requests response behavior that the SDK expects.
        self.status_code = status_code  # HTTP status returned by the fake
        self._body = body  # JSON body returned by the fake
        self._content = str(body).encode("utf-8")  # Give the SDK a synthetic response body.
        self.request = requests.Request("GET", "https://api.mist.com/").prepare()  # Supply safe request headers.

    def json(self) -> Any:
        """Return the stored JSON body."""
        return self._body  # Parsed body


HANG_STATUS = -1  # Route status that stalls the call until a test releases it, bounded to protect the suite


class FakeHttpSession:
    """Routes each request to a canned response and records every call."""

    def __init__(self, routes: dict[str, FakeHttpResponse]) -> None:
        """Store the path-to-response map and an empty call log."""
        self.routes = routes  # Canned replies keyed by the URL path
        self.calls: list[tuple[str, str]] = []  # Method and path of each request
        self.release = threading.Event()  # Lets a test end a stalled call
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

    def post(
        self, url: str, json: Any = None, headers: Any = None
    ) -> FakeHttpResponse:  # pylint: disable=redefined-builtin
        """Answer a POST with the canned reply. The SDK sends headers on every POST, so they are accepted here."""
        return self._reply("POST", url)  # Canned reply

    def get(self, url: str) -> FakeHttpResponse:
        """Answer a GET with the canned reply, stalling first when the route asks for it."""
        reply = self._reply("GET", url)  # Record the request and find the canned reply
        if reply.status_code == HANG_STATUS:  # The route models a Mist call that never answers
            self.release.wait(timeout=30)  # Stall until a test releases it, but never forever
        return reply  # Returned only after the stall ends
