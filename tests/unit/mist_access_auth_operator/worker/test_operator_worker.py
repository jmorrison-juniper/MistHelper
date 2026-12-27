"""Tests for the long-lived operator worker, with mocked HTTP and synthetic operators only.

The worker keeps one authenticated SDK session. The tests cover the read allowlist,
login gating, bounded and projected replies, isolation between two operators, and
worker termination. Child processes receive only synthetic data, and no test reaches Mist.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess  # nosec B404 - The tests run the current interpreter with a fixed argument list.
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest
import requests
from mistapi import APISession

from src.mist.access.auth.operator.worker.worker import (
    MAX_REQUEST_BYTES,
    MAX_RESULT_ITEMS,
    OperatorWorker,
    allowed_cloud_hosts,
    serve_lines,
    session_lifetime_seconds,
    validated_cloud_host,
)
from src.mist.access.auth.operator.worker.worker_process import OperatorApiSession, clear_shared_environment
from tests.unit.mist_access_auth_operator.worker.fake_mist_http import HANG_STATUS, FakeHttpResponse, FakeHttpSession

REPO_ROOT = Path(__file__).resolve().parents[4]  # Repository root, so child processes can import src and tests
RAW_MARKER = "RAW-MIST-WORKER-MARKER-91c2"  # Synthetic error text that must never appear in a reply
OPERATOR_A_USER = "aaaaaaaa-0000-0000-0000-00000000000a"  # Synthetic operator one
OPERATOR_B_USER = "bbbbbbbb-0000-0000-0000-00000000000b"  # Synthetic operator two
ORG_A = "11111111-1111-1111-1111-111111111111"  # Organization granted to operator one only
ORG_B = "22222222-2222-2222-2222-222222222222"  # Organization granted to operator two only
SYNTHETIC_PASSWORD = "synthetic-password-not-real"  # Synthetic secret, not a real credential
SYNTHETIC_CLOUD_HOST = "api.mist.com"  # Synthetic regional host, which is in the SDK catalog


def _operator_routes(user_id: str, org_id: str, sites: Any) -> dict[str, list[Any]]:
    """Return canned Mist replies for one synthetic operator, as status and body pairs."""
    self_body = {  # The self body carries a field the worker must not return
        "id": user_id,
        "email": f"{user_id[:8]}@example.com",
        "two_factor_required": False,
        "privileges": [{"org_id": org_id, "role": "admin", "scope": "org"}],
        "private_note": RAW_MARKER,
    }
    return {
        "/api/v1/login": [200, {}],  # Password accepted
        "/api/v1/self": [200, self_body],  # Identity and grants
        f"/api/v1/orgs/{org_id}/sites": [200, sites],  # Sites for the granted org
    }


def _sites(count: int, name_length: int = 8, org_id: str = ORG_A) -> list[dict[str, Any]]:
    """Build synthetic site rows with a nested field the worker must not return."""
    return [
        {
            "id": f"00000000-0000-4000-8000-{index:012x}",
            "org_id": org_id,
            "name": "n" * name_length,
            "secret_setting": {"nested": RAW_MARKER},
        }
        for index in range(count)
    ]


def _http_responses(routes: dict[str, list[Any]]) -> dict[str, FakeHttpResponse]:
    """Give synthetic site lists explicit single-page evidence."""
    responses = {path: FakeHttpResponse(route[0], route[1]) for path, route in routes.items()}
    for path, route in routes.items():
        body = route[1]
        if path.endswith("/sites") and isinstance(body, list):
            responses[path].headers = {
                "X-Page-Total": str(len(body)),
                "X-Page-Limit": str(max(1, len(body))),
                "X-Page-Page": "1",
            }
        if len(route) == 3:
            responses[path].headers = route[2]
    return responses


def _in_process_worker(
    monkeypatch: pytest.MonkeyPatch,
    routes: dict[str, list[Any]],
    session_class: type[FakeHttpSession] = FakeHttpSession,
    request_timeout_seconds: float = 20.0,
) -> tuple[OperatorWorker, FakeHttpSession]:
    """Build a worker with a real SDK client whose HTTP goes to the fake."""
    monkeypatch.delenv("MIST_APITOKEN", raising=False)  # No shared token in the environment
    monkeypatch.delenv("MIST_API_TOKEN", raising=False)  # Same for the alternate name
    fake = session_class(_http_responses(routes))  # Canned HTTP
    api = APISession(host="api.mist.com", show_cli_notif=False)  # No request is sent at construction
    monkeypatch.setattr(api, "_new_session", lambda: fake)  # Login builds its client through this hook
    return (
        OperatorWorker(api, request_timeout_seconds=request_timeout_seconds),
        fake,
    )  # The worker owns this client alone


def _login(worker: OperatorWorker) -> dict[str, Any]:
    """Send the synthetic login request and return the reply."""
    return worker.handle(
        {
            "op": "login",
            "credentials": {
                "email": "synthetic@example.com",
                "password": SYNTHETIC_PASSWORD,
                "cloud_host": SYNTHETIC_CLOUD_HOST,
            },
        }
    )


def test_synthetic_response_matches_sdk_status_and_header_contract(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The SDK reads synthetic request headers and handles HTTP errors without fixture exceptions."""
    worker, fake = _in_process_worker(monkeypatch, _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1)))
    with caplog.at_level(logging.ERROR, logger="mistapi"):  # Detect exceptions that the SDK would otherwise catch.
        reply = _login(worker)  # Exercise the real SDK against the synthetic HTTP session.
    assert reply["ok"] is True  # Successful synthetic responses must authenticate.
    assert fake.calls.count(("GET", "/api/v1/self")) >= 1  # The SDK exercised its response handler.
    assert not [record for record in caplog.records if record.name == "mistapi" and record.levelno >= logging.ERROR]
    with pytest.raises(requests.HTTPError) as error:  # Failed HTTP responses must follow requests semantics.
        FakeHttpResponse(403, {}).raise_for_status()
    assert error.value.response is not None and error.value.response.status_code == 403


