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
from types import SimpleNamespace
from typing import Any

import pytest

import src.mist.access.auth.operator.worker.worker_client as worker_client_module
from src.mist.access.auth.operator.worker.licensing import HANDOFF_MAX_BYTES, HandoffWriter
from src.mist.access.auth.operator.worker.worker import MAX_REQUEST_BYTES, OperatorWorker, run_stdio_worker, serve_lines
from src.mist.access.auth.operator.worker.worker_client import REPO_ROOT, HandoffReader, WorkerClient
from tests.unit.mist_access_auth_operator.worker.test_operator_worker import (
    CHILD_WORKER_SCRIPT,
    OPERATOR_A_USER,
    ORG_A,
    RAW_MARKER,
    SECRET_MARKER,
    SYNTHETIC_CLOUD_HOST,
    SYNTHETIC_PASSWORD,
    _operator_routes,
    _sites,
)

SESSION_ONE = "session-one"  # Synthetic operator session bound to the first client
SESSION_TWO = "session-two"  # Synthetic operator session that must never reach the first client
SYNTHETIC_CREDENTIALS = {
    "email": "operator-one@example.com",
    "password": SYNTHETIC_PASSWORD,
    "cloud_host": SYNTHETIC_CLOUD_HOST,
}  # Fake login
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
        assert [row["id"] for row in sites["data"]] == [row["id"] for row in _sites(2)]  # Granted org rows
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
    """An unverified login ends the process, and the reply and logs carry no secret."""
    caplog.set_level(logging.DEBUG)  # Capture every parent log line
    routes = {"/api/v1/login": [401, {"detail": RAW_MARKER}]}  # Mist rejects the password and echoes text
    client = _client(tmp_path, routes)
    bad = {
        "email": "operator-one@example.com",
        "password": SECRET_MARKER,
        "cloud_host": SYNTHETIC_CLOUD_HOST,
    }  # Synthetic bad credential
    reply = client.request(SESSION_ONE, {"op": "login", "credentials": bad})  # The failing login
    assert reply == {"ok": False, "reason": "worker_unavailable"}  # The SDK does not preserve the status
    assert client._process is None  # The process was ended at once
    assert client.request(SESSION_ONE, {"op": "read", "name": "self"}) == {"ok": False, "reason": "worker_closed"}
    text = json.dumps(reply) + " ".join(record.getMessage() for record in caplog.records)  # Everything visible
    assert RAW_MARKER not in text and SECRET_MARKER not in text  # No secret in the reply or in any log line


SYNTHETIC_CODE = "482913"  # Synthetic second-factor code, valid in shape


def _challenge_client(tmp_path: Path, code_status: int) -> WorkerClient:
    """Open a challenge through the client, where Mist answers the code with the given status."""
    routes = {
        "/api/v1/login": [200, {}],  # Password accepted
        "/api/v1/self": [200, {"id": "u1", "two_factor_required": True, "two_factor_passed": False}],  # Challenge open
        "/api/v1/login/two_factor": [code_status, {"detail": RAW_MARKER}],  # Code answer under test
    }
    client = _client(tmp_path, routes)  # One bound client with the mocked worker
    opened = client.request(SESSION_ONE, {"op": "login", "credentials": SYNTHETIC_CREDENTIALS})  # Password step
    assert opened == {"ok": False, "reason": "mfa_required"}  # The challenge is open before any code
    return client


def _send_code(client: WorkerClient, code: str) -> dict[str, Any]:
    """Send one code step on the bound session, with the code only and no password."""
    return client.request(SESSION_ONE, {"op": "second_factor", "credentials": {"two_factor": code}})  # Code only


def test_an_unconfirmed_code_keeps_the_worker_and_challenge_open_for_another_code(tmp_path: Path) -> None:
    """HTTP 401 is code_not_confirmed, so the process stays alive and a later code still reaches the challenge."""
    client = _challenge_client(tmp_path, 401)  # Mist answers every code with 401
    try:  # Always stop the mocked worker
        assert _send_code(client, SYNTHETIC_CODE) == {"ok": False, "reason": "code_not_confirmed"}  # Not a wrong code
        assert _send_code(client, SYNTHETIC_CODE) == {"ok": False, "reason": "code_not_confirmed"}  # Same challenge
    finally:  # Stop the process even when an assertion fails
        client.close()  # Ends the mocked worker


