"""Lifecycle tests for the parent-side operator worker client. Mocked HTTP and synthetic data only.

The client starts a worker process per operator session. These tests cover session binding,
the read-only allowlist, startup and request deadlines, serialized requests, failed-login
cleanup, shutdown, malformed replies, and secret-free output. No test sends a live Mist request.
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

from src.mist.access.auth.operator.worker.worker_client import REPO_ROOT, WorkerClient
from tests.unit.mist_access_auth_operator.worker.test_operator_worker import (
    CHILD_WORKER_SCRIPT,
    OPERATOR_A_USER,
    ORG_A,
    RAW_MARKER,
    SECRET_MARKER,
    SYNTHETIC_PASSWORD,
    _operator_routes,
    _sites,
)

SESSION_ONE = "session-one"  # Synthetic operator session bound to the first client
SESSION_TWO = "session-two"  # Synthetic operator session that must never reach the first client
SYNTHETIC_CREDENTIALS = {"email": "operator-one@example.com", "password": SYNTHETIC_PASSWORD}  # Fake login
HANG_STATUS = -1  # Route status that stalls the fake call, as in the mocked fake HTTP session


def _test_command(tmp_path: Path, name: str, routes: dict[str, list[Any]]) -> list[str]:
    """Return the command that runs the mocked worker for one operator, with its synthetic replies."""
    routes_file = tmp_path / f"{name}-client-routes.json"  # Synthetic Mist replies for this client
    routes_file.write_text(json.dumps(routes), encoding="utf-8")  # Written before the process starts
    return [sys.executable, "-c", CHILD_WORKER_SCRIPT, str(routes_file), "20"]  # Mocked worker command


def _login_routes(routes: dict[str, list[Any]] | None = None) -> dict[str, list[Any]]:
    """Return routes where login and self succeed for one operator, plus any extra routes."""
    merged = _operator_routes(OPERATOR_A_USER, ORG_A, _sites(2))  # Login, self, and sites for one operator
    merged.update(routes or {})  # Scenario-specific replies win
    return merged


def _client(tmp_path: Path, routes: dict[str, list[Any]], **options: Any) -> WorkerClient:
    """Build a client bound to one session and wired to the mocked worker."""
    command = _test_command(tmp_path, "client", routes)  # Mocked worker command
    return WorkerClient(SESSION_ONE, command=command, **options)  # Bound to SESSION_ONE


def test_login_then_reads_return_projected_data_for_the_bound_session(tmp_path: Path) -> None:
    """Login verifies the operator, and the allowlisted reads return only projected fields."""
    client = _client(tmp_path, _login_routes())
    try:  # Always end the worker
        login = client.request(SESSION_ONE, {"op": "login", "credentials": SYNTHETIC_CREDENTIALS})  # Password path
        assert login["ok"] is True and login["identity"]["mist_user_id"] == OPERATOR_A_USER  # Verified identity
        self_read = client.request(SESSION_ONE, {"op": "read", "name": "self"})  # Allowlisted self read
        assert self_read["data"]["id"] == OPERATOR_A_USER  # The bound operator's own identity
        sites = client.request(SESSION_ONE, {"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}})
        assert [row["id"] for row in sites["data"]] == ["site-0", "site-1"]  # Projected rows of the granted org
    finally:  # Never leave the worker running
        client.close()  # Graceful stop, then the process is ended


def test_request_for_another_session_is_refused_before_any_process_starts(tmp_path: Path) -> None:
    """A request naming a different session is refused, and no worker process is started."""
    client = _client(tmp_path, _login_routes())
    reply = client.request(SESSION_TWO, {"op": "login", "credentials": SYNTHETIC_CREDENTIALS})  # Wrong session
    assert reply == {"ok": False, "reason": "session_mismatch"}  # Refused
    assert client._process is None  # Nothing was started for the refused request


def test_writes_and_unlisted_reads_are_refused_without_starting_a_process(tmp_path: Path) -> None:
    """Only login, shutdown, and allowlisted reads pass the client. Writes never reach a process."""
    client = _client(tmp_path, _login_routes())
    refusals = [
        client.request(SESSION_ONE, {"op": "write", "name": "site_update"}),  # A write command
        client.request(SESSION_ONE, {"op": "read", "name": "org_delete"}),  # A read outside the allowlist
        client.request(SESSION_ONE, {"op": "read"}),  # A read with no name
    ]
    assert refusals == [{"ok": False, "reason": "operation_not_allowed"}] * 3  # Each refused by reason
    assert client._process is None  # No worker was started for any refused request


def test_request_deadline_ends_the_process_and_closes_the_client(tmp_path: Path) -> None:
    """A stalled SDK call returns a timeout, ends the process, and refuses every later request."""
    routes = _login_routes({f"/api/v1/orgs/{ORG_A}/sites": [HANG_STATUS, None]})  # The site read never answers
    client = _client(tmp_path, routes, request_timeout_seconds=2.0)
    assert client.request(SESSION_ONE, {"op": "login", "credentials": SYNTHETIC_CREDENTIALS})["ok"] is True  # Verified
    process = client._process  # Keep the handle to check that it is gone
    started = time.monotonic()  # Measure the wait before the deadline
    reply = client.request(SESSION_ONE, {"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}})  # Hangs
    assert reply == {"ok": False, "reason": "timeout"}  # Fixed reason
    assert time.monotonic() - started < 15  # The deadline held
    assert process is not None and process.poll() is not None  # The stalled process is ended
    assert client.request(SESSION_ONE, {"op": "read", "name": "self"}) == {"ok": False, "reason": "worker_closed"}


def test_startup_deadline_ends_a_process_that_never_answers(tmp_path: Path) -> None:
    """A worker that never writes a reply is ended at the startup deadline."""
    silent = [sys.executable, "-c", "import time; time.sleep(60)"]  # A process that stays silent
    client = WorkerClient(SESSION_ONE, command=silent, startup_timeout_seconds=1.0, request_timeout_seconds=1.0)
    started = time.monotonic()  # Measure the startup wait
    reply = client.request(SESSION_ONE, {"op": "login", "credentials": SYNTHETIC_CREDENTIALS})  # No reply comes
    assert reply == {"ok": False, "reason": "timeout"}  # Fixed reason
    assert time.monotonic() - started < 15  # The startup deadline held
    assert client._process is None  # The silent process was ended and forgotten


def test_failed_login_ends_the_process_and_refuses_later_requests(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A rejected password ends the process at once, and the reply and logs carry no secret."""
    caplog.set_level(logging.DEBUG)  # Capture every parent log line
    routes = {"/api/v1/login": [401, {"detail": RAW_MARKER}]}  # Mist rejects the password and echoes text
    client = _client(tmp_path, routes)
    bad = {"email": "operator-one@example.com", "password": SECRET_MARKER}  # Synthetic bad credential
    reply = client.request(SESSION_ONE, {"op": "login", "credentials": bad})  # The failing login
    assert reply == {"ok": False, "reason": "login_rejected"}  # Fixed reason only
    assert client._process is None  # The process was ended at once
    assert client.request(SESSION_ONE, {"op": "read", "name": "self"}) == {"ok": False, "reason": "worker_closed"}
    text = json.dumps(reply) + " ".join(record.getMessage() for record in caplog.records)  # Everything visible
    assert RAW_MARKER not in text and SECRET_MARKER not in text  # No secret in the reply or in any log line


