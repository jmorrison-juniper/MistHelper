"""Tests for session capacity, failure-path reservations, the busy gate, and explicit cleanup failures.

Each test uses a fake worker, so no process, socket, or Mist call starts. The tests use
synthetic operators and check the reply shapes and the stored state, not only the return values.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from src.mist.access.auth.operator.identity.identity import OperatorIdentity
from src.mist.access.auth.operator.sessions import operator_sessions
from src.mist.access.auth.operator.sessions.operator_sessions import (
    REASON_BUSY,
    REASON_CLEANUP_FAILED,
    REASON_WORKER_LIMIT,
    OperatorSessionService,
)
from src.mist.access.auth.operator.sessions.session_store import (
    OPERATOR_SESSIONS_MAX,
    OperatorCapacityError,
    OperatorCleanupError,
    OperatorSession,
    OperatorSessionStore,
)
from src.mist.access.auth.operator.worker.licensing import LICENSING_COMMAND_DEADLINES

ORG_A = "11111111-1111-1111-1111-111111111111"  # Synthetic organization granted to every synthetic operator
EMAIL = "op-synthetic@example.com"  # Synthetic login email
PASSWORD = "synthetic-password-value"  # Synthetic password, the fake worker never checks it
COMMAND = next(iter(LICENSING_COMMAND_DEADLINES))  # Any command from the fixed table
GOOD_REPLY: dict[str, Any] = {  # A verified login reply with MSP evidence
    "ok": True,
    "identity": {
        "mist_user_id": "op-synthetic-1",
        "email": EMAIL,
        "org_roles": {ORG_A: "admin"},
        "msp_operator": True,
    },
}


class MutableClock:
    """Clock the test advances by hand, so expiry is deterministic."""

    def __init__(self, start: datetime) -> None:
        """Start the clock at the given instant."""
        self.now = start  # Current instant

    def __call__(self) -> datetime:
        """Return the current instant."""
        return self.now  # Read the clock

    def advance(self, delta: timedelta) -> None:
        """Move the clock forward."""
        self.now = self.now + delta  # Step the clock


class FakeWorker:
    """A stand-in worker that records each operation, and can block selected operations on an event."""

    def __init__(
        self,
        session_id: str,
        directory: Path,
        reply: dict[str, Any],
        block_ops: frozenset[str] = frozenset(),
        release: threading.Event | None = None,
    ) -> None:
        """Bind the fake to one session id and one private folder."""
        self.session_id = session_id  # Worker session id, as the real client exposes it
        self.export_directory = directory  # Private folder, as the real client exposes it
        self.calls: list[dict[str, Any]] = []  # Every operation the service sent
        self.closed = False  # True once the service stopped this worker
        self._reply = reply  # Canned login reply
        self._block_ops = block_ops  # Operations that wait on the release event
        self._release = release  # Event that unblocks a waiting operation

    def request(
        self, session_id: str, operation: dict[str, Any], timeout_seconds: float | None = None
    ) -> dict[str, Any]:
        """Record the operation, wait when it is selected, and return the canned reply."""
        if session_id != self.session_id:  # Mirror the real client binding check
            return {"ok": False, "reason": "session_mismatch"}  # Refused like the real client
        self.calls.append(operation)  # Evidence before any wait
        if operation.get("op") in self._block_ops and self._release is not None:  # Hold this operation open
            self._release.wait(5)  # Bounded wait, so a broken test cannot hang
        if operation.get("op") == "login":  # Login returns the canned reply
            return dict(self._reply)  # A copy, so the service cannot change the canned value
        return {"ok": True, "reason": "authenticated", "rows": []}  # A licensing or read reply

    def close(self) -> None:
        """Record the stop, as the real client does."""
        self.closed = True  # The service must stop every worker it started


def _make_service(
    tmp_path: Path,
    reply: dict[str, Any] = GOOD_REPLY,
    store: OperatorSessionStore | None = None,
    block_ops: frozenset[str] = frozenset(),
    release: threading.Event | None = None,
    on_close: Callable[[str], None] | None = None,
) -> tuple[OperatorSessionService, OperatorSessionStore, list[FakeWorker], threading.Lock]:
    """Build a service over fake workers. Return the workers and a lock that guards the list."""
    session_store = store or OperatorSessionStore()  # Real store, fake workers
    workers: list[FakeWorker] = []  # Every worker the factory built
    workers_lock = threading.Lock()  # The factory may run in several threads

    def factory(session_id: str, _email: str, directory: Path) -> FakeWorker:
        """Build one fake worker bound to the given session id and folder."""
        worker = FakeWorker(session_id, directory, reply, block_ops, release)  # One fake per login
        with workers_lock:  # Keep the list consistent under concurrent logins
            workers.append(worker)  # Record for the assertions
        return worker  # The service treats it like a real client

    service = OperatorSessionService(session_store, factory, tmp_path, on_close=on_close)  # Real service
    return service, session_store, workers, workers_lock


def _export_root(tmp_path: Path) -> Path:
    """Return the trusted export root the service uses under the data directory."""
    return (tmp_path / operator_sessions.EXPORT_DIRECTORY_NAME).resolve()  # Same root as the service


def _counter_tokens() -> Callable[[], str]:
    """Return a token factory that yields distinct tokens."""
    counter = iter(range(1, 100_000))  # Sequence of token numbers
    return lambda: f"token-{next(counter)}-secret"  # Distinct value per call


def _identity(user: str) -> OperatorIdentity:
    """Build a verified identity with one organization grant."""
    return OperatorIdentity(mist_user_id=user, email=f"{user}@example.com", org_roles={ORG_A: "admin"})


def test_store_refuses_the_eleventh_reservation_and_frees_one_on_release() -> None:
    """Ten slots are held, the eleventh is refused, and a released slot becomes available again."""
    store = OperatorSessionStore(token_factory=_counter_tokens())  # Deterministic tokens
    held = [store.reserve_slot() for _ in range(OPERATOR_SESSIONS_MAX)]  # Fill every slot
    assert all(slot is not None for slot in held)  # Each of the ten succeeds
    assert store.reserve_slot() is None  # The eleventh is refused explicitly
    store.release_slot(held[0])  # One login ends without a session
    freed = store.reserve_slot()  # Take back the slot that the release freed
    assert (
        freed in store._reservations and store.reserve_slot() is None
    )  # The freed slot is held, and it is the only one


def test_concurrent_reservations_never_exceed_the_limit() -> None:
    """Thirty simultaneous reservations yield exactly ten slots, so concurrent opens cannot overfill."""
    store = OperatorSessionStore(token_factory=_counter_tokens())  # Shared store for all threads
    barrier = threading.Barrier(30)  # Start every thread at the same instant
    results: list[object | None] = []  # Results from every thread
    results_lock = threading.Lock()  # Guards the shared list

    def reserve() -> None:
        """Wait at the barrier, then try to reserve one slot."""
        barrier.wait(5)  # Release all threads together
        slot = store.reserve_slot()  # The race under test
        with results_lock:  # Record without losing an update
            results.append(slot)

    threads = [threading.Thread(target=reserve) for _ in range(30)]  # Thirty concurrent attempts
    for thread in threads:  # Start them
        thread.start()
    for thread in threads:  # Wait for each one
        thread.join(5)
    granted = [slot for slot in results if slot is not None]  # Successful reservations only
    assert len(granted) == OPERATOR_SESSIONS_MAX  # Exactly the limit, never more
    assert len(results) == 30  # Every thread finished


def test_open_session_without_a_slot_refuses_when_full() -> None:
    """A store with no free slot refuses a direct open instead of exceeding the limit."""
    store = OperatorSessionStore(token_factory=_counter_tokens())  # Fresh store
    for index in range(OPERATOR_SESSIONS_MAX):  # Fill every slot with a stored session
        store.open_session(_identity(f"op-{index}"), object())  # Each open takes one slot
    with pytest.raises(OperatorCapacityError):  # The eleventh direct open has no slot
        store.open_session(_identity("op-extra"), object())  # Refused, nothing stored


def test_open_session_rejects_an_unheld_reservation() -> None:
    """A reservation that was released cannot be used to store a session."""
    store = OperatorSessionStore(token_factory=_counter_tokens())  # Fresh store
    slot = store.reserve_slot()  # One held slot
    store.release_slot(slot)  # Released before use
    with pytest.raises(OperatorCapacityError):  # Stale handle is refused
        store.open_session(_identity("op-stale"), object(), slot)  # Nothing stored


def test_login_at_capacity_is_refused_before_any_worker_starts(tmp_path: Path) -> None:
    """A full store refuses a login with the explicit reason, and no worker is built."""
    service, store, workers, _lock = _make_service(tmp_path)  # Real service, fake workers
    for index in range(OPERATOR_SESSIONS_MAX):  # Fill every slot with a stored session
        store.open_session(_identity(f"op-{index}"), object())  # No worker needed for the fill
    opened = service.open(EMAIL, PASSWORD)  # The eleventh login
    assert (opened.ok, opened.reason, opened.token) == (False, REASON_WORKER_LIMIT, None)  # Explicit refusal
    assert workers == []  # No worker and no Mist call started


def test_refused_logins_release_their_slots(tmp_path: Path) -> None:
    """Every refused login frees its slot, so more than ten sequential refusals still succeed."""
    service, store, _workers, _lock = _make_service(tmp_path, reply={"ok": False, "reason": "login_rejected"})
    for _attempt in range(OPERATOR_SESSIONS_MAX + 2):  # More attempts than slots
        opened = service.open(EMAIL, PASSWORD)  # Each one is refused by the fake
        assert opened.reason == "login_rejected"  # Refusal, not a capacity refusal
    assert store._reservations == set()  # No slot leaked on the refusal path


def test_identity_evidence_failure_releases_its_slot(tmp_path: Path) -> None:
    """An incomplete identity reply releases the slot and removes the private folder."""
    service, store, _workers, _lock = _make_service(tmp_path, reply={"ok": True, "identity": {"email": EMAIL}})
    opened = service.open(EMAIL, PASSWORD)  # Identity is incomplete
    assert opened.reason == "not_verified"  # Fail closed
    assert store._reservations == set()  # Slot released
    assert list(_export_root(tmp_path).iterdir()) == []  # Folder removed


def test_worker_start_failure_releases_its_slot_and_folder(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A worker factory that raises releases the slot, removes the folder, and re-raises the original error."""
    store = OperatorSessionStore()  # Real store

    def broken_factory(_session_id: str, _email: str, _directory: Path) -> FakeWorker:
        """Fail the way a missing interpreter would."""
        raise OSError("synthetic-secret-provider-detail")

    service = OperatorSessionService(store, broken_factory, tmp_path)  # Service with a broken factory
    with pytest.raises(OSError, match="synthetic-secret-provider-detail"):
        service.open(EMAIL, PASSWORD)  # One login attempt
    assert store._reservations == set()  # Slot released on the error path
    assert list(_export_root(tmp_path).iterdir()) == []  # Folder removed on the error path
    assert "Operator worker creation failed with OSError" in caplog.text
    assert "synthetic-secret-provider-detail" not in caplog.text


