"""Synthetic tests for the parent-side challenge lifecycle. No test starts a process or contacts Mist.

A scripted client stands in for the worker. The tests show that a challenge keeps its worker and its
slot, that only a verified code hands the worker to a session, that every unconfirmed outcome releases
the worker and its folder, and that the slot count stays bounded.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from src.mist.access.auth.operator.sessions.operator_sessions import (
    REASON_CLEANUP_FAILED,
    REASON_WORKER_LIMIT,
    OperatorChallenge,
    OperatorSessionService,
    PasswordStep,
)
from src.mist.access.auth.operator.sessions.session_store import (
    OPERATOR_SESSIONS_MAX,
    OperatorCleanupError,
    OperatorSessionStore,
)

SYNTHETIC_EMAIL = "op-lifecycle@example.com"  # Synthetic operator login
SYNTHETIC_PASSWORD = "synthetic-lifecycle-password"  # Synthetic password for the scripted worker
SYNTHETIC_CODE = "246810"  # Synthetic second-factor code
SYNTHETIC_CLOUD = "api.mist.com"  # Catalog host passed to every begin step
IDENTITY = {  # Verified identity block that the scripted worker returns on success
    "mist_user_id": "ffffffff-0000-0000-0000-00000000000f",
    "email": SYNTHETIC_EMAIL,
    "org_roles": {"55555555-5555-5555-5555-555555555555": "admin"},
    "msp_operator": True,
}


class ScriptedClient:
    """A worker client double that answers the login and second-factor operations from a script."""

    def __init__(self, session_id: str, export_directory: Path, replies: dict[str, Any]) -> None:
        """Keep the script, the folder the worker owns, and the operations it was asked to run."""
        self.session_id = session_id  # The worker session id, as the real client exposes it
        self.export_directory = export_directory  # The private folder that cleanup must remove
        self._replies = replies  # Operation name to reply, or to an exception to raise
        self.operations: list[dict[str, Any]] = []  # Every operation in order, passwords included for the check
        self.closed = False  # True once the worker was ended

    def request(self, session_id: str, operation: dict[str, Any], timeout_seconds: float | None = None) -> Any:
        """Record the operation, then return or raise the scripted answer for it."""
        self.operations.append(operation)  # Kept for the assertions
        answer = self._replies[operation["op"]]  # The scripted answer for this operation
        if isinstance(answer, BaseException):  # A scripted interrupt or fault
            raise answer
        return dict(answer)

    @property
    def is_closed(self) -> bool:
        """Report whether the worker was ended."""
        return self.closed  # Read by the assertions

    def close(self) -> None:
        """End the scripted worker, as the real client ends its process."""
        self.closed = True  # Recorded for the assertions


class Lifecycle:
    """Builds one service over scripted workers, and keeps every worker for the assertions."""

    def __init__(self, tmp_path: Path, replies: dict[str, Any]) -> None:
        """Store the script and the private export root that the service uses."""
        self._tmp = tmp_path  # Export root for the private folders
        self._replies = replies  # Answers for every worker this lifecycle starts
        self.clients: list[ScriptedClient] = []  # Every worker, in start order
        self.service = OperatorSessionService(OperatorSessionStore(), self._factory, tmp_path)  # Under test

    def _factory(self, session_id: str, email: str, export_directory: Path) -> ScriptedClient:
        """Start one scripted worker for one login and remember it."""
        client = ScriptedClient(session_id, export_directory, self._replies)  # One worker per login
        self.clients.append(client)  # Kept for the assertions
        return client  # The service binds it to a challenge or a session


def _challenge_reply() -> dict[str, Any]:
    """Return the reply that a password step gives when Mist opens a challenge."""
    return {"ok": False, "reason": "mfa_required"}  # The worker keeps its process open


def _begin(lifecycle: Lifecycle) -> PasswordStep:
    """Run the password step with the scripted replies."""
    return lifecycle.service.begin_sign_in(SYNTHETIC_EMAIL, SYNTHETIC_PASSWORD, cloud_host=SYNTHETIC_CLOUD)


def _open_challenge(tmp_path: Path, extra: dict[str, Any] | None = None) -> tuple[Lifecycle, OperatorChallenge]:
    """Start a challenge and return the lifecycle with its open challenge."""
    replies: dict[str, Any] = {
        "login": _challenge_reply(),
        "second_factor": {"ok": False, "reason": "code_not_confirmed"},
    }
    replies.update(extra or {})  # The test chooses the code-step answer
    lifecycle = Lifecycle(tmp_path, replies)  # One scripted worker
    step = _begin(lifecycle)  # The password step opens the challenge
    assert step.challenge is not None and step.opened.reason == "mfa_required"  # A challenge is open
    return lifecycle, step.challenge


def test_a_password_step_that_asks_for_a_code_returns_an_open_challenge(tmp_path: Path) -> None:
    """The worker and its folder stay alive, and the password is posted only in the first step."""
    lifecycle, challenge = _open_challenge(tmp_path)
    assert challenge.client.closed is False  # The worker serves the code step
    assert challenge.client.export_directory.is_dir()  # Its private folder still exists
    assert [operation["op"] for operation in challenge.client.operations] == ["login"]  # Only the password step


def test_a_verified_code_hands_the_worker_to_a_session(tmp_path: Path) -> None:
    """An accepted code returns a session on the same worker, and the code step sends no password."""
    accepted = {"ok": True, "reason": "authenticated", "identity": IDENTITY}  # Verified reply from the worker
    lifecycle, challenge = _open_challenge(tmp_path, {"second_factor": accepted})
    opened = lifecycle.service.complete_sign_in(challenge, SYNTHETIC_CODE)
    assert opened.ok is True and opened.token  # A session exists
    assert lifecycle.service.status(opened.token)["signed_in"] is True  # Resolves as a live session
    code_operation = challenge.client.operations[-1]
    assert code_operation == {"op": "second_factor", "credentials": {"two_factor": SYNTHETIC_CODE}}  # No password
    assert challenge.client.closed is False  # The session owns the worker now


def test_a_confirmed_refusal_keeps_the_challenge_and_its_slot(tmp_path: Path) -> None:
    """code_not_confirmed keeps the worker open until the caller releases the challenge."""
    lifecycle, challenge = _open_challenge(tmp_path)
    opened = lifecycle.service.complete_sign_in(challenge, "000000")
    assert opened.reason == "code_not_confirmed" and opened.ok is False  # Unconfirmed code, challenge still open
    assert challenge.client.closed is False  # The challenge stays open for another code
    lifecycle.service.release_challenge(challenge)  # The caller ends it
    assert challenge.client.closed is True  # Released now


@pytest.mark.parametrize(
    ("worker_reason", "expected"),
    [
        ("worker_unavailable", "worker_unavailable"),
        ("rate_limited", "rate_limited"),
        ("not_verified", "not_verified"),
        ("worker_exited", "worker_unavailable"),  # Unknown to the browser, so it becomes unconfirmed
        ("busy", "worker_unavailable"),  # A worker-level busy is not a browser busy
    ],
)
def test_every_terminal_code_outcome_releases_the_worker_and_folder(
    tmp_path: Path, worker_reason: str, expected: str
) -> None:
    """A terminal code outcome ends the worker and removes its folder. Unknown reasons never reach the browser."""
    lifecycle, challenge = _open_challenge(tmp_path, {"second_factor": {"ok": False, "reason": worker_reason}})
    folder = challenge.client.export_directory
    opened = lifecycle.service.complete_sign_in(challenge, SYNTHETIC_CODE)
    assert opened.reason == expected  # Fixed reason for the browser
    assert challenge.client.closed is True  # The worker ended
    assert not folder.exists()  # The private folder was removed


def test_an_interrupt_during_the_code_step_ends_the_challenge_and_re_raises(tmp_path: Path) -> None:
    """An interrupt releases the worker and the slot, then the caller sees the original error."""
    lifecycle, challenge = _open_challenge(tmp_path, {"second_factor": KeyboardInterrupt()})
    with pytest.raises(KeyboardInterrupt):
        lifecycle.service.complete_sign_in(challenge, SYNTHETIC_CODE)
    assert challenge.client.closed is True  # Stopped even on an interrupt


def test_releasing_a_challenge_twice_is_safe(tmp_path: Path) -> None:
    """A second release does nothing harmful, because every step is idempotent."""
    lifecycle, challenge = _open_challenge(tmp_path)
    lifecycle.service.release_challenge(challenge)
    lifecycle.service.release_challenge(challenge)  # Repeated, as a removed record and a failure both may do
    assert challenge.client.closed is True and not challenge.client.export_directory.exists()


def test_a_failed_folder_removal_is_reported_as_cleanup_failed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """When the folder cannot be removed, the code step reports cleanup_failed and does not claim success."""
    lifecycle, challenge = _open_challenge(tmp_path, {"second_factor": {"ok": False, "reason": "worker_unavailable"}})

    def refuse(_directory: Path | None) -> None:
        """Simulate a folder that cannot be removed."""
        raise OperatorCleanupError("private folder could not be removed")

    monkeypatch.setattr(lifecycle.service, "_remove_directory", refuse)  # The removal step fails
    opened = lifecycle.service.complete_sign_in(challenge, SYNTHETIC_CODE)
    assert opened.reason == REASON_CLEANUP_FAILED and opened.ok is False  # Explicit, with no detail


def test_refused_password_steps_never_exhaust_the_session_slots(tmp_path: Path) -> None:
    """Each refused password step returns its slot, so later logins are not refused for capacity."""
    lifecycle = Lifecycle(tmp_path, {"login": {"ok": False, "reason": "login_rejected"}})
    for _ in range(OPERATOR_SESSIONS_MAX + 2):  # More refusals than slots
        assert _begin(lifecycle).opened.reason == "login_rejected"  # Always a password refusal


def test_open_challenges_are_bounded_by_the_session_slots(tmp_path: Path) -> None:
    """Challenges hold slots, so the eleventh challenge is refused for capacity before any worker starts."""
    lifecycle = Lifecycle(tmp_path, {"login": _challenge_reply()})
    held = [_begin(lifecycle).challenge for _ in range(OPERATOR_SESSIONS_MAX)]  # Fill every slot
    assert all(challenge is not None for challenge in held)  # Each one is an open challenge
    refused = _begin(lifecycle)  # One more
    assert refused.opened.reason == REASON_WORKER_LIMIT and refused.challenge is None  # Refused, no worker
    assert len(lifecycle.clients) == OPERATOR_SESSIONS_MAX  # No eleventh worker was started
    for challenge in held:  # Ending each challenge returns its slot
        lifecycle.service.release_challenge(challenge)
    step = _begin(lifecycle)  # A slot is available again
    assert step.opened.reason == "mfa_required" and step.challenge is not None  # A new worker holds the slot