def test_a_malformed_code_keeps_the_challenge_open_without_a_mist_call(tmp_path: Path) -> None:
    """A malformed code is refused before any Mist call, so the process stays alive for a valid code."""
    client = _challenge_client(tmp_path, 401)  # The valid code would be answered 401
    try:  # Always stop the mocked worker
        assert _send_code(client, "abc") == {"ok": False, "reason": "malformed_request"}  # Refused before Mist
        assert _send_code(client, SYNTHETIC_CODE) == {"ok": False, "reason": "code_not_confirmed"}  # Still open
    finally:  # Stop the process even when an assertion fails
        client.close()  # Ends the mocked worker


def test_a_server_fault_on_the_code_ends_the_worker(tmp_path: Path) -> None:
    """worker_unavailable is an unconfirmed outcome, so the client ends the worker and refuses later requests."""
    client = _challenge_client(tmp_path, 500)  # Mist fails the code step
    assert _send_code(client, SYNTHETIC_CODE) == {"ok": False, "reason": "worker_unavailable"}  # Fixed reason
    assert client._process is None  # The worker was ended at once
    assert _send_code(client, SYNTHETIC_CODE) == {"ok": False, "reason": "worker_closed"}  # Later requests refused


def test_a_throttled_code_ends_the_worker(tmp_path: Path) -> None:
    """A throttled code ends the worker. A deadline may report worker_unavailable after the SDK retries 429."""
    client = _challenge_client(tmp_path, 429)  # Mist throttles the code step
    reply = _send_code(client, SYNTHETIC_CODE)  # The child SDK retries, then the reply or the deadline decides
    assert reply in (
        {"ok": False, "reason": "rate_limited"},
        {"ok": False, "reason": "worker_unavailable"},
    )  # Unconfirmed
    assert client._process is None  # The worker was ended, so the challenge is not kept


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


BAD_JSON_BYTES = b"bad json\n"  # Raw bytes that a worker can write when its reply is not JSON


def test_bad_json_bytes_from_the_worker_end_the_process() -> None:
    """Raw bad-JSON bytes on the worker output are refused as malformed_reply, and the process is ended."""
    # The worker reads the login line, then writes the raw bytes
    write_bad_bytes = (
        "import sys; sys.stdin.readline(); " f"sys.stdout.buffer.write({BAD_JSON_BYTES!r}); sys.stdout.buffer.flush()"
    )  # The worker reads the login line, then writes the raw bytes
    client = WorkerClient(SESSION_ONE, command=[sys.executable, "-c", write_bad_bytes])  # Worker writes raw bytes
    reply = client.request(SESSION_ONE, {"op": "login", "credentials": SYNTHETIC_CREDENTIALS})  # Bad bytes reply
    assert reply == {"ok": False, "reason": "malformed_reply"}  # Fixed reason, no worker text
    assert client._process is None  # The process was ended and forgotten
    assert client.request(SESSION_ONE, {"op": "read", "name": "self"}) == {"ok": False, "reason": "worker_closed"}


def test_empty_reply_bytes_from_the_worker_report_the_worker_exited() -> None:
    """A worker that writes empty bytes and exits gives worker_exited, not a fabricated reply."""
    write_empty_bytes = "import sys; sys.stdin.readline(); sys.stdout.buffer.write(b''); sys.stdout.buffer.flush()"
    client = WorkerClient(SESSION_ONE, command=[sys.executable, "-c", write_empty_bytes])  # Worker writes nothing
    reply = client.request(SESSION_ONE, {"op": "login", "credentials": SYNTHETIC_CREDENTIALS})  # Empty output
    assert reply == {"ok": False, "reason": "worker_exited"}  # Output ended before any reply
    assert client._process is None  # The exited process was cleaned up


@pytest.mark.parametrize("session_id", [None, ""])
def test_missing_or_empty_session_id_is_refused_before_any_process_starts(session_id: Any) -> None:
    """A request with no session, or an empty one, never matches the bound operator, and no process starts."""
    client = WorkerClient(SESSION_ONE)  # Never started by a refused request
    reply = client.request(session_id, {"op": "login", "credentials": SYNTHETIC_CREDENTIALS})  # No bound session
    assert reply == {"ok": False, "reason": "session_mismatch"}  # Refused by the session check
    assert client._process is None  # Nothing was started for the refused request


def test_empty_or_null_operation_is_refused_before_any_process_starts() -> None:
    """An operation with no op field or with null command fields is refused, and no process starts."""
    client = WorkerClient(SESSION_ONE)  # Never started by a refused request
    empty = client.request(SESSION_ONE, {})  # No op field at all
    null_fields = client.request(SESSION_ONE, {"op": None, "name": None})  # Null command fields
    assert empty == null_fields == {"ok": False, "reason": "operation_not_allowed"}  # Refused by the allowlist
    assert client._process is None  # No process was started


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