def test_password_session_preserves_http_429_after_sdk_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    """A password session reports HTTP 429 after bounded retries without rotating a missing token."""
    monkeypatch.delenv("MIST_APITOKEN", raising=False)  # Prevent an unrelated token from changing the login path.
    monkeypatch.delenv("MIST_API_TOKEN", raising=False)  # Clear the alternate token variable for this test.
    routes = _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1))  # Use only synthetic HTTP responses.
    routes[f"/api/v1/orgs/{ORG_A}/sites"] = [429, {"detail": RAW_MARKER}]  # Rate limit the site read.
    fake = FakeHttpSession(
        {path: FakeHttpResponse(status, body) for path, (status, body) in routes.items()}
    )  # Record every SDK request.
    api = OperatorApiSession(host="api.mist.com", show_cli_notif=False)  # Use the production session type.
    monkeypatch.setattr(api, "_new_session", lambda: fake)  # Send no real network requests.
    monkeypatch.setattr(api, "_handle_rate_limit", lambda _response, _attempt: None)  # Avoid real retry waits.
    worker = OperatorWorker(api)  # Bind the session to one operator.
    assert _login(worker)["ok"] is True  # Authenticate before the restricted read.
    before = len(fake.calls)  # Exclude login requests from the retry count.
    reply = worker.handle({"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}})
    assert reply == {"ok": False, "reason": "upstream_error", "status": 429}  # Preserve the final status.
    assert fake.calls[before:] == [("GET", f"/api/v1/orgs/{ORG_A}/sites")] * 4  # SDK retry limit remains in force


def test_operator_session_preserves_sdk_token_rotation(monkeypatch: pytest.MonkeyPatch) -> None:
    """A session with a token retains the SDK token rotation behavior."""
    api = OperatorApiSession(host="api.mist.com", show_cli_notif=False)  # No network request is made.
    api._apitoken = ["synthetic-token"]  # Supply an in-memory token solely for this test.
    delegated: list[bool] = []  # Record whether the SDK implementation receives the call.
    monkeypatch.setattr(APISession, "_next_apitoken", lambda _session: delegated.append(True))
    api._next_apitoken()  # A nonempty token list must use the original SDK behavior.
    assert delegated == [True]  # The worker does not replace token rotation


def test_read_before_login_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """A read before a verified login is refused and sends no request."""
    worker, fake = _in_process_worker(monkeypatch, _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1)))  # Routes unused
    reply = worker.handle({"op": "read", "name": "self"})  # No login yet
    assert reply == {"ok": False, "reason": "not_authenticated"}  # Refused
    assert fake.calls == []  # No Mist request was sent


def test_self_read_returns_only_allowed_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    """After login, the self read returns only the allowlisted fields."""
    worker, _ = _in_process_worker(monkeypatch, _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1)))
    assert _login(worker)["identity"]["mist_user_id"] == OPERATOR_A_USER  # Verified identity
    reply = worker.handle({"op": "read", "name": "self"})  # The allowlisted self read
    assert reply["ok"] is True and reply["data"] == {
        "id": OPERATOR_A_USER,
        "email": f"{OPERATOR_A_USER[:8]}@example.com",
    }
    assert RAW_MARKER not in json.dumps(reply)  # The private field never leaves the worker


def test_unlisted_operation_is_refused_without_a_request(monkeypatch: pytest.MonkeyPatch) -> None:
    """A name that is not on the allowlist is refused, and no request is sent."""
    worker, fake = _in_process_worker(monkeypatch, _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1)))
    _login(worker)  # Verified operator
    calls_before = len(fake.calls)  # Count the requests made so far
    reply = worker.handle({"op": "read", "name": "org_delete"})  # Not on the allowlist
    assert reply == {"ok": False, "reason": "operation_not_allowed"}  # Refused
    assert len(fake.calls) == calls_before  # No new request was sent


def test_sites_of_a_granted_org_are_projected(monkeypatch: pytest.MonkeyPatch) -> None:
    """The org read returns only id and name, and nested values are dropped."""
    worker, _ = _in_process_worker(monkeypatch, _operator_routes(OPERATOR_A_USER, ORG_A, _sites(2)))
    _login(worker)  # Verified operator with a grant for ORG_A
    reply = worker.handle({"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}})  # Granted org
    assert reply["ok"] is True and reply["truncated"] is False  # Two rows fit
    assert reply["data"] == [
        {"id": row["id"], "name": row["name"]} for row in _sites(2)
    ]  # Projected rows without source metadata
    assert RAW_MARKER not in json.dumps(reply)  # The nested value never leaves the worker


def test_org_outside_the_grant_is_refused_without_a_request(monkeypatch: pytest.MonkeyPatch) -> None:
    """An organization the operator was not granted is refused before any request."""
    worker, fake = _in_process_worker(monkeypatch, _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1)))
    _login(worker)  # Verified operator with a grant for ORG_A only
    calls_before = len(fake.calls)  # Count the requests made so far
    reply = worker.handle({"op": "read", "name": "org_sites", "args": {"org_id": ORG_B}})  # Not granted
    assert reply == {"ok": False, "reason": "org_not_permitted"}  # Refused
    assert len(fake.calls) == calls_before  # No request for the foreign org


@pytest.mark.parametrize("org_id", ["../other", "not-a-uuid", "", ORG_A + "\n"])
def test_malformed_org_id_is_refused_before_any_request(monkeypatch: pytest.MonkeyPatch, org_id: str) -> None:
    """A path fragment or a non-UUID value is refused as invalid, with no request."""
    worker, fake = _in_process_worker(monkeypatch, _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1)))
    _login(worker)  # Verified operator
    calls_before = len(fake.calls)  # Count the requests made so far
    reply = worker.handle({"op": "read", "name": "org_sites", "args": {"org_id": org_id}})  # Malformed id
    assert reply == {"ok": False, "reason": "invalid_arguments"}  # Refused as invalid
    assert len(fake.calls) == calls_before  # No request was built from the value


