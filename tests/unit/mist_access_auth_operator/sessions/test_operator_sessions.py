"""Tests that bind parent-side workers to operator sessions. Mocked HTTP, synthetic operators only.

Each login starts its own worker process. The tests show that operators cannot use each
other's workers, that authorization runs before any organization read, that a failed login,
an expiry, or a close ends the worker, and that no secret reaches a reply or a log line.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from src.mist.access.auth.operator.sessions.operator_sessions import (
    REASON_MSP_EVIDENCE_MISSING,
    REASON_NOT_VERIFIED,
    REASON_ORG_NOT_PERMITTED,
    REASON_SESSION_NOT_FOUND,
    OpenedSession,
    OperatorSessionService,
)
from src.mist.access.auth.operator.sessions.session_store import OperatorCleanupError, OperatorSessionStore
from src.mist.access.auth.operator.worker.licensing import COMMAND_GRACE_SECONDS, LICENSING_COMMAND_DEADLINES
from src.mist.access.auth.operator.worker.worker import MSP_SITE_READ_TIMEOUT_SECONDS
from src.mist.access.auth.operator.worker.worker_client import WorkerClient
from tests.unit.mist_access_auth_operator.worker.test_operator_worker import (
    CHILD_WORKER_SCRIPT,
    RAW_MARKER,
    SECRET_MARKER,
)

USER_A = "aaaaaaaa-0000-0000-0000-00000000000a"  # Synthetic operator one
USER_B = "bbbbbbbb-0000-0000-0000-00000000000b"  # Synthetic operator two
USER_C = "cccccccc-0000-0000-0000-00000000000c"  # Synthetic operator without MSP evidence
MSP_ID = "dddddddd-0000-0000-0000-00000000000d"  # Synthetic MSP that the MSP-scoped privilege names
ORG_A = "11111111-1111-1111-1111-111111111111"  # Organization granted to operator one
ORG_B = "22222222-2222-2222-2222-222222222222"  # Organization granted to operator two
EMAIL_A, EMAIL_B, EMAIL_C = "op-a@example.com", "op-b@example.com", "op-c@example.com"  # Synthetic logins
GOOD_PASSWORD = "synthetic-good-password"  # Synthetic password the mocked login accepts
WRONG_PASSWORD = SECRET_MARKER  # Synthetic password the mocked login rejects, planted for leak checks
PINNED_CLOUD_HOST = "api.mist.com"  # Catalog host the worker requires, so every synthetic login names one


@pytest.fixture(autouse=True)
def _pin_catalog_cloud(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pass a catalog host to every login in this module, because the worker refuses a login without one."""
    original_open = OperatorSessionService.open  # The real method, kept for the wrapped call

    def open_with_pinned_cloud(  # pylint: disable=too-many-arguments  # Mirrors the public open signature
        self: OperatorSessionService,
        email: str,
        password: str,
        two_factor: str | None = None,
        cloud_host: str | None = PINNED_CLOUD_HOST,
    ) -> Any:
        """Forward the call with the pinned catalog host when the test names none."""
        return original_open(self, email, password, two_factor, cloud_host)  # Same behavior, host supplied

    monkeypatch.setattr(OperatorSessionService, "open", open_with_pinned_cloud)  # Restored after each test


def _operator_routes(
    user_id: str, email: str, org_id: str, msp: bool, password_ok: bool = True
) -> dict[str, list[Any]]:
    """Return canned Mist replies for one synthetic operator."""
    privileges: list[dict[str, Any]] = [{"org_id": org_id, "role": "admin", "scope": "org"}]  # The org grant
    if msp:  # An MSP operator also carries the MSP-scoped privilege that names the MSP
        privileges.append({"msp_id": MSP_ID, "role": "admin", "scope": "msp"})  # MSP evidence with its msp_id
    self_body = {  # The self body carries a field the worker must never return
        "id": user_id,
        "email": email,
        "two_factor_required": False,
        "privileges": privileges,
        "private_note": RAW_MARKER,
    }
    sites = [
        {"id": user_id, "org_id": org_id, "name": f"name-{user_id[:4]}", "nested": {"secret": RAW_MARKER}}
    ]  # Supply the valid site and organization identifiers the worker requires.
    login = [200, {}] if password_ok else [401, {"detail": RAW_MARKER}]  # Password accepted or rejected
    routes = {
        "/api/v1/login": login,
        "/api/v1/self": [200, self_body],
        "/api/v1/self/usage": [200, {"requests": 0, "request_limit": 5000}],
        f"/api/v1/orgs/{org_id}/sites": [200, sites],
    }  # Keep all discovery calls in the synthetic transport.
    if msp:  # Each operator's complete MSP list contains only its own organization.
        routes[f"/api/v1/msps/{MSP_ID}/orgs"] = [
            200,
            [{"id": org_id, "name": f"org-{user_id[:4]}"}],
            {"X-Page-Total": "1", "X-Page-Limit": "1", "X-Page-Page": "1"},
        ]
    return routes