HANDOFF_SCRIPT = """
import json, sys
from pathlib import Path
sys.stdin.readline()  # The one request line, whose content the stub does not use
if sys.argv[3] == "write":  # Real writer: a 600-row snapshot above the inline bound, written by the worker code
    from src.mist.access.auth.operator.worker.licensing import HandoffWriter
    rows = [{"org_id": f"{i:08x}-0000-0000-0000-000000000000", "name": "n" * 150, "source": "msp"} for i in range(600)]
    snapshot = {"ok": True, "reason": "organizations", "organizations": rows, "discovery_errors": []}
    reply = HandoffWriter(Path(sys.argv[4])).write("discovery", snapshot)
else:  # Crafted metadata: the kind and the name come from the test
    reply = {"ok": True, "reason": "handoff", "kind": sys.argv[1], "handoff": sys.argv[2]}
sys.stdout.write(json.dumps(reply) + chr(10))
sys.stdout.flush()
"""  # The stub answers one request with handoff metadata only


def _handoff_client(tmp_path: Path, *arguments: str) -> WorkerClient:
    """Build a client whose worker stub answers one request with the given handoff metadata."""
    command = [sys.executable, "-c", HANDOFF_SCRIPT, *arguments]  # Fixed argument list, no shell
    return WorkerClient(SESSION_ONE, command=command, export_directory=tmp_path)  # Bound to the test directory


def test_real_worker_handoff_is_read_back_whole_and_removed(tmp_path: Path) -> None:
    """A real worker writes a 600-row snapshot, the client reads it in full, and the file is then removed."""
    client = _handoff_client(tmp_path, "discovery", "", "write", str(tmp_path))  # The stub uses the real writer
    reply = client.request(SESSION_ONE, {"op": "licensing", "command": "organizations", "payload": {}})
    assert reply["ok"] is True and reply["reason"] == "organizations"  # The full reply, not the metadata
    assert len(reply["organizations"]) == 600  # Every row survived the round trip
    assert reply["organizations"][0]["name"] == "n" * 150  # Row content is intact
    assert list(tmp_path.iterdir()) == []  # The handoff was removed after use


@pytest.mark.parametrize(
    ("kind", "file_name"),
    [
        ("discovery", "../handoff_discovery_12345678.json"),  # Path traversal
        ("discovery", "handoff_compare_12345678.json"),  # Kind in the name does not match the command kind
        ("compare", "handoff_compare_12345678.json"),  # The organizations command must not hand off a compare
        ("discovery", "handoff_discovery_1234567.json"),  # Too few hex digits
        ("discovery", "handoff_discovery_12345678.json.exe"),  # Extra suffix
        ("discovery", "C:\\outside\\handoff_discovery_12345678.json"),  # Absolute Windows path
        ("discovery", "handoff_discovery_1234567G.json"),  # Non-hex character
    ],
)
def test_malicious_or_mismatched_handoff_names_end_the_worker(tmp_path: Path, kind: str, file_name: str) -> None:
    """A handoff name outside the exact pattern, or of the wrong kind, is refused and the worker is ended."""
    client = _handoff_client(tmp_path, kind, file_name, "metadata")  # Crafted metadata only
    reply = client.request(SESSION_ONE, {"op": "licensing", "command": "organizations", "payload": {}})
    assert reply == {"ok": False, "reason": "malformed_reply"}  # Fixed refusal, no file read
    assert client._closed is True  # A malformed reply ends the worker, as for any other malformed reply
    assert list(tmp_path.iterdir()) == []  # Nothing was written or read


def _snapshot(count: int = 2) -> dict[str, Any]:
    """Return a valid organization snapshot with the given row count."""
    rows = [
        {"org_id": f"{index:08x}-0000-0000-0000-000000000000", "name": f"org-{index}", "source": "msp"}
        for index in range(count)
    ]
    return {"ok": True, "reason": "organizations", "organizations": rows, "discovery_errors": []}


def test_handoff_round_trip_returns_the_snapshot_and_removes_the_file(tmp_path: Path) -> None:
    """The writer and the reader agree on the shape, so a snapshot comes back unchanged."""
    snapshot = _snapshot(3)  # Three synthetic rows
    written = HandoffWriter(tmp_path).write("discovery", snapshot)  # The worker side
    assert HandoffReader(tmp_path).read(written["handoff"], "discovery", "organizations") == snapshot
    assert list(tmp_path.iterdir()) == []  # Removed after use


