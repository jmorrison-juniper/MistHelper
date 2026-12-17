"""Tests that bind parent-side workers to operator sessions. Mocked HTTP, synthetic operators only.

Each login starts its own worker process. The tests show that operators cannot use each
other's workers, that authorization runs before any organization read, that a failed login,
an expiry, or a close ends the worker, and that no secret reaches a reply or a log line.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from src.mist.access.auth.operator.sessions.operator_sessions import (
    REASON_MSP_EVIDENCE_MISSING,
    REASON_NOT_VERIFIED,
    REASON_ORG_NOT_PERMITTED,
    REASON_SESSION_NOT_FOUND,
    OperatorSessionService,
)
from src.mist.access.auth.operator.sessions.session_store import OperatorSessionStore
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
    sites = [{"id": f"site-{user_id[:4]}", "name": f"name-{user_id[:4]}", "nested": {"secret": RAW_MARKER}}]
    login = [200, {}] if password_ok else [401, {"detail": RAW_MARKER}]  # Password accepted or rejected
    return {"/api/v1/login": login, "/api/v1/self": [200, self_body], f"/api/v1/orgs/{org_id}/sites": [200, sites]}


class SpyClient(WorkerClient):
    """A real worker client that records each operation it is asked to run."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Start with an empty operation log."""
        super().__init__(*args, **kwargs)  # The real client behavior
        self.operations: list[dict[str, Any]] = []  # Every operation sent through request

    def request(self, session_id: str, operation: dict[str, Any]) -> dict[str, Any]:
        """Record the operation, then run it through the real client."""
        self.operations.append(operation)  # Keep the evidence before the call
        return super().request(session_id, operation)  # Real request path


class Harness:
    """Builds a service whose workers run the mocked worker process, one routes file per login email."""

    def __init__(
        self, tmp_path: Path, profiles: dict[str, dict[str, list[Any]]], store: OperatorSessionStore | None = None
    ) -> None:
        """Store the per-email replies and the session store the service uses."""
        self._tmp = tmp_path  # Where each synthetic routes file is written
        self._profiles = profiles  # Synthetic Mist replies keyed by login email
        self.clients: dict[str, SpyClient] = {}  # The worker created for each login email
        self.store = store or OperatorSessionStore()  # Session store shared by the service
        self.service = OperatorSessionService(self.store, self._factory)  # The service under test

    def _factory(self, session_id: str, email: str) -> WorkerClient:
        """Start one mocked worker for one login, and remember it for the assertions."""
        routes_file = self._tmp / f"{session_id}-routes.json"  # Synthetic replies for this worker only
        routes_file.write_text(json.dumps(self._profiles.get(email, {})), encoding="utf-8")  # Written before start
        command = [sys.executable, "-c", CHILD_WORKER_SCRIPT, str(routes_file), "20"]  # Mocked worker
        client = SpyClient(session_id, command=command)  # A real client with a spy on its requests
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


def test_authorization_runs_before_any_worker_request(tmp_path: Path) -> None:
    """A denied or empty organization sends no read to the worker."""
    harness = Harness(tmp_path, _profiles())
    opened = harness.service.open(EMAIL_A, GOOD_PASSWORD)
    worker = harness.clients[EMAIL_A]
    before = len(worker.operations)  # Operations recorded after the login
    assert harness.service.read_org_sites(opened.token, ORG_B)["reason"] == REASON_ORG_NOT_PERMITTED  # Foreign org
    assert harness.service.read_org_sites(opened.token, "")["reason"] == REASON_ORG_NOT_PERMITTED  # Blank org
    assert len(worker.operations) == before  # Neither refusal reached the worker
    harness.service.close(opened.token)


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
    """A rejected password returns a fixed reason, stores no session, and ends the worker."""
    harness = Harness(tmp_path, _profiles(password_ok=False))
    opened = harness.service.open(EMAIL_A, WRONG_PASSWORD)
    assert opened.ok is False and opened.reason == "login_rejected" and opened.token is None  # Fixed reason, no token
    assert len(harness.store._sessions) == 0  # Nothing was stored
    assert harness.clients[EMAIL_A]._process is None  # The worker was ended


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
        """Start with no close recorded."""
        self.closed = False  # True once the service ends the worker

    def request(self, session_id: str, operation: dict[str, Any]) -> dict[str, Any]:
        """Answer a login with a verified reason but no grant or MSP evidence."""
        return {"ok": True, "reason": "authenticated", "identity": {"mist_user_id": USER_A}}  # Incomplete evidence

    def close(self) -> None:
        """Record that the service ended this worker."""
        self.closed = True  # The service must end it when evidence is incomplete


def test_incomplete_identity_evidence_fails_closed() -> None:
    """A login reply without grants or the MSP flag stores nothing and ends the worker."""
    worker = IncompleteWorker()
    service = OperatorSessionService(OperatorSessionStore(), lambda session_id, email: worker)  # type: ignore[arg-type,return-value]
    opened = service.open(EMAIL_A, GOOD_PASSWORD)
    assert opened.ok is False and opened.reason == REASON_NOT_VERIFIED  # Fixed reason
    assert worker.closed is True  # The worker was ended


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