class SpyClient(WorkerClient):
    """A real worker client that records each operation it is asked to run."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Start with an empty operation log."""
        super().__init__(*args, **kwargs)  # The real client behavior
        self.operations: list[dict[str, Any]] = []  # Every operation sent through request
        self.deadlines: list[float | None] = []  # Record the parent deadline for each operation.

    def request(
        self, session_id: str, operation: dict[str, Any], timeout_seconds: float | None = None
    ) -> dict[str, Any]:
        """Record the operation, then run it through the real client."""
        self.operations.append(operation)  # Keep the evidence before the call
        self.deadlines.append(timeout_seconds)  # Verify that discovery can finish before the parent times out.
        return super().request(session_id, operation, timeout_seconds)  # Real request path


class Harness:
    """Builds a service whose workers run the mocked worker process, one routes file per login email."""

    def __init__(
        self,
        tmp_path: Path,
        profiles: dict[str, dict[str, list[Any]]],
        store: OperatorSessionStore | None = None,
        on_close: Callable[[str], None] | None = None,
    ) -> None:
        """Store the per-email replies, the session store, and the optional close hook."""
        self._tmp = tmp_path  # Where each synthetic routes file is written
        self._profiles = profiles  # Synthetic Mist replies keyed by login email
        self.clients: dict[str, SpyClient] = {}  # The worker created for each login email
        self.store = store or OperatorSessionStore()  # Session store shared by the service
        self.service = OperatorSessionService(self.store, self._factory, tmp_path, on_close=on_close)  # Under test

    def _factory(self, session_id: str, email: str, export_directory: Path) -> WorkerClient:
        """Start one mocked worker for one login, and remember it for the assertions."""
        routes_file = self._tmp / f"{session_id}-routes.json"  # Synthetic replies for this worker only
        routes_file.write_text(json.dumps(self._profiles.get(email, {})), encoding="utf-8")  # Written before start
        command = [sys.executable, "-c", CHILD_WORKER_SCRIPT, str(routes_file), "20"]  # Mocked worker
        client = SpyClient(session_id, command=command, export_directory=export_directory)  # Spy on its requests
        self.clients[email] = client  # Keep the worker for the test to inspect
        return client  # The service binds this worker to its session


def _profiles(password_ok: bool = True) -> dict[str, dict[str, list[Any]]]:
    """Return the three synthetic operators: two with MSP evidence and one without."""
    return {
        EMAIL_A: _operator_routes(USER_A, EMAIL_A, ORG_A, msp=True, password_ok=password_ok),
        EMAIL_B: _operator_routes(USER_B, EMAIL_B, ORG_B, msp=True, password_ok=password_ok),
        EMAIL_C: _operator_routes(USER_C, EMAIL_C, ORG_A, msp=False, password_ok=password_ok),
    }


def test_each_login_gets_its_own_worker_and_reads_only_its_own_org(tmp_path: Path) -> None:
    """Two operators each get their own worker, and each reads only the organization it was granted."""
    harness = Harness(tmp_path, _profiles())
    opened_a = harness.service.open(EMAIL_A, GOOD_PASSWORD)  # Operator one logs in
    opened_b = harness.service.open(EMAIL_B, GOOD_PASSWORD)  # Operator two logs in
    assert opened_a.ok and opened_b.ok and opened_a.token != opened_b.token  # Two distinct sessions
    assert harness.clients[EMAIL_A].session_id != harness.clients[EMAIL_B].session_id  # Distinct workers
    sites_a = harness.service.read_org_sites(opened_a.token, ORG_A)  # Operator one reads its own org
    sites_b = harness.service.read_org_sites(opened_b.token, ORG_B)  # Operator two reads its own org
    assert sites_a["data"][0]["name"] == f"name-{USER_A[:4]}"  # Operator one's data
    assert sites_b["data"][0]["name"] == f"name-{USER_B[:4]}"  # Operator two's data
    harness.service.close(opened_a.token)  # Clean up both sessions
    harness.service.close(opened_b.token)  # Clean up both sessions