def test_compare_handoff_round_trip_keeps_the_result_and_status(tmp_path: Path) -> None:
    """A comparison result comes back with its status, and unknown top-level keys are dropped."""
    reply = {"ok": True, "reason": "comparison", "status": 200, "result": {"rows": [{"name": "x"}]}, "extra": 1}
    written = HandoffWriter(tmp_path).write("compare", reply)  # The worker side
    read_back = HandoffReader(tmp_path).read(written["handoff"], "compare", "comparison")  # The parent side
    assert read_back == {"ok": True, "reason": "comparison", "status": 200, "result": {"rows": [{"name": "x"}]}}


@pytest.mark.parametrize(
    "content",
    [
        b"{not json",  # Malformed JSON
        b"",  # Empty file, a partial write
        b"\xff\xfe\x00",  # Not UTF-8
        json.dumps({"ok": True, "reason": "wrong", "organizations": [], "discovery_errors": []}).encode(),
        json.dumps({"ok": True, "reason": "organizations", "organizations": "x", "discovery_errors": []}).encode(),
        json.dumps(
            {
                "ok": True,
                "reason": "organizations",
                "organizations": [{"name": "n", "source": "msp"}],
                "discovery_errors": [],
            }
        ).encode(),  # A row without an ID
        json.dumps(
            {
                "ok": True,
                "reason": "organizations",
                "organizations": [{"org_id": "a", "name": "n", "source": "other"}],
                "discovery_errors": [],
            }
        ).encode(),  # Unknown grant source
        json.dumps({"ok": True, "reason": "organizations", "organizations": [], "discovery_errors": [{}]}).encode(),
    ],
)
def test_invalid_handoff_content_is_refused_and_removed(tmp_path: Path, content: bytes) -> None:
    """A file that is malformed, partial, or of the wrong shape is refused with export_incomplete and removed."""
    name = "handoff_discovery_0a1b2c3d.json"  # Exact allowed name
    (tmp_path / name).write_bytes(content)  # The invalid file
    assert HandoffReader(tmp_path).read(name, "discovery", "organizations") == {
        "ok": False,
        "reason": "export_incomplete",
    }
    assert list(tmp_path.iterdir()) == []  # The invalid file is gone


def test_handoff_above_16_mib_is_refused_and_removed(tmp_path: Path) -> None:
    """A file one byte over the handoff bound returns handoff_too_large and is removed."""
    name = "handoff_discovery_0a1b2c3d.json"  # Exact allowed name
    (tmp_path / name).write_bytes(b" " * (HANDOFF_MAX_BYTES + 1))  # One byte over the bound
    assert HandoffReader(tmp_path).read(name, "discovery", "organizations") == {
        "ok": False,
        "reason": "handoff_too_large",
    }
    assert list(tmp_path.iterdir()) == []  # The oversized file is gone


def test_symlinked_handoff_is_never_followed(tmp_path: Path) -> None:
    """A link named like a handoff is refused, its target stays untouched, and only the link is removed."""
    session_directory = tmp_path / "session"  # The private directory
    session_directory.mkdir()  # Created for the test
    target = tmp_path / "outside.json"  # A valid snapshot outside the directory
    target.write_text(json.dumps(_snapshot(1)), encoding="utf-8")  # Valid content behind the link
    name = "handoff_discovery_0a1b2c3d.json"  # Exact allowed name
    try:  # Creating a link needs a privilege on some Windows accounts
        (session_directory / name).symlink_to(target)  # The link under test
    except OSError:
        pytest.skip("this account cannot create a symbolic link")  # Nothing to test without a link
    assert HandoffReader(session_directory).read(name, "discovery", "organizations") == {
        "ok": False,
        "reason": "export_incomplete",
    }  # The link is refused
    assert target.exists()  # The target was not read, removed, or changed
    assert not (session_directory / name).is_symlink()  # Only the link itself was removed