def test_pending_logins_hold_slots_so_an_extra_login_is_refused(tmp_path: Path) -> None:
    """Ten logins in progress hold every slot, so an eleventh is refused while they are pending."""
    release = threading.Event()  # Holds every login open until the test allows it
    service, store, workers, workers_lock = _make_service(tmp_path, block_ops=frozenset({"login"}), release=release)
    outcomes: list[Any] = []  # Results of the ten concurrent logins
    outcomes_lock = threading.Lock()  # Guards the shared list

    def login() -> None:
        """Run one blocked login and keep its result."""
        opened = service.open(EMAIL, PASSWORD)  # Blocks inside the fake worker
        with outcomes_lock:  # Record without losing an update
            outcomes.append(opened)

    threads = [threading.Thread(target=login) for _ in range(OPERATOR_SESSIONS_MAX)]  # Ten pending logins
    for thread in threads:  # Start them all
        thread.start()
    deadline = time.monotonic() + 5  # Bounded wait for all ten workers to start
    while time.monotonic() < deadline:  # Poll until every login is inside its worker
        with workers_lock:  # Read the list safely
            if len(workers) == OPERATOR_SESSIONS_MAX:  # All ten are pending
                break  # Continue to the extra login
        time.sleep(0.01)  # Yield to the login threads
    extra = service.open(EMAIL, PASSWORD)  # The eleventh login while ten are pending
    assert extra.reason == REASON_WORKER_LIMIT  # Refused explicitly
    with workers_lock:  # The eleventh never built a worker
        assert len(workers) == OPERATOR_SESSIONS_MAX
    release.set()  # Let the ten pending logins finish
    for thread in threads:  # Join each one
        thread.join(5)
    assert len(outcomes) == OPERATOR_SESSIONS_MAX  # Every pending login returned
    assert all(item.ok for item in outcomes)  # Each one stored its session
    assert len(store._sessions) == OPERATOR_SESSIONS_MAX  # Exactly the limit is stored
    assert store._reservations == set()  # Every slot converted, none leaked