def test_a_token_cannot_reach_another_operators_organization(tmp_path: Path) -> None:
    """Each token is refused for an organization that belongs to the other operator."""
    harness = Harness(tmp_path, _profiles())
    opened_a = harness.service.open(EMAIL_A, GOOD_PASSWORD)
    opened_b = harness.service.open(EMAIL_B, GOOD_PASSWORD)
    assert harness.service.read_org_sites(opened_a.token, ORG_B) == {"ok": False, "reason": REASON_ORG_NOT_PERMITTED}
    assert harness.service.read_org_sites(opened_b.token, ORG_A) == {"ok": False, "reason": REASON_ORG_NOT_PERMITTED}
    harness.service.close(opened_a.token)
    harness.service.close(opened_b.token)


def test_authorization_checks_msp_grants_in_worker(tmp_path: Path) -> None:
    """A foreign MSP organization reaches only the worker's authorization check."""
    harness = Harness(tmp_path, _profiles())
    opened = harness.service.open(EMAIL_A, GOOD_PASSWORD)
    worker = harness.clients[EMAIL_A]
    before = len(worker.operations)  # Operations recorded after the login
    assert harness.service.read_org_sites(opened.token, ORG_B)["reason"] == REASON_ORG_NOT_PERMITTED  # Foreign org
    assert harness.service.read_org_sites(opened.token, "")["reason"] == REASON_ORG_NOT_PERMITTED  # Blank org
    assert len(worker.operations) == before + 1  # Only the foreign organization needs worker discovery.
    harness.service.close(opened.token)


def test_msp_only_operator_reads_only_a_discovered_organization(tmp_path: Path) -> None:
    """A parent session permits an MSP-only site read only after worker discovery."""
    profiles = _profiles()  # Each synthetic operator has separate transport responses.
    profiles[EMAIL_A]["/api/v1/self"][1]["privileges"] = [{"scope": "msp", "msp_id": MSP_ID, "role": "read"}]
    harness = Harness(tmp_path, profiles)  # Use a real child worker with no live network access.
    opened = harness.service.open(EMAIL_A, GOOD_PASSWORD)  # Bind the worker to the verified operator.
    try:
        reply = harness.service.read_org_sites(opened.token, ORG_A)  # The organization is in the MSP list.
        assert reply["ok"] is True  # Complete worker discovery permits the site read.
        assert reply["data"][0]["name"] == f"name-{USER_A[:4]}"  # Return only the selected organization's sites.
        assert harness.clients[EMAIL_A].deadlines[-1] == MSP_SITE_READ_TIMEOUT_SECONDS + COMMAND_GRACE_SECONDS
        denied = harness.service.read_org_sites(opened.token, ORG_B)  # The other organization is not in the list.
        assert denied == {"ok": False, "reason": REASON_ORG_NOT_PERMITTED}
    finally:
        harness.service.close(opened.token)  # Reap the synthetic worker on both success and failure.


def test_forged_or_absent_tokens_reach_no_worker(tmp_path: Path) -> None:
    """A token that the store does not hold, or no token at all, sends nothing to any worker."""
    harness = Harness(tmp_path, _profiles())
    opened = harness.service.open(EMAIL_A, GOOD_PASSWORD)
    worker = harness.clients[EMAIL_A]
    before = len(worker.operations)  # Operations recorded after the login
    assert harness.service.read_org_sites("forged-token", ORG_A) == {"ok": False, "reason": REASON_SESSION_NOT_FOUND}
    assert harness.service.read_org_sites(None, ORG_A) == {"ok": False, "reason": REASON_SESSION_NOT_FOUND}
    assert len(worker.operations) == before  # No read reached the worker
    harness.service.close(opened.token)


def test_failed_login_stores_nothing_and_ends_the_worker(tmp_path: Path) -> None:
    """An unconfirmed password failure stores no session and ends the worker."""
    harness = Harness(tmp_path, _profiles(password_ok=False))
    opened = harness.service.open(EMAIL_A, WRONG_PASSWORD)
    assert opened.ok is False and opened.reason == "worker_unavailable" and opened.token is None  # No verified status
    assert len(harness.store._sessions) == 0  # Nothing was stored
    assert harness.clients[EMAIL_A]._process is None  # The worker was ended