def test_failed_login_closes_the_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed password login returns a reason, and every later command is refused."""
    routes = {"/api/v1/login": [401, {"detail": RAW_MARKER}]}  # Password rejected
    worker, fake = _in_process_worker(monkeypatch, routes)
    reply = _login(worker)  # Wrong password path
    assert reply == {"ok": False, "reason": "worker_unavailable"}  # The SDK discards the status
    assert RAW_MARKER not in json.dumps(reply)  # The Mist detail is dropped
    assert worker.is_closed is True  # The worker is closed by the failure
    later = worker.handle({"op": "read", "name": "self"})  # A command after the failure
    assert later == {"ok": False, "reason": "worker_closed"}  # Refused
    assert fake.calls == [("POST", "/api/v1/login")]  # Nothing ran after the failed login


def test_shutdown_refuses_every_later_command(monkeypatch: pytest.MonkeyPatch) -> None:
    """After shutdown, the worker refuses reads and a second login."""
    worker, fake = _in_process_worker(monkeypatch, _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1)))
    _login(worker)  # Verified operator
    assert worker.handle({"op": "shutdown"}) == {"ok": True, "reason": "shutdown"}  # Stop the worker
    calls_before = len(fake.calls)  # Count the requests made so far
    assert worker.handle({"op": "read", "name": "self"}) == {"ok": False, "reason": "worker_closed"}  # Refused
    assert worker.handle({"op": "login", "credentials": {}}) == {"ok": False, "reason": "worker_closed"}  # Refused
    assert len(fake.calls) == calls_before  # No request after shutdown


def test_upstream_error_returns_status_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """A Mist error returns the HTTP status. The body never reaches the reply."""
    routes = _operator_routes(OPERATOR_A_USER, ORG_A, [])  # Login and self are valid
    routes[f"/api/v1/orgs/{ORG_A}/sites"] = [500, {"detail": RAW_MARKER}]  # Mist fails the site read
    worker, _ = _in_process_worker(monkeypatch, routes)
    _login(worker)  # Verified operator
    reply = worker.handle({"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}})  # Failing read
    assert reply == {"ok": False, "reason": "upstream_error", "status": 500}  # Status only
    assert RAW_MARKER not in json.dumps(reply)  # The error body is dropped


def test_long_list_is_truncated_and_marked(monkeypatch: pytest.MonkeyPatch) -> None:
    """A list over the row bound returns the bound and sets the truncated flag."""
    worker, _ = _in_process_worker(monkeypatch, _operator_routes(OPERATOR_A_USER, ORG_A, _sites(MAX_RESULT_ITEMS + 5)))
    _login(worker)  # Verified operator
    reply = worker.handle({"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}})  # Long list
    assert reply["ok"] is True and reply["truncated"] is True  # The cut is visible to the caller
    assert len(reply["data"]) == MAX_RESULT_ITEMS  # The row bound holds


def test_oversized_reply_is_refused_not_cut(monkeypatch: pytest.MonkeyPatch) -> None:
    """A reply over the byte bound is refused, not sent as a partial value."""
    worker, _ = _in_process_worker(
        monkeypatch, _operator_routes(OPERATOR_A_USER, ORG_A, _sites(MAX_RESULT_ITEMS, 1000))
    )
    _login(worker)  # Verified operator
    reply = worker.handle({"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}})  # About 100 KB of names
    assert reply == {"ok": False, "reason": "result_too_large"}  # Refused as a whole


def test_empty_input_sends_no_reply_or_request(monkeypatch: pytest.MonkeyPatch) -> None:
    """An immediate end of input must not start an operator command."""
    worker, fake = _in_process_worker(monkeypatch, {})  # No HTTP route is valid before a command.
    replies: list[str] = []  # Capture any spurious response to the parent.
    serve_lines(worker, [], replies.append)  # The parent closed its pipe before the first line.
    assert replies == []  # An empty stream is not a malformed request.
    assert fake.calls == []  # The worker must not contact Mist at startup.


def test_serve_lines_refuses_malformed_and_oversized_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bad lines get fixed replies, and the worker keeps reading after each one."""
    worker, _ = _in_process_worker(monkeypatch, _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1)))
    replies: list[dict[str, Any]] = []  # Every line the worker writes
    lines = ["not json\n", "[1, 2]\n", "x" * (MAX_REQUEST_BYTES + 1) + "\n", json.dumps({"op": "shutdown"}) + "\n"]
    serve_lines(worker, lines, lambda text: replies.append(json.loads(text)))  # Feed the lines to the loop
    assert replies == [
        {"ok": False, "reason": "malformed_request"},
        {"ok": False, "reason": "malformed_request"},
        {"ok": False, "reason": "request_too_large"},
        {"ok": True, "reason": "shutdown"},
    ]  # Each bad line got one fixed reply, and shutdown still ran
    assert worker.is_closed is True  # The loop stopped after the shutdown reply