def test_refused_login_with_a_locked_folder_reports_cleanup_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A refused login whose folder cannot be removed returns the explicit cleanup reason, not the refusal."""
    service, store, _workers, _lock = _make_service(tmp_path, reply={"ok": False, "reason": "login_rejected"})

    def refuse_delete(_path: object) -> None:
        """Simulate a locked file during the refused-login delete."""
        raise OSError("locked")  # Type name only

    monkeypatch.setattr(operator_sessions.shutil, "rmtree", refuse_delete)  # Force the failure
    opened = service.open(EMAIL, PASSWORD)  # Refused login with a locked folder
    assert (opened.ok, opened.reason) == (False, REASON_CLEANUP_FAILED)  # Explicit cleanup failure
    assert store._reservations == set()  # The slot is still released


def test_busy_gate_refuses_a_second_licensing_command_without_waiting(tmp_path: Path) -> None:
    """A second command while one runs gets the fixed busy reply at once, and no worker sees it."""
    release = threading.Event()  # Holds the first command open
    service, _store, workers, workers_lock = _make_service(
        tmp_path, block_ops=frozenset({"licensing"}), release=release
    )
    token = service.open(EMAIL, PASSWORD).token  # One stored session
    first_result: dict[str, Any] = {}  # Result of the held command
    runner = threading.Thread(target=lambda: first_result.update(service.run_licensing(token, COMMAND, {})))
    runner.start()  # The first command waits inside the worker
    deadline = time.monotonic() + 5  # Bounded wait for the first command to reach the worker
    while time.monotonic() < deadline:  # Poll until the worker has the command
        with workers_lock:  # Read the list safely
            if workers and any(call.get("op") == "licensing" for call in workers[0].calls):  # Command is in flight
                break  # Safe to send the second command
        time.sleep(0.01)  # Yield
    started = time.monotonic()  # Measure how long the refusal takes
    second = service.run_licensing(token, COMMAND, {})  # The concurrent command
    assert second == {"ok": False, "reason": REASON_BUSY}  # Fixed busy reply
    assert time.monotonic() - started < 1.0  # Returned at once, did not wait for the first command
    assert len(workers[0].calls) == 2  # Login plus the one licensing command, no busy request sent
    release.set()  # Let the first command finish
    runner.join(5)
    assert first_result.get("ok") is True  # The first command still completed normally


def test_busy_gate_is_released_after_each_command(tmp_path: Path) -> None:
    """The gate is released after a command, so a later command for the same session runs."""
    service, _store, _workers, _lock = _make_service(tmp_path)  # Plain fake workers
    token = service.open(EMAIL, PASSWORD).token  # One stored session
    assert service.run_licensing(token, COMMAND, {}).get("ok") is True  # First command runs
    assert service.run_licensing(token, COMMAND, {}).get("ok") is True  # Second command also runs


def test_busy_gate_also_guards_organization_reads(tmp_path: Path) -> None:
    """A read while the session gate is held is refused with the busy reply, and no worker is asked."""
    service, store, workers, _lock = _make_service(tmp_path)  # Plain fake workers
    token = service.open(EMAIL, PASSWORD).token  # One stored session
    session = store.resolve(token)  # The live session that owns the gate
    assert isinstance(session, OperatorSession) and session.identity.mist_user_id == "op-synthetic-1"  # Stored operator
    assert session.gate.acquire(blocking=False)  # Simulate a command in flight
    try:  # Always release the test's hold
        reply = service.read_org_sites(token, ORG_A)  # Read during the in-flight command
    finally:  # Release the simulated command
        session.gate.release()  # Gate returns to free
    assert reply == {"ok": False, "reason": REASON_BUSY}  # Fixed busy reply
    assert all(operation.get("op") != "read" for operation in workers[0].calls)  # No read reached the worker


def test_close_raises_when_the_private_folder_cannot_be_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A folder that cannot be deleted raises an explicit cleanup error, and the token stops resolving."""
    service, store, workers, _lock = _make_service(tmp_path)  # Plain fake workers
    token = service.open(EMAIL, PASSWORD).token  # One stored session

    def refuse_delete(_path: object) -> None:
        """Simulate a locked file during the folder delete."""
        raise OSError("locked")  # Type name is logged; the message is not returned

    monkeypatch.setattr(operator_sessions.shutil, "rmtree", refuse_delete)  # Force the failure
    with pytest.raises(OperatorCleanupError) as raised:  # The failure is explicit, not success-shaped
        service.close(token)  # Logout path
    assert "private_directory" in str(raised.value)  # The failed step is named
    assert str(tmp_path) not in str(raised.value)  # No path in the message
    assert workers[0].closed is True  # The worker was still stopped
    assert store.resolve(token) is None  # The session is removed even though cleanup failed