def _open_with_child_login_reply(
    tmp_path: Path, child_body: bytes
) -> tuple[OpenedSession, OperatorSessionStore, SpyClient]:
    """Log in through a real worker whose child process writes the given reply bytes, then a newline."""
    store = OperatorSessionStore()  # Fresh store, so any stored session would be visible
    clients: list[SpyClient] = []  # The one real worker the factory starts

    def factory(session_id: str, _email: str, export_directory: Path) -> WorkerClient:
        """Start the real worker client against a child that reads the login line, then writes the body."""
        script = (
            f"import sys; sys.stdin.readline(); "
            f"sys.stdout.buffer.write({child_body!r} + bytes([10])); sys.stdout.flush()"
        )  # Read the login line, then write the reply bytes and one newline
        child = [sys.executable, "-c", script]  # Reply bytes and one newline, as the transport delivers them
        client = SpyClient(session_id, command=child, export_directory=export_directory)  # Real client, fake child
        clients.append(client)  # Keep it for the assertions
        return client

    service = OperatorSessionService(store, factory, tmp_path)  # Service under test
    opened = service.open(EMAIL_A, GOOD_PASSWORD)  # One login through the real reply path
    return opened, store, clients[0]


def test_empty_body_login_reply_fails_closed_and_stores_nothing(tmp_path: Path) -> None:
    """A login reply with an empty body is refused with a fixed reason, stores nothing, and ends the worker."""
    opened, store, worker = _open_with_child_login_reply(tmp_path, b"")  # Only the newline arrives
    assert opened.ok is False and opened.reason == "malformed_reply" and opened.token is None  # Fixed refusal
    assert len(store._sessions) == 0  # Nothing was stored
    assert worker._process is None and worker._closed is True  # The worker was ended
    assert not worker.export_directory.exists()  # Its private folder was removed


def test_malformed_json_login_reply_fails_closed_and_stores_nothing(tmp_path: Path) -> None:
    """A login reply that is not JSON is refused with a fixed reason, stores nothing, and ends the worker."""
    opened, store, worker = _open_with_child_login_reply(tmp_path, b"bad json")  # Text that is not JSON
    assert opened.ok is False and opened.reason == "malformed_reply" and opened.token is None  # Fixed refusal
    assert len(store._sessions) == 0  # Nothing was stored
    assert worker._process is None and worker._closed is True  # The worker was ended
    assert not worker.export_directory.exists()  # Its private folder was removed


def test_missing_msp_evidence_fails_closed_and_ends_the_worker(tmp_path: Path) -> None:
    """An operator without an MSP-scoped privilege gets no session, and the worker ends."""
    harness = Harness(tmp_path, _profiles())
    opened = harness.service.open(EMAIL_C, GOOD_PASSWORD)
    assert opened.ok is False and opened.reason == REASON_MSP_EVIDENCE_MISSING  # Fails closed
    assert len(harness.store._sessions) == 0  # Nothing was stored
    assert harness.clients[EMAIL_C]._process is None  # The worker was ended


def test_expiry_ends_the_worker(tmp_path: Path) -> None:
    """A session past its lifetime stops resolving, and its worker is ended."""
    clock_now = [datetime(2026, 1, 1, tzinfo=UTC)]  # Mutable clock for the test
    store = OperatorSessionStore(ttl=timedelta(hours=1), clock=lambda: clock_now[0])  # One-hour lifetime
    harness = Harness(tmp_path, _profiles(), store=store)
    opened = harness.service.open(EMAIL_A, GOOD_PASSWORD)
    worker = harness.clients[EMAIL_A]
    clock_now[0] = clock_now[0] + timedelta(hours=2)  # Move past the lifetime
    assert harness.service.read_org_sites(opened.token, ORG_A) == {"ok": False, "reason": REASON_SESSION_NOT_FOUND}
    assert worker._process is None and worker._closed is True  # The expired session ended its worker


def test_close_ends_the_worker_and_refuses_later_reads(tmp_path: Path) -> None:
    """Closing a session ends its worker, and later reads with the same token are refused."""
    harness = Harness(tmp_path, _profiles())
    opened = harness.service.open(EMAIL_A, GOOD_PASSWORD)
    worker = harness.clients[EMAIL_A]
    harness.service.close(opened.token)
    assert worker._process is None  # The worker was ended by the close
    assert harness.service.read_org_sites(opened.token, ORG_A) == {"ok": False, "reason": REASON_SESSION_NOT_FOUND}