def test_two_operator_sessions_stay_isolated(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each worker reads only its own identity, its own grant, and its own HTTP session."""
    worker_a, fake_a = _in_process_worker(monkeypatch, _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1)))
    routes_b = _operator_routes(OPERATOR_B_USER, ORG_B, _sites(1, org_id=ORG_B))
    worker_b, fake_b = _in_process_worker(monkeypatch, routes_b)
    _login(worker_a)  # Operator one logs in
    _login(worker_b)  # Operator two logs in
    assert worker_a.handle({"op": "read", "name": "self"})["data"]["id"] == OPERATOR_A_USER  # A sees A
    assert worker_b.handle({"op": "read", "name": "self"})["data"]["id"] == OPERATOR_B_USER  # B sees B
    assert worker_a.handle({"op": "read", "name": "org_sites", "args": {"org_id": ORG_B}}) == {
        "ok": False,
        "reason": "org_not_permitted",
    }  # A cannot reach B's org
    assert all(path != f"/api/v1/orgs/{ORG_B}/sites" for _, path in fake_a.calls)  # A's HTTP never asked for B's org
    assert all(path != f"/api/v1/orgs/{ORG_A}/sites" for _, path in fake_b.calls)  # B's HTTP never asked for A's org


CHILD_WORKER_SCRIPT = """
import json, sys
protocol_out = sys.stdout  # Replies go to the real stdout, the only channel the parent reads
sys.stdout = sys.stderr  # Any stray print lands on stderr, so it cannot corrupt the reply stream
from tests.unit.mist_access_auth_operator.worker.fake_mist_http import (
    FakeHttpSession, install_network_block,
)
from tests.unit.mist_access_auth_operator.worker.test_operator_worker import _http_responses
install_network_block()  # Any socket use in the worker fails at once
from mistapi import APISession
from src.mist.access.auth.operator.worker.worker import OperatorWorker, run_stdio_worker, serve_lines

def write_reply(line):  # One reply per request, flushed at once
    protocol_out.write(line + chr(10))  # Newline terminates one reply line
    protocol_out.flush()

with open(sys.argv[1], encoding="utf-8") as handle:  # Synthetic Mist replies for this one operator
    canned = json.load(handle)
fake = FakeHttpSession(_http_responses(canned))
api = APISession(host="api.mist.com", show_cli_notif=False, console_log_level=0)
api._new_session = lambda: fake
timeout = float(sys.argv[2])  # Deadline for each command, set by the parent
if "--no-silence" in sys.argv:  # Negative control: bypass the entry point, so the SDK output stays on
    serve_lines(OperatorWorker(api, request_timeout_seconds=timeout), sys.stdin, write_reply)
else:  # Production path: the entry point silences the SDK before any authentication
    sys.exit(run_stdio_worker(api, sys.stdin, write_reply, timeout))
"""


class ChildWorker:
    """Parent-side handle for one worker process. Its stderr is drained into memory, never a file."""

    def __init__(
        self,
        tmp_path: Path,
        name: str,
        routes: dict[str, list[Any]],
        timeout_seconds: float = 20.0,
        silence: bool = True,
    ) -> None:
        """Start a worker process whose only canned data is the synthetic routes file."""
        routes_file = tmp_path / f"{name}-routes.json"  # Synthetic replies for this operator, the test input
        routes_file.write_text(json.dumps(routes), encoding="utf-8")  # Written before the child starts
        self._stderr_chunks: list[str] = []  # Everything the child wrote to stderr, held in memory only
        environment = {
            key: value for key, value in os.environ.items() if not key.startswith("MIST_")
        }  # Drop shared tokens
        environment["PYTHONPATH"] = str(REPO_ROOT)  # Let the child import src and tests
        arguments = [sys.executable, "-c", CHILD_WORKER_SCRIPT, str(routes_file), str(timeout_seconds)]  # Child command
        if not silence:  # Negative control for the containment test
            arguments.append("--no-silence")  # Keep the SDK console and logger on in the child
        self.process = subprocess.Popen(  # Fixed argument list, requests arrive only on stdin
            arguments,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=str(REPO_ROOT),
            env=environment,
        )
        self._drain = threading.Thread(target=self._drain_stderr, daemon=True)  # Keeps the pipe from filling
        self._drain.start()  # Start draining before the child can block on stderr

    def _drain_stderr(self) -> None:
        """Read stderr until the child closes it, and keep each line in memory."""
        assert self.process.stderr is not None  # The pipe is open
        for line in iter(self.process.stderr.readline, ""):  # Stop at end of file
            self._stderr_chunks.append(line)  # Keep the line for the containment check

    def stderr_text(self) -> str:
        """Return everything the child wrote to stderr so far."""
        return "".join(self._stderr_chunks)  # Joined in arrival order

    def send(self, request: dict[str, Any]) -> dict[str, Any]:
        """Send one request and return the one reply line."""
        assert self.process.stdin is not None and self.process.stdout is not None  # Pipes are open
        self.process.stdin.write(json.dumps(request) + "\n")  # One request per line
        self.process.stdin.flush()  # Deliver it now
        return json.loads(self.process.stdout.readline())  # One reply per request

    def close_input(self) -> None:
        """Close stdin, which ends the worker loop without a shutdown command."""
        assert self.process.stdin is not None  # The pipe is open
        self.process.stdin.close()  # The worker sees end of input

    def stop(self) -> None:
        """Kill the process if it is still running, close its pipes, and join the stderr reader."""
        if self.process.poll() is None:  # A worker still alive after a failure
            self.process.kill()  # Terminate it
            self.process.wait(timeout=30)  # Reap the process
        for pipe in (self.process.stdin, self.process.stdout, self.process.stderr):  # Release every pipe
            if pipe is not None and not pipe.closed:  # Skip a pipe that is already closed
                pipe.close()  # Close it
        self._drain.join(timeout=30)  # The reader ends once stderr is closed


def test_child_workers_hold_separate_sessions_and_terminate(tmp_path: Path) -> None:
    """Two worker processes answer only for their own operator, and each exits on shutdown."""
    child_a = ChildWorker(tmp_path, "a", _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1)))  # Operator one
    routes_b = _operator_routes(OPERATOR_B_USER, ORG_B, _sites(1, org_id=ORG_B))  # Second operator's sites
    child_b = ChildWorker(tmp_path, "b", routes_b)  # Operator two
    try:
        login_a = child_a.send(
            {
                "op": "login",
                "credentials": {
                    "email": "a@example.com",
                    "password": SYNTHETIC_PASSWORD,
                    "cloud_host": SYNTHETIC_CLOUD_HOST,
                },
            }
        )
        assert login_a["identity"]["mist_user_id"] == OPERATOR_A_USER  # Operator one verified inside its own process
        login_b = child_b.send(
            {
                "op": "login",
                "credentials": {
                    "email": "b@example.com",
                    "password": SYNTHETIC_PASSWORD,
                    "cloud_host": SYNTHETIC_CLOUD_HOST,
                },
            }
        )
        assert login_b["identity"]["mist_user_id"] == OPERATOR_B_USER  # Operator two verified inside its own process
        assert child_a.send({"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}})["data"] == [
            {"id": _sites(1)[0]["id"], "name": "n" * 8}
        ]  # Each process reads its own org
        assert child_a.send({"op": "read", "name": "org_sites", "args": {"org_id": ORG_B}}) == {
            "ok": False,
            "reason": "org_not_permitted",
        }  # Process A cannot reach B's org
        assert child_a.send({"op": "shutdown"}) == {"ok": True, "reason": "shutdown"}  # Stop process A
        assert child_a.process.wait(timeout=30) == 0  # Process A exits cleanly after shutdown
        assert child_b.process.poll() is None  # Process B is still running, so the two are independent
        assert child_b.send({"op": "shutdown"}) == {"ok": True, "reason": "shutdown"}  # Stop process B
        assert child_b.process.wait(timeout=30) == 0  # Process B exits cleanly too
    finally:
        child_a.stop()  # Never leave a worker process running after the test
        child_b.stop()  # Same cleanup for the second worker


def test_child_worker_refuses_missing_site_paging_headers(tmp_path: Path) -> None:
    """Keep the pagination refusal across the worker process boundary."""
    routes = _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1))
    routes[f"/api/v1/orgs/{ORG_A}/sites"].append({})
    child = ChildWorker(tmp_path, "missing-paging", routes)
    try:
        assert _login_with_secret(child)["ok"] is True
        assert child.send({"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}}) == {
            "ok": False,
            "reason": "pagination_incomplete",
        }
    finally:
        child.stop()


def test_child_worker_exits_when_its_input_ends(tmp_path: Path) -> None:
    """Closing the input without a shutdown still ends the worker process."""
    child = ChildWorker(tmp_path, "eof", _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1)))
    try:
        child.close_input()  # End of input with no shutdown command
        assert child.process.wait(timeout=30) == 0  # The loop ends and the process exits
    finally:
        child.stop()  # Never leave the process running after a failure


class SlowSession(FakeHttpSession):
    """Records how many requests are in flight at once, and holds each one briefly."""

    def __init__(self, routes: dict[str, FakeHttpResponse]) -> None:
        """Start with no request in flight."""
        super().__init__(routes)  # Canned replies and the call log
        self._count_lock = threading.Lock()  # Guards the in-flight counters
        self.in_flight = 0  # Requests running right now
        self.max_in_flight = 0  # Highest concurrency seen during the test

    def get(self, url: str) -> FakeHttpResponse:
        """Count the request as in flight while it runs."""
        with self._count_lock:  # Update the counters atomically
            self.in_flight += 1  # One more request is running
            self.max_in_flight = max(self.max_in_flight, self.in_flight)  # Keep the peak
        try:  # The counter must drop on every path
            time.sleep(0.2)  # Hold the request long enough for a second caller to overlap
            return super().get(url)  # The canned reply
        finally:  # Always leave the in-flight count
            with self._count_lock:  # Update the counter atomically
                self.in_flight -= 1  # The request is done


def test_concurrent_callers_are_serialized(monkeypatch: pytest.MonkeyPatch) -> None:
    """Three callers at once each get a reply, and only one request runs at a time."""
    worker, fake = _in_process_worker(monkeypatch, _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1)), SlowSession)
    _login(worker)  # Verified operator
    replies: list[dict[str, Any]] = []  # Every reply, collected from the threads
    reply_lock = threading.Lock()  # Guards the reply list

    def read_sites() -> None:
        """Run one org read and keep its reply."""
        reply = worker.handle({"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}})  # Concurrent read
        with reply_lock:  # Append safely from the thread
            replies.append(reply)  # Keep the reply

    threads = [threading.Thread(target=read_sites) for _ in range(3)]  # Three concurrent callers
    for thread in threads:  # Start them together
        thread.start()  # Begin the read
    for thread in threads:  # Wait for each caller
        thread.join(timeout=30)  # Bounded wait
    assert [reply["ok"] for reply in replies] == [True, True, True]  # Every caller got a reply
    assert fake.max_in_flight == 1  # The SDK never saw two requests at once


def test_stalled_call_times_out_closes_the_worker_and_refuses_later_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    """A Mist call that never answers returns a timeout, closes the worker, and sends nothing more."""
    routes = _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1))  # Login and self are valid
    routes[f"/api/v1/orgs/{ORG_A}/sites"] = [HANG_STATUS, None]  # The site read never answers
    worker, fake = _in_process_worker(monkeypatch, routes, request_timeout_seconds=2.0)
    _login(worker)  # Verified operator
    started = time.monotonic()  # Measure the wait before the deadline
    reply = worker.handle({"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}})  # Stalled read
    waited = time.monotonic() - started  # Seconds spent before the timeout reply
    fake.release.set()  # Let the stalled daemon thread finish
    assert reply == {"ok": False, "reason": "timeout"}  # Fixed reason, no request detail
    assert waited < 10  # The deadline held, so the caller was not blocked
    assert worker.is_closed is True  # The worker stopped after the timeout
    assert worker.handle({"op": "read", "name": "self"}) == {"ok": False, "reason": "worker_closed"}  # Refused


def test_child_worker_times_out_and_exits(tmp_path: Path) -> None:
    """A stalled Mist call in a child process returns a timeout, and the child then exits."""
    routes = _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1))  # Login and self are valid
    routes[f"/api/v1/orgs/{ORG_A}/sites"] = [HANG_STATUS, None]  # The site read never answers
    child = ChildWorker(tmp_path, "hang", routes, timeout_seconds=2.0)  # A short deadline for the child
    try:  # Always clean up the child
        child.send(
            {
                "op": "login",
                "credentials": {
                    "email": "a@example.com",
                    "password": SYNTHETIC_PASSWORD,
                    "cloud_host": SYNTHETIC_CLOUD_HOST,
                },
            }
        )  # Verified
        assert child.send({"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}}) == {
            "ok": False,
            "reason": "timeout",
        }  # The deadline fired inside the child
        assert child.process.wait(timeout=30) == 0  # The closed worker ends the loop and the process exits
    finally:  # Never leave the child running
        child.stop()  # Kill and reap it if it is still alive


SECRET_MARKER = "SECRET-PASSWORD-MARKER-5e1d"  # Synthetic password text that must never reach any output


def _login_with_secret(child: ChildWorker) -> dict[str, Any]:
    """Send the synthetic secret to the child and let its configured route determine the login result."""
    return child.send(
        {
            "op": "login",
            "credentials": {
                "email": "a@example.com",
                "password": SECRET_MARKER,
                "cloud_host": SYNTHETIC_CLOUD_HOST,
            },
        }
    )


def _files_under(root: Path) -> list[Path]:
    """Return every file under a directory, excluding the test input file of each child."""
    return [path for path in root.rglob("*") if path.is_file() and not path.name.endswith("-routes.json")]


def test_silenced_child_leaks_no_secret_to_any_output(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """With the SDK silenced, the Mist detail and the password appear on no channel, file, or parent log."""
    caplog.set_level(logging.DEBUG)  # Capture every parent log level
    child = ChildWorker(tmp_path, "silent", {"/api/v1/login": [401, {"detail": RAW_MARKER}]})  # Password rejected
    try:  # Always clean up the child
        reply = _login_with_secret(child)  # Failing login with the synthetic secret
        assert reply == {"ok": False, "reason": "worker_unavailable"}  # The SDK discards the status
        child.process.wait(timeout=30)  # The closed worker ends the loop and the child exits
        remaining_stdout = child.process.stdout.read()  # Everything left on stdout after the reply
    finally:  # Stop the child before the checks
        child.stop()  # Kill and reap it if it is still alive
    markers = (RAW_MARKER, SECRET_MARKER)  # Every secret the test planted
    channels = {"reply": json.dumps(reply), "stdout": remaining_stdout, "stderr": child.stderr_text()}  # Child channels
    channels.update({str(path): path.read_text(encoding="utf-8") for path in _files_under(tmp_path)})  # Output files
    parent_logs = " ".join(record.getMessage() for record in caplog.records)  # Parent log text
    for name, text in channels.items():  # Check each channel in turn
        assert not any(marker in text for marker in markers), f"Secret reached {name}"  # No marker may appear
    assert not any(marker in parent_logs for marker in markers), "Secret reached parent logs"  # Parent logs stay clean


def test_negative_control_unsilenced_child_leaks_the_detail_to_stderr(tmp_path: Path) -> None:
    """Without silencing, the SDK prints the Mist detail to stderr. This proves the containment test can fail."""
    child = ChildWorker(tmp_path, "loud", {"/api/v1/login": [401, {"detail": RAW_MARKER}]}, silence=False)
    try:  # Always clean up the child
        _login_with_secret(child)  # Failing login with the SDK console on
        child.process.wait(timeout=30)  # The child exits after the closed worker
    finally:  # Stop the child before the check
        child.stop()  # Kill and reap it if it is still alive
    assert RAW_MARKER in child.stderr_text(), "The SDK console did not print the detail, so the control is invalid"


def test_forced_kill_during_a_hung_call_cleans_up(tmp_path: Path) -> None:
    """A parent that kills a child in a hung SDK call gets a dead process, and its readers stop."""
    routes = _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1))  # Login and self are valid
    routes[f"/api/v1/orgs/{ORG_A}/sites"] = [HANG_STATUS, None]  # The site read never answers
    child = ChildWorker(tmp_path, "forced", routes, timeout_seconds=60.0)  # A deadline longer than the test
    try:  # Always clean up the child
        assert _login_with_secret(child)["ok"] is True  # Only a verified worker can reach the stalled route.
        pipe = child.process.stdin  # The read must start without a synchronous wait for its reply.
        assert pipe is not None and pipe.writable()  # A closed pipe cannot deliver the request.
        request = {"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}}  # Select the stalled route.
        pipe.write(json.dumps(request) + "\n")  # The worker accepts one command per line.
        pipe.flush()  # Deliver it before the forced stop.
        time.sleep(1.0)  # Give the child time to enter the stalled SDK call
        assert child.process.poll() is None  # The child is still inside the hung call
        child.process.kill()  # Force termination while the call is stalled
        child.process.wait(timeout=30)  # Reap the killed process
        assert child.process.returncode != 0  # A killed process never reports success
    finally:  # Release the pipes and join the reader
        child.stop()  # Close every pipe and join the stderr reader
    assert not child._drain.is_alive()  # The stderr reader ended, so nothing is left running


def test_hung_sdk_call_thread_is_released_after_the_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    """A hung command leaves one daemon thread until its SDK call returns, then the thread ends."""
    routes = _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1))  # Login and self are valid
    routes[f"/api/v1/orgs/{ORG_A}/sites"] = [HANG_STATUS, None]  # The site read never answers
    worker, fake = _in_process_worker(monkeypatch, routes, request_timeout_seconds=1.0)
    _login(worker)  # Verified operator
    baseline = threading.active_count()  # Threads running before the hung command
    reply = worker.handle({"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}})  # Hangs, then times out
    assert reply == {"ok": False, "reason": "timeout"}  # The caller got a bounded answer
    assert threading.active_count() > baseline  # The stalled SDK call still holds its thread
    fake.release.set()  # The SDK call returns now
    deadline = time.monotonic() + 10  # Bounded wait for the thread to end
    while threading.active_count() > baseline and time.monotonic() < deadline:  # Poll until it ends
        time.sleep(0.05)  # Short pause between checks
    assert threading.active_count() <= baseline, "The stalled thread did not end after the SDK call returned"


def test_in_process_sdk_logger_records_the_detail_documented_limit(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Known limit: the SDK logger records the Mist detail in the same process. The portal must not forward SDK logs."""
    caplog.set_level(logging.DEBUG)  # Capture the SDK logger too
    worker, _ = _in_process_worker(monkeypatch, {"/api/v1/login": [401, {"detail": RAW_MARKER}]})
    _login(worker)  # Failed login in this process
    sdk_messages = [record.getMessage() for record in caplog.records if record.name.startswith("mistapi")]
    assert any(RAW_MARKER in message for message in sdk_messages)  # The limit is real, so it is recorded here


def test_every_supported_command_logs_no_response_data(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Login, both reads, and shutdown log no Mist response data, even when the replies carry planted text."""
    caplog.set_level(logging.DEBUG)  # Capture every level from every logger
    routes = _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1))  # Both responses contain the private marker.
    worker, _ = _in_process_worker(monkeypatch, routes)  # Keep the SDK on synthetic HTTP.
    assert _login(worker)["ok"] is True  # A refused login cannot exercise the read paths.
    assert worker.handle({"op": "read", "name": "self"})["ok"] is True  # Exercise the private identity field.
    request = {"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}}  # Select the nested site field.
    assert worker.handle(request)["ok"] is True  # A refusal would omit the planted field.
    assert worker.handle({"op": "shutdown"})["ok"] is True  # Include the final lifecycle event.
    messages = [record.getMessage() for record in caplog.records]  # Every log line from this test
    assert "Operator worker shut down" in messages  # SDK records alone cannot prove that worker logging was active.
    assert not any(RAW_MARKER in message for message in messages)  # Check the worker and SDK records for private data.


class RaisingSdkClient:
    """Stands in for an SDK client whose login raises an exception that carries planted text."""

    def login_with_return(self, **kwargs: Any) -> dict[str, Any]:
        """Raise a connection error that holds the planted text, as the SDK may do on a proxy failure."""
        raise ConnectionError(f"Connection error: {RAW_MARKER}")  # The SDK can put text like this into an error


def test_sdk_exception_text_stays_out_of_reply_and_logs(caplog: pytest.LogCaptureFixture) -> None:
    """An SDK exception on the login path gives a fixed reply, and its message reaches no log line."""
    caplog.set_level(logging.DEBUG)  # Capture every log line
    worker = OperatorWorker(RaisingSdkClient())  # The client raises on login
    reply = _login(worker)  # The failing login
    assert reply == {"ok": False, "reason": "internal_error"}  # Fixed reason only
    assert RAW_MARKER not in json.dumps(reply)  # The exception text never reaches the caller
    assert not any(RAW_MARKER in record.getMessage() for record in caplog.records)  # Nor any log line


CRASH_CHILD_SCRIPT = """
import json, sys
from mistapi import APISession
from src.mist.access.auth.operator.worker.worker import run_stdio_worker

def lines():  # One good request, then an input failure that carries planted text
    yield json.dumps({"op": "read", "name": "self"}) + chr(10)
    raise RuntimeError("CRASH-MARKER-" + "9d4e")

def write_reply(line):  # One reply per request, on the real stdout
    sys.stdout.write(line + chr(10))
    sys.stdout.flush()

api = APISession(host="api.mist.com", show_cli_notif=False, console_log_level=0)  # Silent until the entry point runs
sys.exit(run_stdio_worker(api, lines(), write_reply))
"""


def test_licensing_command_needs_a_verified_login_before_any_mist_call() -> None:
    """A licensing command before login is refused, so no organization or export request is made."""
    worker = OperatorWorker(RaisingSdkClient())  # The client raises if it is ever called
    reply = worker.handle({"op": "licensing", "command": "organizations", "payload": {}})
    assert reply == {"ok": False, "reason": "not_authenticated"}  # Refused before any Mist call


def test_crash_in_the_child_gives_one_fixed_reply_and_no_traceback() -> None:
    """An uncaught failure in the entry point leaves no traceback on stderr, and the exit code is non-zero."""
    environment = {key: value for key, value in os.environ.items() if not key.startswith("MIST_")}  # Drop shared tokens
    environment["PYTHONPATH"] = str(REPO_ROOT)  # Let the child import src
    completed = subprocess.run(  # Fixed argument list, no request data on the command line
        [sys.executable, "-c", CRASH_CHILD_SCRIPT],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
        env=environment,
        timeout=60,
        check=False,
    )
    replies = [json.loads(line) for line in completed.stdout.splitlines() if line.strip()]  # Every reply line
    assert replies == [
        {"ok": False, "reason": "not_authenticated"},  # The good request still got its reply
        {"ok": False, "reason": "internal_error"},  # The crash got one fixed reply
    ]
    assert completed.returncode == 1  # The parent sees a non-zero exit
    assert "CRASH-MARKER" not in completed.stdout + completed.stderr  # No traceback text reached either stream
    assert "Traceback" not in completed.stderr  # No traceback was printed


@pytest.mark.parametrize("cloud_host", ["evil.example.com", "api.mist.com.evil.example", "API.MIST.COM", "", None, 7])
def test_login_refuses_a_host_outside_the_sdk_catalog_before_any_request(
    monkeypatch: pytest.MonkeyPatch, cloud_host: Any
) -> None:
    """A host that the SDK catalog does not list closes the worker, and no Mist request is sent."""
    worker, fake = _in_process_worker(monkeypatch, _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1)))
    reply = worker.handle(
        {
            "op": "login",
            "credentials": {"email": "synthetic@example.com", "password": SYNTHETIC_PASSWORD, "cloud_host": cloud_host},
        }
    )
    assert reply == {"ok": False, "reason": "cloud_rejected"}  # Fixed refusal
    assert fake.calls == []  # The password never left the process
    assert worker.is_closed is True  # The failed login closes the worker


def test_login_uses_the_validated_regional_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """A catalog host is applied to the SDK before the login, and the SDK keeps that host."""
    worker, fake = _in_process_worker(monkeypatch, _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1)))
    reply = worker.handle(
        {
            "op": "login",
            "credentials": {
                "email": "synthetic@example.com",
                "password": SYNTHETIC_PASSWORD,
                "cloud_host": "api.eu.mist.com",
            },
        }
    )
    assert reply["ok"] is True  # The regional login and identity check pass
    assert worker._api.get_cloud() == "api.eu.mist.com"  # The SDK uses the validated host
    assert fake.calls[0] == ("POST", "/api/v1/login")  # The first request is the password login


def test_session_lifetime_is_kept_only_when_it_is_a_safe_integer() -> None:
    """A verified lifetime in seconds is kept inside the SDK bounds, and every other value is dropped."""
    assert session_lifetime_seconds({"session_lifetime_seconds": 3600}) == 3600  # A valid dictionary value
    assert session_lifetime_seconds({}) is None  # Absent field, nothing is guessed
    assert session_lifetime_seconds({"session_lifetime_seconds": 599}) is None  # Below 10 minutes
    assert session_lifetime_seconds({"session_lifetime_seconds": 1209601}) is None  # Above 20160 minutes
    assert session_lifetime_seconds({"session_lifetime_seconds": True}) is None  # A bool is not a number here
    assert session_lifetime_seconds({"session_lifetime_seconds": "3600"}) is None  # A string is refused


def test_validated_cloud_host_is_none_for_a_non_catalog_value() -> None:
    """The validator returns None for every value that is not an exact catalog host."""
    assert validated_cloud_host("api.eu.mist.com") == "api.eu.mist.com"  # Exact catalog host
    assert validated_cloud_host("api.eu.mist.com ") is None  # Trailing space is not normalized
    """The literal hosts and the SDK catalog hosts are the same set that the SDK itself accepts."""
    hosts = allowed_cloud_hosts()
    assert len(hosts) == 16  # The four set_cloud literals plus the twelve catalog hosts
    for host in sorted(hosts):  # Each host goes through the real SDK setter
        assert validated_cloud_host(host) == host  # The validator accepts the host
        assert APISession(host=host, show_cli_notif=False).get_cloud() == host  # The SDK keeps it


def test_clear_shared_environment_removes_only_mist_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every MIST_* variable is removed from the worker process, and an unrelated variable stays."""
    monkeypatch.setenv("MIST_APITOKEN", "synthetic-token-not-real")  # A shared token that must not load
    monkeypatch.setenv("MIST_HOST", "api.mist.com")  # A shared host that must not load
    monkeypatch.setenv("SYNTHETIC_UNRELATED_SETTING", "keep")  # A variable that is not shared
    assert clear_shared_environment() >= 2  # The two shared variables were counted, not their values
    assert not any(name.startswith("MIST_") for name in os.environ)  # No shared variable remains
    assert os.environ["SYNTHETIC_UNRELATED_SETTING"] == "keep"  # Unrelated variables are untouched


def _read_org_sites(monkeypatch: pytest.MonkeyPatch, body: Any) -> dict[str, Any]:
    """Log in one synthetic operator, serve the given site body, and return the org_sites reply."""
    worker, _ = _in_process_worker(monkeypatch, _operator_routes(OPERATOR_A_USER, ORG_A, body))  # Canned body
    assert _login(worker)["ok"] is True  # The read needs a verified login
    return worker.handle({"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}})  # The read under test


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-Page-Total": "1", "X-Page-Limit": "1"},
        {"X-Page-Total": "bad", "X-Page-Limit": "1", "X-Page-Page": "1"},
        {"X-Page-Total": "2", "X-Page-Limit": "100", "X-Page-Page": "1"},
        {"X-Page-Total": "1", "X-Page-Limit": "1", "X-Page-Page": "2"},
        {"X-Page-Total": "1", "X-Page-Limit": "0", "X-Page-Page": "1"},
        {"X-Page-Total": " 1", "X-Page-Limit": "1", "X-Page-Page": "1"},
        {"X-Page-Total": "1", "X-Page-Limit": "1", "X-Page-Page": "0"},
        {"X-Page-Total": "0", "X-Page-Limit": "1", "X-Page-Page": "1"},
        {"X-Page-Total": "١", "X-Page-Limit": "1", "X-Page-Page": "1"},
        {"X-Page-Total": "0000000001", "X-Page-Limit": "1", "X-Page-Page": "1"},
        {"X-Page-Total": "2", "X-Page-Limit": "1", "X-Page-Page": "1"},
    ],
)
def test_sites_refuse_unproven_pagination(monkeypatch: pytest.MonkeyPatch, headers: dict[str, str]) -> None:
    """Refuse a site list when its paging evidence is absent or inconsistent."""
    worker, fake = _in_process_worker(monkeypatch, _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1)))
    fake.routes[f"/api/v1/orgs/{ORG_A}/sites"].headers = headers
    assert _login(worker)["ok"] is True
    assert worker.handle({"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}}) == {
        "ok": False,
        "reason": "pagination_incomplete",
    }


@pytest.mark.parametrize("body", [b"", b"bad json", b"null"])
def test_sites_refuse_invalid_http_body(monkeypatch: pytest.MonkeyPatch, body: bytes) -> None:
    """An empty body, malformed JSON, or a null value must not look like a verified empty inventory."""
    routes = _operator_routes(OPERATOR_A_USER, ORG_A, [])  # Even valid zero-count headers cannot prove a body.
    worker, fake = _in_process_worker(monkeypatch, routes)  # Keep the real SDK response parser.
    assert _login(worker)["ok"] is True  # Only the site read should fail.
    path = f"/api/v1/orgs/{ORG_A}/sites"  # Change only the selected organization response.
    response = fake.routes[path]  # Preserve the successful status and paging headers.
    response._content = body  # Send raw bytes instead of a parsed Python list.
    monkeypatch.setattr(response, "json", lambda: requests.Response.json(response))  # Decode the actual bytes.
    reply = worker.handle({"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}})  # Read through the SDK.
    assert fake.calls.count(("GET", path)) == 1  # Prove that the worker reached the invalid body.
    assert reply == {"ok": False, "reason": "unexpected_shape"}  # Do not return a partial or empty success.


def test_site_connection_timeout_returns_no_inventory(monkeypatch: pytest.MonkeyPatch) -> None:
    """Distinguish a connection timeout from a valid list and from the worker deadline."""
    routes = _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1))  # Login and grant verification must succeed.
    worker, fake = _in_process_worker(monkeypatch, routes)  # Replace only the site transport after login.
    assert _login(worker)["ok"] is True  # Reach the authorized site request.
    attempts: list[str] = []  # Distinguish transport failure from an early refusal.

    def timeout(url: str) -> FakeHttpResponse:
        """Simulate a connection failure before any HTTP status arrives."""
        attempts.append(url)  # Record each attempt to detect an unintended retry.
        raise requests.exceptions.ConnectTimeout(RAW_MARKER)  # The worker must not return transport details.

    monkeypatch.setattr(fake, "get", timeout)  # Keep the SDK error handling in the test.
    reply = worker.handle({"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}})  # Exercise the read.
    assert attempts == [f"https://{SYNTHETIC_CLOUD_HOST}/api/v1/orgs/{ORG_A}/sites"]  # No retry or unrelated GET.
    assert reply == {"ok": False, "reason": "upstream_error", "status": None}  # No status or site data exists.


def test_empty_site_page_with_valid_headers_is_complete(monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty first page with a zero total is a complete site list."""
    assert _read_org_sites(monkeypatch, []) == {"ok": True, "reason": "read", "data": [], "truncated": False}


@pytest.mark.parametrize(
    "row",
    [
        {"name": "site", "org_id": ORG_A},  # Missing identifiers cannot identify a site
        {"id": _sites(1)[0]["id"], "org_id": ORG_A},  # Missing names cannot identify a site to the operator
        {"id": "", "name": "site", "org_id": ORG_A},  # Empty identifiers cannot identify a site
        {"id": _sites(1)[0]["id"], "name": "  ", "org_id": ORG_A},  # Blank names cannot identify a site
        {"id": 123, "name": "site", "org_id": ORG_A},  # Identifiers must be text
        {"id": _sites(1)[0]["id"], "name": [], "org_id": ORG_A},  # Nested names cannot identify a site
    ],
)
@pytest.mark.parametrize("prefix_count", [0, MAX_RESULT_ITEMS])
def test_sites_refuse_invalid_fields(monkeypatch: pytest.MonkeyPatch, row: dict[str, Any], prefix_count: int) -> None:
    """Reject invalid site fields before and beyond the output limit."""
    rows = _sites(prefix_count) + [row]  # The final row can be beyond the output limit
    assert _read_org_sites(monkeypatch, rows) == {"ok": False, "reason": "unexpected_shape"}  # No partial list


@pytest.mark.parametrize(
    "change",
    [
        {"id": "site-0"},
        {"id": "00000000000040008000000000000001"},
        {"org_id": None},
        {"org_id": ORG_B},
        {"org_id": "not-a-uuid"},
    ],
)
@pytest.mark.parametrize("prefix_count", [0, MAX_RESULT_ITEMS])
def test_sites_refuse_invalid_identity_or_ownership(
    monkeypatch: pytest.MonkeyPatch, change: dict[str, Any], prefix_count: int
) -> None:
    """Reject invalid identifiers and foreign organizations across the whole list."""
    row = _sites(MAX_RESULT_ITEMS + 1)[-1]
    row.update(change)
    assert _read_org_sites(monkeypatch, _sites(prefix_count) + [row]) == {
        "ok": False,
        "reason": "unexpected_shape",
    }


@pytest.mark.parametrize("prefix_count", [1, MAX_RESULT_ITEMS])
def test_sites_refuse_duplicate_identifiers(monkeypatch: pytest.MonkeyPatch, prefix_count: int) -> None:
    """Reject duplicate identifiers even when the duplicate exceeds the output bound."""
    rows = _sites(prefix_count)
    rows.append(dict(rows[0]))
    assert _read_org_sites(monkeypatch, rows) == {"ok": False, "reason": "unexpected_shape"}


def test_sites_refuse_missing_organization(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject a site when the response omits its organization."""
    row = _sites(1)[0]
    del row["org_id"]
    assert _read_org_sites(monkeypatch, [row]) == {"ok": False, "reason": "unexpected_shape"}


def test_sites_refuse_duplicate_uuid_with_different_case(monkeypatch: pytest.MonkeyPatch) -> None:
    """Treat uppercase and lowercase UUID text as the same site."""
    row = _sites(11)[-1]
    duplicate = dict(row)
    duplicate["id"] = row["id"].upper()
    assert _read_org_sites(monkeypatch, [row, duplicate]) == {"ok": False, "reason": "unexpected_shape"}


def test_malformed_row_beyond_the_row_bound_refuses_the_whole_list(monkeypatch: pytest.MonkeyPatch) -> None:
    """A non-object row after the first page refuses the whole list, so no row is silently dropped."""
    rows = _sites(MAX_RESULT_ITEMS + 1) + ["not-an-object"]  # The bad row sits beyond the returned page
    assert _read_org_sites(monkeypatch, rows) == {"ok": False, "reason": "unexpected_shape"}  # Whole list refused


def test_exactly_the_row_bound_is_not_marked_truncated(monkeypatch: pytest.MonkeyPatch) -> None:
    """A list of exactly MAX_RESULT_ITEMS rows is complete, so truncated is False."""
    reply = _read_org_sites(monkeypatch, _sites(MAX_RESULT_ITEMS))  # The whole source list fits the bound
    assert reply["ok"] is True and len(reply["data"]) == MAX_RESULT_ITEMS  # Every row returned
    assert reply["truncated"] is False  # Nothing was left out


def test_truncated_describes_the_entire_source_list(monkeypatch: pytest.MonkeyPatch) -> None:
    """One row past the bound marks the reply truncated, and only the bound number of rows is returned."""
    reply = _read_org_sites(monkeypatch, _sites(MAX_RESULT_ITEMS + 1))  # One more than the bound
    assert reply["ok"] is True and reply["truncated"] is True  # The source list was longer
    assert len(reply["data"]) == MAX_RESULT_ITEMS  # The page is still bounded


def test_next_page_refuses_the_read_as_incomplete(monkeypatch: pytest.MonkeyPatch) -> None:
    """A response that names a next page is refused, so a partial read is never reported as complete."""
    body = {"results": _sites(2), "next": f"/api/v1/orgs/{ORG_A}/sites?page=2"}  # Mist has more pages
    assert _read_org_sites(monkeypatch, body) == {"ok": False, "reason": "pagination_incomplete"}