def test_shutdown_ends_the_process_with_exit_code_zero(tmp_path: Path) -> None:
    """A graceful close lets the worker exit cleanly, and the client forgets the process."""
    client = _client(tmp_path, _login_routes())
    client.request(SESSION_ONE, {"op": "login", "credentials": SYNTHETIC_CREDENTIALS})  # Start the worker
    process = client._process  # Keep the handle for the exit code
    client.close()  # Graceful stop
    assert process is not None and process.returncode == 0  # The worker exited cleanly
    assert client.request(SESSION_ONE, {"op": "read", "name": "self"}) == {"ok": False, "reason": "worker_closed"}


def test_concurrent_requests_are_serialized_and_the_late_one_is_refused(tmp_path: Path) -> None:
    """A second caller never reaches the worker while a stalled request holds the lock."""
    routes = _login_routes({f"/api/v1/orgs/{ORG_A}/sites": [HANG_STATUS, None]})  # The first read stalls
    client = _client(tmp_path, routes, request_timeout_seconds=3.0)
    client.request(SESSION_ONE, {"op": "login", "credentials": SYNTHETIC_CREDENTIALS})  # Verified first
    replies: dict[str, dict[str, Any]] = {}  # Reply for each named caller

    def stalled_read() -> None:
        """Run the read that never answers."""
        replies["first"] = client.request(SESSION_ONE, {"op": "read", "name": "org_sites", "args": {"org_id": ORG_A}})

    def later_read() -> None:
        """Run a second read that starts while the first holds the lock."""
        time.sleep(0.3)  # Start while the first request is still in flight
        replies["second"] = client.request(SESSION_ONE, {"op": "read", "name": "self"})  # Must not reach the worker

    threads = [threading.Thread(target=stalled_read), threading.Thread(target=later_read)]  # Two callers
    for thread in threads:  # Start both callers
        thread.start()  # Begin the requests
    for thread in threads:  # Wait for both
        thread.join(timeout=30)  # Bounded wait
    assert replies["first"] == {"ok": False, "reason": "timeout"}  # The stalled request ended at its deadline
    assert replies["second"] == {"ok": False, "reason": "worker_closed"}  # The late request never reached the worker