class IncompleteWorker:
    """A worker whose login reply lacks the identity fields the portal needs."""

    def __init__(self) -> None:
        """Start with no close recorded and no export folder."""
        self.closed = False  # True once the service ends the worker
        self.export_directory: Path | None = None  # No folder was created for this stub

    def request(
        self, session_id: str, operation: dict[str, Any], timeout_seconds: float | None = None
    ) -> dict[str, Any]:
        """Answer a login with a verified reason but no grant or MSP evidence."""
        return {"ok": True, "reason": "authenticated", "identity": {"mist_user_id": USER_A}}  # Incomplete evidence

    def close(self) -> None:
        """Record that the service ended this worker."""
        self.closed = True  # The service must end it when evidence is incomplete


def test_incomplete_identity_evidence_fails_closed(tmp_path: Path) -> None:
    """A login reply without grants or the MSP flag stores nothing and ends the worker."""
    worker = IncompleteWorker()
    service = OperatorSessionService(
        OperatorSessionStore(), lambda session_id, email, directory: worker, tmp_path  # type: ignore[arg-type,return-value]
    )
    opened = service.open(EMAIL_A, GOOD_PASSWORD)
    assert opened.ok is False and opened.reason == REASON_NOT_VERIFIED  # Fixed reason
    assert worker.closed is True  # The worker was ended


class EchoingRefusalWorker(IncompleteWorker):
    """A worker that refuses every login and repeats the submitted password as its reason text."""

    def request(
        self, session_id: str, operation: dict[str, Any], timeout_seconds: float | None = None
    ) -> dict[str, Any]:
        """Return a refusal whose reason is the password from the login request, which is never a fixed code."""
        password = operation["credentials"]["password"]  # The synthetic secret that this request carried
        return {"ok": False, "reason": password}  # Worker text in the reason field, as an unsafe worker could send


