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
from mistapi import APISession

from src.mist.access.auth.operator.worker import (
    MAX_REQUEST_BYTES,
    MAX_RESULT_ITEMS,
    OperatorWorker,
    serve_lines,
)
from tests.unit.mist_access_auth_operator.fake_mist_http import HANG_STATUS, FakeHttpResponse, FakeHttpSession

REPO_ROOT = Path(__file__).resolve().parents[3]  # Repository root, so child processes can import src and tests
RAW_MARKER = "RAW-MIST-WORKER-MARKER-91c2"  # Synthetic error text that must never appear in a reply
OPERATOR_A_USER = "aaaaaaaa-0000-0000-0000-00000000000a"  # Synthetic operator one
OPERATOR_B_USER = "bbbbbbbb-0000-0000-0000-00000000000b"  # Synthetic operator two
ORG_A = "11111111-1111-1111-1111-111111111111"  # Organization granted to operator one only
ORG_B = "22222222-2222-2222-2222-222222222222"  # Organization granted to operator two only
SYNTHETIC_PASSWORD = "synthetic-password-not-real"  # Synthetic secret, not a real credential


def _operator_routes(user_id: str, org_id: str, sites: Any) -> dict[str, list[Any]]:
    """Return canned Mist replies for one synthetic operator, as status and body pairs."""
    self_body = {  # The self body carries a field the worker must not return
        "id": user_id,
        "email": f"{user_id[:8]}@example.com",
        "two_factor_required": False,
        "privileges": [{"org_id": org_id, "role": "admin"}],
        "private_note": RAW_MARKER,
    }
    return {
        "/api/v1/login": [200, {}],  # Password accepted
        "/api/v1/self": [200, self_body],  # Identity and grants
        f"/api/v1/orgs/{org_id}/sites": [200, sites],  # Sites for the granted org
    }


def _sites(count: int, name_length: int = 8) -> list[dict[str, Any]]:
    """Build synthetic site rows with a nested field the worker must not return."""
    return [
        {"id": f"site-{index}", "name": "n" * name_length, "secret_setting": {"nested": RAW_MARKER}}
        for index in range(count)
    ]


def _in_process_worker(
    monkeypatch: pytest.MonkeyPatch,
    routes: dict[str, list[Any]],
    session_class: type[FakeHttpSession] = FakeHttpSession,
    request_timeout_seconds: float = 20.0,
) -> tuple[OperatorWorker, FakeHttpSession]:
    """Build a worker with a real SDK client whose HTTP goes to the fake."""
    monkeypatch.delenv("MIST_APITOKEN", raising=False)  # No shared token in the environment
    monkeypatch.delenv("MIST_API_TOKEN", raising=False)  # Same for the alternate name
    fake = session_class(
        {path: FakeHttpResponse(status, body) for path, (status, body) in routes.items()}
    )  # Canned HTTP
    api = APISession(host="api.mist.com", show_cli_notif=False)  # No request is sent at construction
    monkeypatch.setattr(api, "_new_session", lambda: fake)  # Login builds its client through this hook
    return (
        OperatorWorker(api, request_timeout_seconds=request_timeout_seconds),
        fake,
    )  # The worker owns this client alone


def _login(worker: OperatorWorker) -> dict[str, Any]:
    """Send the synthetic login request and return the reply."""
    return worker.handle(
        {"op": "login", "credentials": {"email": "synthetic@example.com", "password": SYNTHETIC_PASSWORD}}
    )


def test_read_before_login_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """A read before a verified login is refused and sends no request."""
    worker, fake = _in_process_worker(monkeypatch, _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1)))  # Routes unused
    reply = worker.handle({"op": "read", "name": "self"})  # No login yet
    assert reply == {"ok": False, "reason": "not_authenticated"}  # Refused
    assert fake.calls == []  # No Mist request was sent


def test_self_read_returns_only_allowed_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    """After login, the self read returns only the allowlisted fields."""
    worker, _ = _in_process_worker(monkeypatch, _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1)))
    assert _login(worker)["identity"] == {"mist_user_id": OPERATOR_A_USER}  # Verified identity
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
    assert reply["data"] == [{"id": "site-0", "name": "n" * 8}, {"id": "site-1", "name": "n" * 8}]  # Projected rows
    assert RAW_MARKER not in json.dumps(reply)  # The nested value never leaves the worker


def test_org_outside_the_grant_is_refused_without_a_request(monkeypatch: pytest.MonkeyPatch) -> None:
    """An organization the operator was not granted is refused before any request."""
    worker, fake = _in_process_worker(monkeypatch, _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1)))
    _login(worker)  # Verified operator with a grant for ORG_A only
    calls_before = len(fake.calls)  # Count the requests made so far
    reply = worker.handle({"op": "read", "name": "org_sites", "args": {"org_id": ORG_B}})  # Not granted
    assert reply == {"ok": False, "reason": "org_not_permitted"}  # Refused
    assert len(fake.calls) == calls_before  # No request for the foreign org


@pytest.mark.parametrize("org_id", ["../other", "not-a-uuid", ""])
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
    assert reply == {"ok": False, "reason": "login_rejected"}  # Fixed reason only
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
    worker_b, fake_b = _in_process_worker(monkeypatch, _operator_routes(OPERATOR_B_USER, ORG_B, _sites(1)))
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
sys.stdout = sys.stderr  # SDK console output lands on stderr, so it cannot corrupt the reply stream
from tests.unit.mist_access_auth_operator.fake_mist_http import (
    FakeHttpResponse, FakeHttpSession, install_network_block,
)
install_network_block()  # Any socket use in the worker fails at once
from mistapi import APISession
from src.mist.access.auth.operator.worker import OperatorWorker, serve_lines