def test_malformed_reply_ends_the_process(tmp_path: Path) -> None:
    """A worker that writes a line that is not a reply object is ended, and the caller gets a fixed reason."""
    garbage = [
        sys.executable,
        "-c",
        "import sys; sys.stdin.readline(); sys.stdout.write('not a reply' + chr(10)); sys.stdout.flush()",
    ]
    client = WorkerClient(SESSION_ONE, command=garbage)
    reply = client.request(SESSION_ONE, {"op": "login", "credentials": SYNTHETIC_CREDENTIALS})  # Bad reply line
    assert reply == {"ok": False, "reason": "malformed_reply"}  # Fixed reason
    assert client._process is None  # The process was ended


def test_worker_stderr_is_never_kept_by_the_client(tmp_path: Path) -> None:
    """Text the worker writes to stderr reaches no client attribute and no reply."""
    chatty = [
        sys.executable,
        "-c",
        "import sys; sys.stdin.readline(); sys.stderr.write('STDERR-' + 'MARKER-41aa' + chr(10)); sys.stderr.flush();"
        "sys.stdout.write(chr(123) + chr(34) + 'ok' + chr(34) + ': true, ' + chr(34) + 'reason' + chr(34) + ': '"
        " + chr(34) + 'shutdown' + chr(34) + chr(125) + chr(10)); sys.stdout.flush()",
    ]
    client = WorkerClient(SESSION_ONE, command=chatty)
    reply = client.request(SESSION_ONE, {"op": "shutdown"})  # The worker writes stderr, then one reply
    assert reply == {"ok": True, "reason": "shutdown"}  # The reply is the only output the client returns
    assert "STDERR-MARKER-41aa" not in repr(reply)  # Stderr never reaches a reply
    assert "STDERR-MARKER-41aa" not in repr(vars(client))  # Nor any client attribute


def test_unlisted_licensing_command_is_refused_before_any_process_starts() -> None:
    """A licensing command outside the fixed table is refused, and no worker process is started."""
    client = WorkerClient(SESSION_ONE)  # Default command, never started by a refused request
    reply = client.request(SESSION_ONE, {"op": "licensing", "command": "write_everything", "payload": {}})
    assert reply == {"ok": False, "reason": "operation_not_allowed"}  # Refused by the client allowlist
    assert client._process is None  # No process was started


def test_production_command_shuts_down_without_any_mist_call() -> None:
    """The production worker starts, answers shutdown, and exits, with no network use."""
    client = WorkerClient(SESSION_ONE)  # Default command: the production worker module
    reply = client.request(SESSION_ONE, {"op": "shutdown"})  # Shutdown needs no Mist call
    assert reply == {"ok": True, "reason": "shutdown"}  # The production entry point answered
    assert client._process is None  # The process was ended


def test_production_entry_exits_when_its_input_ends() -> None:
    """The production entry point exits with code 0 at end of input, with no output and no network."""
    completed = subprocess.run(  # Fixed argument list, empty input, no shared token
        [sys.executable, "-m", "src.mist.access.auth.operator.worker.worker_process"],
        input="",
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
        env={key: value for key, value in os.environ.items() if not key.startswith("MIST_")},
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0  # Clean exit at end of input
    assert completed.stdout == ""  # No reply was written without a request