def test_a_refusal_that_echoes_the_password_is_reduced_to_a_fixed_reason(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A worker reason that repeats the password is never logged or returned, and the refused worker is ended."""
    caplog.set_level(logging.DEBUG)  # Capture every parent log line
    worker = EchoingRefusalWorker()
    service = OperatorSessionService(
        OperatorSessionStore(), lambda session_id, email, directory: worker, tmp_path  # type: ignore[arg-type,return-value]
    )
    opened = service.open(EMAIL_A, GOOD_PASSWORD)  # The worker repeats this password in its refusal
    logs = " ".join(record.getMessage() for record in caplog.records)  # Everything the parent logged
    assert opened.ok is False and opened.reason == REASON_NOT_VERIFIED  # Only the fixed reason is returned
    assert GOOD_PASSWORD not in logs and GOOD_PASSWORD not in repr(opened)  # The echoed secret stays out of both
    assert "reason not_verified" in logs  # The log names the fixed label, not the echoed text
    assert worker.closed is True  # The refused worker is still ended


def test_no_secret_reaches_any_reply_or_log(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A failed login and a successful read carry no password, no Mist detail, and no nested field."""
    caplog.set_level(logging.DEBUG)  # Capture every parent log line
    harness = Harness(tmp_path, _profiles(), store=None)
    failed = harness.service.open(EMAIL_A, WRONG_PASSWORD)  # Planted password and Mist detail
    good = harness.service.open(EMAIL_B, GOOD_PASSWORD)  # A successful login for the read check
    read = harness.service.read_org_sites(good.token, ORG_B)  # Carries a nested planted field
    replies = json.dumps({"failed": failed.reason, "read": read})  # Everything the caller receives
    logs = " ".join(record.getMessage() for record in caplog.records)  # Everything the parent logged
    for marker in (WRONG_PASSWORD, RAW_MARKER, GOOD_PASSWORD):  # Every planted secret
        assert marker not in replies, f"Secret reached a reply: {marker}"  # Not in any reply
        assert marker not in logs, f"Secret reached a log: {marker}"  # Not in any log line
    harness.service.close(good.token)


class ScriptedClient:
    """A stand-in worker that answers login with a verified identity and licensing with a scripted handler."""

    def __init__(
        self,
        session_id: str,
        export_directory: Path,
        handler: Callable[[dict[str, Any], Path], dict[str, Any]],
    ) -> None:
        """Bind the stand-in to its session and folder, and record each request it receives."""
        self.session_id = session_id  # The one session this stand-in serves
        self.export_directory = export_directory  # Private folder the service removes on close
        self._handler = handler  # Scripted reply for each licensing command
        self.requests: list[tuple[dict[str, Any], float | None]] = []  # Operation and deadline for each request
        self.closed = False  # True once the service ends the stand-in

    def request(
        self, session_id: str, operation: dict[str, Any], timeout_seconds: float | None = None
    ) -> dict[str, Any]:
        """Answer login with a verified identity, and answer licensing with the scripted reply."""
        self.requests.append((operation, timeout_seconds))  # Keep the evidence before the reply
        if operation["op"] == "login":  # The verified MSP identity for one org
            identity = {"mist_user_id": USER_A, "email": EMAIL_A, "org_roles": {ORG_A: "admin"}, "msp_operator": True}
            return {"ok": True, "reason": "authenticated", "identity": identity}  # Complete evidence
        return self._handler(operation, self.export_directory)  # The scripted licensing reply

    def close(self) -> None:
        """Record that the service ended this stand-in."""
        self.closed = True  # The service must end the worker on every removal path


def _scripted_service(
    tmp_path: Path,
    handler: Callable[[dict[str, Any], Path], dict[str, Any]],
    on_close: Callable[[str], None] | None = None,
    on_session_closed: Callable[[str], None] | None = None,
) -> tuple[OperatorSessionService, OperatorSessionStore, list[ScriptedClient]]:
    """Build a service whose every login gets a scripted stand-in and a private folder."""
    clients: list[ScriptedClient] = []  # Every stand-in the factory created

    def factory(session_id: str, email: str, directory: Path) -> WorkerClient:
        """Create one stand-in for one login, with its own folder."""
        client = ScriptedClient(session_id, directory, handler)  # One stand-in per login
        clients.append(client)  # Keep it for the assertions
        return client  # type: ignore[return-value]

    store = OperatorSessionStore()  # Fresh store for each test
    service = OperatorSessionService(  # Service under test
        store, factory, tmp_path, on_close=on_close, on_session_closed=on_session_closed
    )
    return service, store, clients


class ChallengingClient(ScriptedClient):
    """A stand-in whose password step opens a second-factor challenge, and whose code step accepts one code."""

    def request(
        self, session_id: str, operation: dict[str, Any], timeout_seconds: float | None = None
    ) -> dict[str, Any]:
        """Open the challenge on login, and accept only the synthetic code on the second-factor step."""
        self.requests.append((operation, timeout_seconds))  # Keep each request for the assertions
        if operation["op"] == "login":  # Mist asks for a second factor after the password
            return {"ok": False, "reason": "mfa_required"}  # The challenge is open on this worker
        if operation["credentials"]["two_factor"] == "482913":  # The one synthetic code that Mist accepts
            identity = {"mist_user_id": USER_A, "email": EMAIL_A, "org_roles": {ORG_A: "admin"}, "msp_operator": True}
            return {"ok": True, "reason": "authenticated", "identity": identity}  # Verified after the code
        return {"ok": False, "reason": "code_not_confirmed"}  # Any other code is not confirmed


def _challenging_service(tmp_path: Path) -> tuple[OperatorSessionService, list[ChallengingClient]]:
    """Build a service whose every login opens a challenge on its own stand-in worker."""
    clients: list[ChallengingClient] = []  # Every stand-in the factory created

    def factory(session_id: str, email: str, directory: Path) -> WorkerClient:
        """Create one challenging stand-in for one login, with its own folder."""
        client = ChallengingClient(session_id, directory, _no_reply)  # One stand-in per login
        clients.append(client)  # Keep it for the assertions
        return client  # type: ignore[return-value]

    return OperatorSessionService(OperatorSessionStore(), factory, tmp_path), clients  # type: ignore[arg-type]


def test_a_one_shot_code_finishes_the_challenge_on_the_same_worker(tmp_path: Path) -> None:
    """A one-shot login with its code answers the challenge on the worker that opened it, and returns a session."""
    service, clients = _challenging_service(tmp_path)
    opened = service.open(EMAIL_A, GOOD_PASSWORD, "482913")  # The password and its code in one call
    assert opened.ok is True and opened.reason == "authenticated"  # The code completed the sign-in
    assert [operation["op"] for operation, _ in clients[0].requests] == ["login", "second_factor"]  # One password only
    service.close(opened.token)


def test_a_one_shot_unconfirmed_code_releases_its_challenge(tmp_path: Path) -> None:
    """A one-shot code that Mist does not confirm ends the worker, because no browser is left to retry it."""
    service, clients = _challenging_service(tmp_path)
    opened = service.open(EMAIL_A, GOOD_PASSWORD, "000000")  # A code that Mist does not confirm
    assert opened.ok is False and opened.reason == "code_not_confirmed"  # Refused with the unconfirmed reason
    assert opened.token is None and clients[0].closed is True  # No session, and the worker is released


def _no_reply(operation: dict[str, Any], directory: Path) -> dict[str, Any]:
    """Fail the test if a licensing command reaches a handler that the test did not expect."""
    raise AssertionError(f"Unexpected licensing command {operation.get('command')} in {directory.name}")


def test_close_runs_the_hook_before_the_worker_stops_and_the_folder_goes(tmp_path: Path) -> None:
    """The close hook sees a live worker and its folder, and then both are removed in order."""
    seen: list[tuple[str, bool, bool]] = []  # Digest, worker closed, folder present, at hook time
    service, _store, clients = _scripted_service(
        tmp_path,
        _no_reply,
        on_close=lambda digest: seen.append((digest, clients[0].closed, clients[0].export_directory.is_dir())),
    )
    opened = service.open(EMAIL_A, GOOD_PASSWORD)
    service.close(opened.token)
    digest, closed_at_hook, folder_at_hook = seen[0]
    assert digest == hashlib.sha256(opened.token.encode("utf-8")).hexdigest()  # 64-character session digest
    assert len(digest) == 64 and (closed_at_hook, folder_at_hook) == (False, True)  # Hook runs first
    assert clients[0].closed is True and not clients[0].export_directory.exists()  # Then worker and folder go


def test_session_closed_hook_runs_after_successful_cleanup(tmp_path: Path) -> None:
    """The retention hook receives the store digest only after the worker and folder are released."""
    seen: list[tuple[str, bool, bool]] = []  # Digest, worker state, and folder state at callback time
    service, _store, clients = _scripted_service(
        tmp_path,
        _no_reply,
        on_session_closed=lambda digest: seen.append((digest, clients[0].closed, clients[0].export_directory.exists())),
    )
    opened = service.open(EMAIL_A, GOOD_PASSWORD)  # Open one synthetic session
    service.close(opened.token)  # Complete worker and folder cleanup
    expected = hashlib.sha256(opened.token.encode("utf-8")).hexdigest()  # The store's digest key
    assert seen == [(expected, True, False)]  # Callback runs after all resources are released


def test_session_closed_hook_waits_until_failed_cleanup_retries_successfully(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed cleanup keeps the retention entry until a later release succeeds."""
    seen: list[str] = []  # Digests removed from browser retention
    service, _store, _clients = _scripted_service(tmp_path, _no_reply, on_session_closed=seen.append)
    original_remove = service._remove_directory  # Restore the real file cleanup for the retry
    opened = service.open(EMAIL_A, GOOD_PASSWORD)  # Open one synthetic session

    def fail_remove(_directory: Path | None) -> None:
        """Simulate a private-folder failure without deleting test data."""
        raise OperatorCleanupError("synthetic folder cleanup failure")  # The store must retain the session

    monkeypatch.setattr(service, "_remove_directory", fail_remove)  # Fail only the first cleanup attempt
    with pytest.raises(OperatorCleanupError) as failure:  # The browser receives a retry handle
        service.close(opened.token)  # No successful release has occurred
    assert seen == []  # A failed cleanup keeps its browser retention entry
    monkeypatch.setattr(service, "_remove_directory", original_remove)  # Allow the retained cleanup to finish
    assert service.retry_close(failure.value.retry_token) is True  # Retry releases the worker and folder
    assert seen == [hashlib.sha256(opened.token.encode("utf-8")).hexdigest()]  # Now the retention entry is removed


def test_export_directory_resolves_only_for_a_live_session(tmp_path: Path) -> None:
    """The folder is returned for the live token, and nothing is returned after close or for a forgery."""
    service, _store, clients = _scripted_service(tmp_path, _no_reply)
    opened = service.open(EMAIL_A, GOOD_PASSWORD)
    assert service.export_directory(opened.token) == clients[0].export_directory  # The live session's folder
    assert service.export_directory("forged-token") is None  # A forged token resolves to nothing
    assert service.export_directory(None) is None  # A missing token resolves to nothing
    service.close(opened.token)
    assert service.export_directory(opened.token) is None  # A closed session resolves to nothing


def test_close_all_releases_every_session_and_folder(tmp_path: Path) -> None:
    """Application shutdown ends each worker, removes each folder, and resolves nothing afterwards."""
    service, store, clients = _scripted_service(tmp_path, _no_reply)
    first = service.open(EMAIL_A, GOOD_PASSWORD)
    second = service.open(EMAIL_B, GOOD_PASSWORD)
    assert service.close_all() == 2  # Both sessions were ended
    assert all(client.closed and not client.export_directory.exists() for client in clients)  # Every cleanup ran
    assert service.export_directory(first.token) is None and service.export_directory(second.token) is None
    assert store._sessions == {}  # Nothing remains in the store


def test_run_licensing_refuses_unlisted_commands_and_bad_payloads_before_the_worker(tmp_path: Path) -> None:
    """An unlisted command or a non-object payload is refused with no request to the worker."""
    service, _store, clients = _scripted_service(tmp_path, _no_reply)
    opened = service.open(EMAIL_A, GOOD_PASSWORD)
    before = len(clients[0].requests)  # Only the login has been sent
    assert service.run_licensing(opened.token, "delete_everything", {}) == {
        "ok": False,
        "reason": "command_not_allowed",
    }
    assert service.run_licensing(opened.token, "organizations", ["not", "a", "dict"]) == {
        "ok": False,
        "reason": "malformed_request",
    }
    assert service.run_licensing("forged-token", "organizations", {}) == {
        "ok": False,
        "reason": REASON_SESSION_NOT_FOUND,
    }
    assert len(clients[0].requests) == before  # No refusal reached the worker
    service.close(opened.token)


def test_run_licensing_uses_the_command_deadline_and_returns_metadata_only(tmp_path: Path) -> None:
    """A history export runs under its own deadline, and its reply names files without any path."""

    def handler(operation: dict[str, Any], directory: Path) -> dict[str, Any]:
        """Return the metadata that the child writes for one complete export."""
        return {"ok": True, "reason": "history_exported", "files": [{"format": "csv", "filename": "a.csv", "bytes": 9}]}

    service, _store, clients = _scripted_service(tmp_path, handler)
    opened = service.open(EMAIL_A, GOOD_PASSWORD)
    reply = service.run_licensing(opened.token, "history_export", {"selected_ids": [ORG_A], "formats": ["csv"]})
    _operation, deadline = clients[0].requests[-1]
    assert deadline == LICENSING_COMMAND_DEADLINES["history_export"] + COMMAND_GRACE_SECONDS  # Its own deadline
    assert reply["files"] == [{"format": "csv", "filename": "a.csv", "bytes": 9}]  # Metadata only
    assert str(tmp_path) not in json.dumps(reply)  # No absolute path reaches the caller
    service.close(opened.token)


def test_failed_export_removes_only_the_files_it_wrote(tmp_path: Path) -> None:
    """A refused export deletes its own partial file, keeps earlier files, and leaves the session open."""

    def handler(operation: dict[str, Any], directory: Path) -> dict[str, Any]:
        """Write a partial file and refuse the export, as a real failed export would."""
        (directory / "partial.csv").write_text("partial", encoding="utf-8")  # Written during the command
        return {"ok": False, "reason": "export_refused", "status": 400, "error": "Refused."}

    service, _store, clients = _scripted_service(tmp_path, handler)
    opened = service.open(EMAIL_A, GOOD_PASSWORD)
    (clients[0].export_directory / "earlier.csv").write_text("kept", encoding="utf-8")  # From an earlier command
    reply = service.run_licensing(opened.token, "history_export", {"selected_ids": [ORG_A], "formats": ["csv"]})
    assert reply["reason"] == "export_refused"  # The fixed refusal is returned
    assert not (clients[0].export_directory / "partial.csv").exists()  # The partial file is gone
    assert (clients[0].export_directory / "earlier.csv").exists()  # The earlier file is kept
    assert service.export_directory(opened.token) == clients[0].export_directory  # The live session keeps its folder
    assert clients[0].export_directory.is_dir()  # The kept folder still exists on disk
    service.close(opened.token)


def test_worker_timeout_ends_the_worker_and_the_session(tmp_path: Path) -> None:
    """A timed-out command ends the worker, removes the session, and removes its folder."""
    service, store, clients = _scripted_service(
        tmp_path, lambda operation, directory: {"ok": False, "reason": "timeout"}
    )
    opened = service.open(EMAIL_A, GOOD_PASSWORD)
    reply = service.run_licensing(opened.token, "comparison", {"organization_ids": [ORG_A]})
    assert reply == {"ok": False, "reason": "timeout"}  # Only the fixed reason is returned
    assert clients[0].closed is True and not clients[0].export_directory.exists()  # Worker and folder are gone
    assert store._sessions == {} and service.export_directory(opened.token) is None  # The session is removed