def write_reply(line):  # One reply per request, flushed at once
    protocol_out.write(line + chr(10))  # Newline terminates one reply line
    protocol_out.flush()

with open(sys.argv[1], encoding="utf-8") as handle:  # Synthetic Mist replies for this one operator
    canned = json.load(handle)
fake = FakeHttpSession({path: FakeHttpResponse(status, body) for path, (status, body) in canned.items()})
api = APISession(host="api.mist.com", show_cli_notif=False)
api._new_session = lambda: fake
worker = OperatorWorker(api, request_timeout_seconds=float(sys.argv[2]))  # Deadline for each command, set by the parent
serve_lines(worker, sys.stdin, write_reply)  # Answer until shutdown or end of input
"""


class ChildWorker:
    """Parent-side handle for one worker process, talking JSON lines over its pipes."""

    def __init__(self, tmp_path: Path, name: str, routes: dict[str, list[Any]], timeout_seconds: float = 20.0) -> None:
        """Start a worker process whose only canned data is the synthetic routes file."""
        routes_file = tmp_path / f"{name}-routes.json"  # Synthetic replies for this operator
        routes_file.write_text(json.dumps(routes), encoding="utf-8")  # Written before the child starts
        self.stderr_path = tmp_path / f"{name}-stderr.log"  # Where the SDK console output lands
        self._stderr = self.stderr_path.open("w", encoding="utf-8")  # A file cannot block the child
        environment = {
            key: value for key, value in os.environ.items() if not key.startswith("MIST_")
        }  # Drop shared tokens
        environment["PYTHONPATH"] = str(REPO_ROOT)  # Let the child import src and tests
        self.process = subprocess.Popen(  # Fixed argument list, requests arrive only on stdin
            [sys.executable, "-c", CHILD_WORKER_SCRIPT, str(routes_file), str(timeout_seconds)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self._stderr,
            text=True,
            cwd=str(REPO_ROOT),
            env=environment,
        )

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
        """Kill the process if it is still running, then release its log file."""
        if self.process.poll() is None:  # A worker still alive after a failure
            self.process.kill()  # Terminate it
            self.process.wait(timeout=30)  # Reap the process
        self._stderr.close()  # Release the log file


def test_child_workers_hold_separate_sessions_and_terminate(tmp_path: Path) -> None:
    """Two worker processes answer only for their own operator, and each exits on shutdown."""
    child_a = ChildWorker(tmp_path, "a", _operator_routes(OPERATOR_A_USER, ORG_A, _sites(1)))  # Operator one
    child_b = ChildWorker(tmp_path, "b", _operator_routes(OPERATOR_B_USER, ORG_B, _sites(1)))  # Operator two
    try:
        assert child_a.send({"op": "login", "credentials": {"email": "a@example.com", "password": SYNTHETIC_PASSWORD}})[
            "identity"
        ] == {
            "mist_user_id": OPERATOR_A_USER
        }  # Operator one verified inside its own process
        assert child_b.send({"op": "login", "credentials": {"email": "b@example.com", "password": SYNTHETIC_PASSWORD}})[
            "identity"
        ] == {
            "mist_user_id": OPERATOR_B_USER
        }  # Operator two verified inside its own process
        assert child_a.send({"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}})["data"] == [
            {"id": "site-0", "name": "n" * 8}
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
            {"op": "login", "credentials": {"email": "a@example.com", "password": SYNTHETIC_PASSWORD}}
        )  # Verified
        assert child.send({"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}}) == {
            "ok": False,
            "reason": "timeout",
        }  # The deadline fired inside the child
        assert child.process.wait(timeout=30) == 0  # The closed worker ends the loop and the process exits
    finally:  # Never leave the child running
        child.stop()  # Kill and reap it if it is still alive


def test_sdk_console_output_stays_out_of_replies_and_worker_logs(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The SDK writes the Mist detail to its console file only, never to a reply or to worker logs."""
    caplog.set_level(logging.DEBUG)  # Capture every level the worker and the SDK emit
    child = ChildWorker(tmp_path, "console", {"/api/v1/login": [401, {"detail": RAW_MARKER}]})  # Password rejected
    try:  # Always clean up the child
        reply = child.send({"op": "login", "credentials": {"email": "a@example.com", "password": "wrong-synthetic"}})
        assert reply == {"ok": False, "reason": "login_rejected"}  # Fixed reason only
        assert RAW_MARKER not in json.dumps(reply)  # The parent never sees the detail in a reply
    finally:  # Stop the child before reading its console file
        child.stop()  # Kill and reap it if it is still alive
    assert RAW_MARKER in child.stderr_path.read_text(
        encoding="utf-8"
    )  # Evidence: the SDK console kept the detail in its file
    worker_records = [record.getMessage() for record in caplog.records if record.name.startswith("src.mist.access")]
    assert all(RAW_MARKER not in message for message in worker_records)  # Worker logs stay clean


def test_in_process_sdk_logger_records_the_detail_documented_limit(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Known limit: the SDK logger records the Mist detail in the same process. The portal must not forward SDK logs."""
    caplog.set_level(logging.DEBUG)  # Capture the SDK logger too
    worker, _ = _in_process_worker(monkeypatch, {"/api/v1/login": [401, {"detail": RAW_MARKER}]})
    _login(worker)  # Failed login in this process
    sdk_messages = [record.getMessage() for record in caplog.records if record.name.startswith("mistapi")]
    assert any(RAW_MARKER in message for message in sdk_messages)  # The limit is real, so it is recorded here