def test_failed_close_hook_still_stops_the_worker_and_removes_the_folder(tmp_path: Path) -> None:
    """A failing job hook does not keep the worker or the files alive, and the failure is reported."""

    def broken_hook(_digest: str) -> None:
        """Simulate a job registry that cannot cancel."""
        raise RuntimeError("job registry unavailable")  # Type name is logged only

    service, _store, workers, _lock = _make_service(tmp_path, on_close=broken_hook)  # Hook that fails
    token = service.open(EMAIL, PASSWORD).token  # One stored session
    with pytest.raises(OperatorCleanupError) as raised:  # The hook failure is surfaced
        service.close(token)  # Logout path
    assert "close_hook" in str(raised.value)  # Named step only
    assert workers[0].closed is True  # Worker stopped despite the hook failure
    assert not workers[0].export_directory.exists()  # Folder removed despite the hook failure


def test_expired_session_with_failed_cleanup_still_does_not_resolve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An expired session stops resolving even when its folder cannot be removed. The failure is logged."""
    clock = MutableClock(datetime(2026, 12, 17, 10, 0, tzinfo=UTC))  # Controlled time
    store = OperatorSessionStore(ttl=timedelta(hours=8), clock=clock, token_factory=_counter_tokens())  # Short life
    service, _store, _workers, _lock = _make_service(tmp_path, store=store)  # Real service on this store
    token = service.open(EMAIL, PASSWORD).token  # One stored session
    clock.advance(timedelta(hours=9))  # Past the lifetime

    def refuse_delete(_path: object) -> None:
        """Simulate a locked file during the expiry delete."""
        raise OSError("locked")  # Type name only

    monkeypatch.setattr(operator_sessions.shutil, "rmtree", refuse_delete)  # Force the failure
    assert service.status(token) == {"signed_in": False}  # Expired, so no identity and no crash


def test_status_shape_is_fixed_and_safe(tmp_path: Path) -> None:
    """A signed-in status has exactly four keys, and a signed-out status has only the flag."""
    service, _store, _workers, _lock = _make_service(tmp_path)  # Plain fake workers
    token = service.open(EMAIL, PASSWORD).token  # One stored session
    signed_in = service.status(token)  # Live session
    assert set(signed_in) == {"signed_in", "account_email", "expires_at_utc", "msp_operator"}  # Fixed keys
    assert signed_in["signed_in"] is True and signed_in["account_email"] == EMAIL  # Identity from the verified reply
    assert signed_in["expires_at_utc"].endswith("Z") and signed_in["msp_operator"] is True  # UTC ISO and MSP flag
    assert service.status("unknown-token") == {"signed_in": False}  # Signed-out has no identity fields


def test_remove_directory_refuses_a_folder_outside_the_root(tmp_path: Path) -> None:
    """A folder outside the trusted root is refused with an explicit cleanup error, never silently skipped."""
    service, _store, _workers, _lock = _make_service(tmp_path)  # Service rooted at tmp_path
    outside = tmp_path / "not-under-export-root"  # A folder the service must never delete
    outside.mkdir()  # It exists before the attempt
    with pytest.raises(OperatorCleanupError):  # Explicit refusal
        service._remove_directory(outside)  # pylint: disable=protected-access  # Direct check of the guard
    assert outside.exists()  # Nothing was deleted