def test_handoff_in_a_directory_owned_by_another_account_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A directory that another account owns is never read, and it is never cleaned by this reader."""
    name = "handoff_discovery_0a1b2c3d.json"  # Exact allowed name
    (tmp_path / name).write_text(json.dumps(_snapshot(1)), encoding="utf-8")  # A valid file in the directory
    monkeypatch.setattr(worker_client_module, "sys", SimpleNamespace(platform="linux"))  # Take the POSIX owner check
    monkeypatch.setattr(os, "getuid", lambda: 424242, raising=False)  # The current account is not the owner
    assert HandoffReader(tmp_path).read(name, "discovery", "organizations") == {
        "ok": False,
        "reason": "export_incomplete",
    }  # Refused before any open
    assert (tmp_path / name).exists()  # A directory this account does not own is left alone


def test_handoff_name_outside_the_pattern_is_refused_before_any_file_access(tmp_path: Path) -> None:
    """A name outside the exact pattern is refused, and no file outside the directory is read or removed."""
    outside = tmp_path / "secret.json"  # A file that a traversal name would reach
    outside.write_text(json.dumps(_snapshot(1)), encoding="utf-8")  # Valid content outside the directory
    session_directory = tmp_path / "session"  # The private directory
    session_directory.mkdir()  # Created for the test
    assert HandoffReader(session_directory).read("../secret.json", "discovery", "organizations") == {
        "ok": False,
        "reason": "export_incomplete",
    }
    assert outside.exists()  # The file outside the directory is untouched


def test_licensing_commands_use_their_own_deadlines_for_reply_and_lock() -> None:
    """A licensing command waits for its own spec deadline, and a caller deadline still wins."""
    client = WorkerClient(SESSION_ONE)  # Never started, so only the deadline rules run
    history = {"op": "licensing", "command": "history_export", "payload": {}}  # The longest command
    assert client._reply_deadline(history, None) == 900.0  # The reply deadline of the history export
    assert client._lock_wait(history, None) == 900.0  # The lock wait equals the same deadline
    assert client._reply_deadline(history, 5.0) == 5.0  # A caller deadline is used as given


def test_constructor_refuses_zero_and_negative_deadlines() -> None:
    """A literal zero or negative deadline is refused for each constructor field before any wait (issue #5282)."""
    with pytest.raises(ValueError, match="must be a finite number above 0"):  # Zero cannot bound a wait
        WorkerClient(SESSION_ONE, request_timeout_seconds=0)  # Integer zero request deadline
    with pytest.raises(ValueError, match="must be a finite number above 0"):  # A past deadline is refused
        WorkerClient(SESSION_ONE, request_timeout_seconds=-1)  # Negative integer request deadline
    with pytest.raises(ValueError, match="must be a finite number above 0"):  # Same lower bound for startup
        WorkerClient(SESSION_ONE, startup_timeout_seconds=0)  # Integer zero startup deadline
    with pytest.raises(ValueError, match="must be a finite number above 0"):  # Same refusal for startup
        WorkerClient(SESSION_ONE, startup_timeout_seconds=-1)  # Negative integer startup deadline


@pytest.mark.parametrize("bad_timeout", [0.0, -0.5, float("nan"), float("inf"), -float("inf"), True, "5", None])
def test_constructor_refuses_timeouts_that_cannot_bound_a_wait(bad_timeout: Any) -> None:
    """A zero, negative, non-finite, boolean, or non-numeric constructor deadline is refused before any wait."""
    with pytest.raises(ValueError, match="must be a finite number above 0"):  # Fixed message, no value echoed
        WorkerClient(SESSION_ONE, request_timeout_seconds=bad_timeout)  # Request deadline is checked
    with pytest.raises(ValueError, match="must be a finite number above 0"):  # Same rule for startup
        WorkerClient(SESSION_ONE, startup_timeout_seconds=bad_timeout)  # Startup deadline is checked


OVERSIZED_INTEGER = 10**400  # Above the float maximum, so only an exact integer comparison can refuse it


@pytest.mark.parametrize("oversized", [OVERSIZED_INTEGER, -OVERSIZED_INTEGER])
def test_oversized_integer_timeouts_are_refused_without_an_overflow(oversized: int) -> None:
    """An integer too large for a float is refused by the constructor and per request, never as an OverflowError."""
    with pytest.raises(ValueError, match="must be a finite number above 0"):  # Same message, no OverflowError
        WorkerClient(SESSION_ONE, request_timeout_seconds=oversized)  # Constructor request deadline
    with pytest.raises(ValueError, match="must be a finite number above 0"):  # Startup deadline has the same rule
        WorkerClient(SESSION_ONE, startup_timeout_seconds=oversized)  # Constructor startup deadline
    client = WorkerClient(SESSION_ONE)  # Never started, so only the request check runs
    reply = client.request(SESSION_ONE, {"op": "read", "name": "self"}, timeout_seconds=oversized)  # Per-request input
    assert reply == {"ok": False, "reason": "invalid_timeout"}  # Fixed refusal, no exception escapes
    assert client._process is None  # No worker was started


def test_constructor_accepts_the_default_and_the_longest_allowed_timeout() -> None:
    """The default deadline and the longest licensing deadline remain valid constructor values."""
    client = WorkerClient(
        SESSION_ONE,
        request_timeout_seconds=worker_client_module.MAX_TIMEOUT_SECONDS,
        startup_timeout_seconds=worker_client_module.DEFAULT_TIMEOUT_SECONDS,
    )  # Both boundary values are inside the allowed range
    assert client._request_timeout == worker_client_module.MAX_TIMEOUT_SECONDS  # Stored as given
    assert client._startup_timeout == worker_client_module.DEFAULT_TIMEOUT_SECONDS  # Stored as given


HISTORY_GRACE_SCRIPT = (
    "import sys; "
    '[(sys.stdout.write(\'{"ok":false,"reason":"malformed_request"}\\n\'), sys.stdout.flush()) '
    'if \'shutdown\' not in line else (sys.stdout.write(\'{"ok":true,"reason":"stopped"}\\n\'), '
    "sys.stdout.flush()) for line in sys.stdin]"
)  # Synthetic child accepts the parent request and answers shutdown without a Mist call


def test_history_export_request_accepts_the_parent_grace_timeout() -> None:
    """A 930-second caller deadline reaches the worker instead of returning invalid_timeout."""
    timeout = (
        max(worker_client_module.LICENSING_COMMAND_DEADLINES.values()) + worker_client_module.COMMAND_GRACE_SECONDS
    )
    client = WorkerClient(SESSION_ONE, command=[sys.executable, "-c", HISTORY_GRACE_SCRIPT])  # Synthetic child only
    operation = {"op": "licensing", "command": "history_export", "payload": {}}  # No external request can run
    reply = client.request(SESSION_ONE, operation, timeout_seconds=timeout)  # Exercise the actual request path
    assert reply == {"ok": False, "reason": "malformed_request"}  # The request passed timeout validation
    client.close()  # Stop the synthetic child with its fixed shutdown reply


@pytest.mark.parametrize("bad_timeout", [-0.5, 0, 0.0, float("nan"), float("inf"), True, "5"])
def test_request_refuses_invalid_timeout_without_starting_a_worker(bad_timeout: Any) -> None:
    """An invalid per-request deadline is refused before the lock, so no worker starts and nothing is sent."""
    client = WorkerClient(SESSION_ONE)  # Never started, so a start would show as a process
    reply = client.request(SESSION_ONE, {"op": "read", "name": "self"}, timeout_seconds=bad_timeout)
    assert reply == {"ok": False, "reason": "invalid_timeout"}  # Fixed refusal reason
    assert client._process is None  # No worker was started for the refused request
    assert not client._lock.locked()  # The lock was never taken


HANGING_WORKER_SCRIPT = (
    "import sys, time; from pathlib import Path; sys.stdin.readline(); "
    "Path(sys.argv[1]).write_text('started', encoding='ascii'); time.sleep(120)"
)  # The marker proves the child accepted the export before cancellation


def test_close_interrupts_an_active_export_promptly(tmp_path: Path) -> None:
    """Closing the client during a running export ends the process at once, so the export is cancelled."""
    marker = tmp_path / "export-started"  # Private evidence of the child accepting its request
    client = WorkerClient(SESSION_ONE, command=[sys.executable, "-c", HANGING_WORKER_SCRIPT, str(marker)])
    replies: list[dict[str, Any]] = []  # Reply of the caller thread
    caller = threading.Thread(
        target=lambda: replies.append(
            client.request(SESSION_ONE, {"op": "licensing", "command": "history_export", "payload": {}})
        ),
        daemon=True,
    )  # The export runs under its 900 second deadline, which the test must not wait for
    caller.start()  # The export is now active
    wait_until = time.monotonic() + 15  # Bounded wait for the export to start
    while time.monotonic() < wait_until and not marker.exists():
        time.sleep(0.05)  # Wait for the worker itself, not the Windows interpreter launcher
    assert marker.read_text(encoding="ascii") == "started"  # The export started in the actual child
    assert client._process is not None and client._lock.locked(), "the export never started"  # Control
    started = time.monotonic()  # Start of the close
    client.close()  # Must not wait for the export lock or its deadline
    caller.join(timeout=20)  # Bounded join, so a regression fails instead of hanging
    assert not caller.is_alive(), "the export still runs after close"
    assert time.monotonic() - started < 15  # Prompt, far below the 900 second deadline
    assert replies == [{"ok": False, "reason": "worker_exited"}]  # The cancelled export reports the exit only
    assert client._process is None  # The process was ended and its pipes released
    assert client.request(SESSION_ONE, {"op": "licensing", "command": "organizations", "payload": {}}) == {
        "ok": False,
        "reason": "worker_closed",
    }  # No later command starts a process again


MSP_ID_SELECTION = "33333333-3333-3333-3333-333333333333"  # Synthetic MSP that grants every selected organization
SELECTION_COUNT = 2001  # One above the former 4096-character request limit allowed for this selection
HISTORY_CHILD_SCRIPT = """
import json, sys
from pathlib import Path
protocol_out = sys.stdout  # Replies go to the real stdout, the only channel the parent reads
sys.stdout = sys.stderr  # Stray prints land on stderr, never in a reply
from tests.unit.mist_access_auth_operator.worker.fake_mist_http import (
    FakeHttpResponse, FakeHttpSession, install_network_block,
)
install_network_block()  # Any socket use in the worker fails at once
from mistapi import APISession
from src.mist.access.auth.operator.worker.worker import run_stdio_worker
from src.foundation.support.utils.rate_limiting import RateLimitingUtils
RateLimitingUtils.get_rate_limited_delay = staticmethod(lambda *args, **kwargs: (None, 0.0))  # Pacing is not under test

def write_reply(line):  # One reply per request, flushed at once
    protocol_out.write(line + chr(10))
    protocol_out.flush()

def _replies_from(canned):  # Each route is [status, body] or [status, body, paging headers]
    replies = {}
    for path, entry in canned.items():
        reply = FakeHttpResponse(entry[0], entry[1])
        if len(entry) > 2:
            reply.headers = entry[2]  # Paging evidence that the parent route carries
        replies[path] = reply
    return replies

with open(sys.argv[1], encoding="utf-8") as handle:  # Synthetic Mist replies only
    canned = json.load(handle)
fake = FakeHttpSession(_replies_from(canned))
api = APISession(host="api.mist.com", show_cli_notif=False, console_log_level=0)
api._new_session = lambda: fake
sys.exit(run_stdio_worker(api, sys.stdin, write_reply, 20.0, Path(sys.argv[2])))
"""  # The production entry point, with synthetic HTTP and the private export directory from the parent


def _selection_routes(org_ids: list[str]) -> dict[str, list[Any]]:
    """Return canned replies that grant every organization and give each one whole license reads."""
    self_body = {
        "id": "aaaaaaaa-0000-0000-0000-00000000000a",
        "email": "operator-one@example.com",
        "two_factor_required": False,
        "privileges": [{"scope": "msp", "msp_id": MSP_ID_SELECTION, "role": "admin"}],
    }  # One MSP grant, so discovery lists every organization below
    routes: dict[str, list[Any]] = {
        "/api/v1/login": [200, {}],  # Password accepted
        "/api/v1/self": [200, self_body],  # Identity and grants
        f"/api/v1/msps/{MSP_ID_SELECTION}/orgs": [
            200,
            [{"id": org_id, "name": f"org-{index}"} for index, org_id in enumerate(org_ids)],
            {"X-Page-Limit": str(len(org_ids)), "X-Page-Page": "1", "X-Page-Total": str(len(org_ids))},  # One page
        ],  # The complete grant list
    }
    for org_id in org_ids:  # Each organization has a whole summary and a whole site usage read
        routes[f"/api/v1/orgs/{org_id}/licenses"] = [200, {"licenses": [], "amendments": []}]
        routes[f"/api/v1/orgs/{org_id}/licenses/usages"] = [200, []]
    return routes


@pytest.mark.timeout(240)  # Bounded: a hung child fails the test instead of stalling the suite
def test_complete_selection_of_2001_organizations_round_trips_through_the_real_child(tmp_path: Path) -> None:
    """A 2001-organization history export crosses the parent encoder and the child serve_lines path intact."""
    org_ids = [f"{index:08x}-0000-0000-0000-000000000000" for index in range(SELECTION_COUNT)]  # Synthetic IDs
    request = {
        "op": "licensing",
        "command": "history_export",
        "payload": {"selected_ids": org_ids, "formats": ["csv"]},
    }  # The complete selection, far above 4096 bytes
    encoded = WorkerClient._encode(request)  # The parent encoder output for the whole selection
    assert isinstance(encoded, str)  # The parent accepts the whole selection as one text line
    assert encoded.endswith("\n") and json.loads(encoded) == request  # One line that decodes to the same request
    routes_file = tmp_path / "selection-routes.json"  # Synthetic Mist replies for this one test
    routes_file.write_text(json.dumps(_selection_routes(org_ids)), encoding="utf-8")  # Written before the child
    exports = tmp_path / "exports"  # The private export directory of this session
    exports.mkdir()  # Created for the child
    client = WorkerClient(
        SESSION_ONE,
        command=[sys.executable, "-c", HISTORY_CHILD_SCRIPT, str(routes_file), str(exports)],
        export_directory=exports,
    )  # The real child entry point with the synthetic routes
    try:  # Always end the child
        assert client.request(SESSION_ONE, {"op": "login", "credentials": SYNTHETIC_CREDENTIALS})["ok"] is True
        reply = client.request(SESSION_ONE, request)  # The full selection, through the child serve_lines path
    finally:  # Never leave the child running
        client.close()  # Ends the process
    assert reply["ok"] is True and reply["reason"] == "history_exported"  # Not refused for size
    assert reply["organization_count"] == SELECTION_COUNT  # Every selected organization was read
    written = reply["files"][0]  # The one requested format
    assert written["format"] == "csv" and (exports / written["filename"]).stat().st_size == written["bytes"]


def test_request_above_the_16_mib_byte_bound_is_refused_explicitly() -> None:
    """A request over the shared byte bound is refused by the parent encoder, with no truncated line."""
    oversized = {"op": "licensing", "command": "history_export", "payload": {"selected_ids": ["x" * MAX_REQUEST_BYTES]}}
    assert WorkerClient._encode(oversized) is None  # Refused, nothing is cut to fit


def test_child_serve_lines_accepts_a_request_inside_the_byte_bound() -> None:
    """The worker reads a 2001-organization request line, and it reaches the command, not a size refusal."""
    line = (
        json.dumps(
            {
                "op": "licensing",
                "command": "history_export",
                "payload": {
                    "selected_ids": [f"{index:08x}-0000-0000-0000-000000000000" for index in range(SELECTION_COUNT)]
                },
            }
        )
        + "\n"
    )  # One line, sent before any login
    replies: list[str] = []  # Every reply line the worker wrote
    serve_lines(OperatorWorker(object()), [line, json.dumps({"op": "shutdown"}) + "\n"], replies.append)  # No login
    assert json.loads(replies[0]) == {"ok": False, "reason": "not_authenticated"}  # Past the size check, at login


SDK_SILENCER = "src.mist.access.auth.operator.worker.worker.silence_sdk_output"  # Patched in each entry-point test


def test_empty_request_stream_writes_no_reply_and_exits_zero(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A worker whose input ends at once writes nothing and returns exit code zero."""
    monkeypatch.setattr(SDK_SILENCER, lambda: None)  # Keep the SDK logger state of this test process unchanged
    replies: list[str] = []  # Every reply line the worker writes
    exit_code = run_stdio_worker(object(), [], replies.append, export_directory=tmp_path)  # No request line at all
    assert exit_code == 0 and replies == []  # Clean end of input, nothing written


def test_absent_export_directory_still_answers_shutdown(monkeypatch: pytest.MonkeyPatch) -> None:
    """A worker with no export directory still answers shutdown, then exits with code zero."""
    monkeypatch.setattr(SDK_SILENCER, lambda: None)  # Keep the SDK logger state of this test process unchanged
    replies: list[str] = []  # Every reply line the worker writes
    shutdown_line = json.dumps({"op": "shutdown"}) + "\n"  # One request, which needs no Mist call
    exit_code = run_stdio_worker(object(), [shutdown_line], replies.append, export_directory=None)  # No directory
    assert exit_code == 0  # The worker ended cleanly after shutdown
    assert [json.loads(line) for line in replies] == [{"ok": True, "reason": "shutdown"}]  # Exactly one reply


def test_bad_json_request_line_gets_the_fixed_malformed_reply() -> None:
    """A request line that is not JSON gets a fixed reason, and its text is never echoed."""
    bad_line = "bad json"  # Not JSON, so the worker must refuse it at the parse step
    replies: list[str] = []  # Every reply line the worker writes
    serve_lines(OperatorWorker(object()), [bad_line + "\n"], replies.append)  # Feed the bad line
    assert [json.loads(line) for line in replies] == [{"ok": False, "reason": "malformed_request"}]  # Fixed reason
    assert bad_line not in replies[0]  # The malformed text is never echoed back
