"""Bind one isolated worker to one operator session, and end the worker with that session.

The service opens a worker per login, verifies the identity the worker reports, stores the
session in ``OperatorSessionStore``, and checks organization grants before any read. The
browser holds only the store token. Each reply carries a fixed reason, and no secret
reaches an error or a log line. Only a worker-owned switch review can authorize a campus creation.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
import shutil
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TypeGuard

from src.mist.access.auth.operator.identity.authorization import require_org_access
from src.mist.access.auth.operator.identity.errors import OperatorAccessDenied, OperatorAuthenticationError
from src.mist.access.auth.operator.identity.identity import OperatorIdentity, validated_session_lifetime_seconds
from src.mist.access.auth.operator.login.clouds import OperatorCloudCatalog
from src.mist.access.auth.operator.login.login_policy import PendingSignInStore
from src.mist.access.auth.operator.login.sdk_login import (
    REASON_AUTHENTICATED,
    REASON_CODE_NOT_CONFIRMED,
    REASON_CREDENTIALS_MISSING,
    REASON_LOGIN_REJECTED,
    REASON_MFA_REQUIRED,
    REASON_RATE_LIMITED,
    REASON_WORKER_UNAVAILABLE,
)
from src.mist.access.auth.operator.sessions.session_store import (
    EXPORT_DIRECTORY_NAME,
    OperatorCleanupError,
    OperatorSession,
    OperatorSessionStore,
)
from src.mist.access.auth.operator.worker.campus import CampusChannel
from src.mist.access.auth.operator.worker.licensing import COMMAND_GRACE_SECONDS, LICENSING_COMMAND_DEADLINES
from src.mist.access.auth.operator.worker.worker import MSP_SITE_READ_TIMEOUT_SECONDS
from src.mist.access.auth.operator.worker.worker_client import WorkerClient

logger = logging.getLogger(__name__)  # Module logger, named after this file

REASON_MSP_EVIDENCE_MISSING = "msp_evidence_missing"  # Mist did not report an MSP-scoped privilege
REASON_NOT_VERIFIED = "not_verified"  # The worker reply lacks the identity fields the portal needs
REASON_SESSION_NOT_FOUND = "session_not_found"  # The token is unknown, expired, or closed
REASON_ORG_NOT_PERMITTED = "org_not_permitted"  # The verified grants do not include the organization
REASON_CLOUD_REJECTED = "cloud_rejected"  # The selected cloud host is not in the installed mistapi catalog
REASON_WORKER_LIMIT = "worker_limit_exceeded"  # All ten session slots are held by sessions or logins in progress
REASON_CLEANUP_FAILED = "cleanup_failed"  # A private folder or worker could not be released, and the reply says so
REASON_BUSY = "busy"  # Another command for this session is running, so this one is refused without waiting
REASON_TIMEOUT = "timeout"  # The worker missed its deadline, and the worker was ended
KNOWN_CODE_REASONS = frozenset(
    {
        REASON_CODE_NOT_CONFIRMED,
        REASON_RATE_LIMITED,
        REASON_NOT_VERIFIED,
        REASON_TIMEOUT,
        REASON_MSP_EVIDENCE_MISSING,
        REASON_WORKER_UNAVAILABLE,
    }
)  # Fixed reasons a second-factor step may return to the browser
WORKER_FAILURE_REASONS = frozenset({"timeout", "worker_exited", "reply_too_large", "malformed_reply", "start_failed"})
KNOWN_STEP_ONE_REASONS = (
    frozenset(
        {
            REASON_CREDENTIALS_MISSING,
            REASON_LOGIN_REJECTED,
            REASON_NOT_VERIFIED,
            REASON_RATE_LIMITED,
            REASON_WORKER_UNAVAILABLE,
        }
    )
    | WORKER_FAILURE_REASONS
)  # Fixed refusal reasons a password step may return to the browser


@dataclass(frozen=True)
class OpenedSession:
    """Result of one login attempt. The token is set only on success."""

    ok: bool  # True only when a session was created
    reason: str  # Fixed reason code, or the authenticated code
    token: str | None = None  # Browser token for the store, present only on success
    ttl_seconds: int | None = None  # Effective lifetime of the new session, set only on success
    retry_token: str | None = None  # Browser-bound handle of a kept worker release, set only on a failed result


@dataclass(frozen=True)
class OperatorChallenge:
    """An open second-factor challenge: its isolated worker and the slot that the worker holds."""

    client: WorkerClient  # The worker whose SDK session holds the challenge cookies
    reservation: object  # The session slot held for this challenge until it ends


@dataclass(frozen=True)
class PasswordStep:
    """Result of one password step. A challenge is set only when Mist asked for a second factor."""

    opened: OpenedSession  # Authenticated session, or the fixed refusal reason
    challenge: OperatorChallenge | None = None  # Open challenge that the code step must finish
    retry_token: str | None = None  # Browser-bound handle of a failed worker release, never a session


def _handle_digest(handle: str) -> str:
    """Return the table key of a retry handle, so the raw handle is never stored."""
    return hashlib.sha256(handle.encode("utf-8")).hexdigest()  # One-way key, fixed length


def _refused(reason: str) -> dict[str, Any]:
    """Return a refusal that carries only a fixed reason code."""
    return {"ok": False, "reason": reason}  # No worker text is included


def _allowed_reason(reason: object, allowed: frozenset[str], fallback: str) -> str:
    """Return the fixed constant that equals the reason, or the fallback. Worker text is never returned."""
    for known in allowed:  # Each candidate is a fixed constant from the allowlist
        if reason == known:  # Exact match only, so no prefix or longer text is accepted
            return known  # The module constant, never the value the worker sent
    return fallback  # Any other text becomes the fixed fallback


_REFUSAL_LOG_LABELS = (  # Literal labels for every fixed refusal reason, so no worker value reaches a log
    "credentials_missing",
    "login_rejected",
    "not_verified",
    "rate_limited",
    "worker_unavailable",
    "timeout",
    "worker_exited",
    "reply_too_large",
    "malformed_reply",
    "start_failed",
    "msp_evidence_missing",
)


def _refusal_log_label(reason: str) -> str:
    """Return the literal log label for a fixed refusal reason. Any other value becomes ``unknown``."""
    for label in _REFUSAL_LOG_LABELS:  # Each entry is a literal, so the log never receives the reason value
        if reason == label:  # Exact match only, so no longer or different text is accepted
            return label  # The literal table entry
    return "unknown"  # Any other value fails closed to one literal label


def _step_one_reason(reason: object) -> str:
    """Return a fixed refusal reason for the first sign-in step. Unknown worker text becomes not_verified."""
    return _allowed_reason(reason, KNOWN_STEP_ONE_REASONS, REASON_NOT_VERIFIED)  # Fail closed on unknown text


def _code_step_reason(reason: object) -> str:
    """Return a fixed reason for a second-factor step. Unknown worker text becomes worker_unavailable."""
    return _allowed_reason(reason, KNOWN_CODE_REASONS, REASON_WORKER_UNAVAILABLE)  # Unknown text is never shown


def _file_names(directory: Path | None) -> set[str]:
    """Return the names of the regular files in a session folder, or an empty set when it is absent."""
    if directory is None or not directory.is_dir():  # No folder means no files
        return set()  # Nothing to compare
    return {entry.name for entry in directory.iterdir() if entry.is_file() and not entry.is_symlink()}  # Real files


def _remove_new_files(directory: Path, before: set[str]) -> None:
    """Delete the regular files that a failed export wrote, and keep every earlier file."""
    for name in _file_names(directory) - before:  # Only names that appeared during this command
        (directory / name).unlink(missing_ok=True)  # Remove the partial file
        logger.info("Removed a partial export file from a failed command")  # Name not logged


def _identity_from_reply(reply: dict[str, Any]) -> OperatorIdentity | None:
    """Build the identity from a worker login reply, or return None when a field is missing or malformed."""
    data = reply.get("identity")  # The identity block the worker verified
    if not isinstance(data, dict):  # No identity block means no evidence
        return None  # Fail closed
    verified = _verified_fields(data)  # Required text, grants, and MSP flag, checked together
    if verified is None:  # A required field is missing or has the wrong type
        return None  # Fail closed
    user_id, email, org_roles, msp = verified  # Checked values only from here on
    lifetime = _lifetime_from_reply(data)  # Optional profile lifetime, checked when present
    if lifetime is False:  # A present but malformed lifetime refuses the login explicitly
        return None  # Fail closed, no value is logged
    return OperatorIdentity(
        mist_user_id=user_id,
        email=email,
        org_roles=org_roles,
        msp_operator=msp,
        session_lifetime_seconds=lifetime,
    )


def _verified_fields(data: dict[str, Any]) -> tuple[str, str, dict[str, str], bool] | None:
    """Return the id, email, org grants, and MSP flag when each has the required type, or None."""
    user_id, email = data.get("mist_user_id"), data.get("email")  # Required text fields
    org_roles, msp = data.get("org_roles"), data.get("msp_operator")  # Required grant and MSP fields
    if not (_is_non_empty_text(user_id) and _is_non_empty_text(email)):  # Ids and email must be text
        return None  # Fail closed
    if not (isinstance(org_roles, dict) and isinstance(msp, bool)):  # Grants must be a map and MSP a flag
        return None  # Fail closed
    if not all(isinstance(org, str) and isinstance(role, str) for org, role in org_roles.items()):  # Text pairs only
        return None  # Fail closed
    return user_id, email, dict(org_roles), msp  # Typed copy of the verified grants


def _is_non_empty_text(value: object) -> TypeGuard[str]:
    """Return True for a string with at least one character."""
    return isinstance(value, str) and bool(value)  # Empty text is not an identity


def _lifetime_from_reply(data: dict[str, Any]) -> int | None | bool:
    """Return the verified lifetime in seconds, None when absent, or False when present and malformed."""
    if "session_lifetime_seconds" not in data:  # Absent keeps the configured TTL
        return None  # No profile cap for this session
    try:  # Range and type check on the worker value
        return validated_session_lifetime_seconds(data["session_lifetime_seconds"])  # Verified seconds
    except OperatorAuthenticationError:  # Out of range, bool, text, or null
        return False  # Sentinel for a present, malformed value


@dataclass
class _UnboundRemnant:
    """What is left of an unbound worker whose release failed. It is kept until a retry finishes it."""

    client: WorkerClient | None  # Worker still to stop, or None once it is stopped or never existed
    directory: Path | None  # Private folder still to delete, or None when none was created
    handle_digest: str | None = None  # Key of the browser handle that retries this remnant, once issued
    reservation: object | None = None  # Slot of the challenge that owned this worker, so a repeat release is refused


class OperatorSessionService:
    """Create, read through, and end operator sessions, each backed by its own worker."""

    def __init__(
        self,
        store: OperatorSessionStore,
        worker_factory: Callable[[str, str, Path], WorkerClient],
        data_directory: Path,
        on_close: Callable[[str], None] | None = None,
        on_session_closed: Callable[[str], None] | None = None,
    ) -> None:
        """Bind the service to a store, a worker factory, the trusted data directory, and an optional close hook.

        The factory receives the worker session id, the email, and the private export directory.
        The close hook receives the 64-character session digest, so the job registry can cancel that owner's jobs.
        The closed hook receives that digest only after the worker and its private folder are released.
        """
        self._store = store  # Holds the operator sessions and their workers
        self._worker_factory = worker_factory  # Builds one worker for one login
        self._export_root = Path(data_directory).resolve() / EXPORT_DIRECTORY_NAME  # Trusted root of private exports
        self._on_close = on_close  # Owner hook invoked first on every session removal
        self._on_session_closed = on_session_closed  # Retention hook invoked only after successful cleanup
        self._store.set_release(self._release_session)  # Every removal path runs the owner cleanup
        self._pending: PendingSignInStore | None = None  # Set by register_pending, purged by each expiry sweep
        self._unbound: dict[int, _UnboundRemnant] = {}  # Failed unbound releases, kept until a retry finishes them
        self._unbound_handles: dict[str, int] = {}  # Digest of each browser handle, mapped to its remnant key
        self._unbound_busy: set[int] = set()  # Remnants that one caller is retrying right now
        self._unbound_seq = 0  # Key for each retained remnant
        self._unbound_lock = threading.Lock()  # Guards the retained remnants across request threads

    @property
    def session_ttl_seconds(self) -> int:
        """Return the store lifetime in whole seconds, the value the browser cookie must match."""
        return int(self._store.ttl.total_seconds())  # Same absolute lifetime the store enforces

    def open(
        self,
        email: str,
        password: str,
        two_factor: str | None = None,
        cloud_host: str | None = None,
    ) -> OpenedSession:
        """Log in one operator in one call. A second factor is answered only when ``two_factor`` is given.

        Without a code, a second-factor challenge is released, and the reply says so. With a code, the same
        challenge is finished by ``complete_sign_in``. An unconfirmed code releases it, because a one-shot call
        has no browser to retry it. A release that still fails returns ``retry_token``.
        """
        step = self.begin_sign_in(email, password, cloud_host)  # One password step
        if step.retry_token is not None:  # A failed worker release must not escape this one-shot method
            if not self.retry_unbound(step.retry_token):  # One immediate retry, with the token kept if it fails
                return OpenedSession(False, REASON_CLEANUP_FAILED, retry_token=step.retry_token)
            return OpenedSession(False, REASON_WORKER_UNAVAILABLE)  # Cleanup ended, but the worker request failed
        if step.challenge is not None and two_factor is not None:  # The caller answers this challenge in this call
            return self._finish_one_shot(step.challenge, two_factor)  # Same worker, and no password is sent again
        if step.challenge is not None:  # Mist asked for a code, and this call carries none
            try:  # The open worker is ended and its folder removed
                self.release_challenge(step.challenge)  # Raises when the release stays open
            except OperatorCleanupError as error:  # The kept release keeps its handle
                return OpenedSession(False, REASON_CLEANUP_FAILED, retry_token=error.retry_token)  # Never a session
            return OpenedSession(False, REASON_MFA_REQUIRED)  # Fixed reason, no worker is kept
        return step.opened  # Authenticated or refused, already released

    def _finish_one_shot(self, challenge: OperatorChallenge, two_factor: str) -> OpenedSession:
        """Answer the challenge of a one-shot login, and end it when the code is not confirmed."""
        opened = self.complete_sign_in(challenge, two_factor)  # The same worker answers the code, with no password
        if opened.ok or opened.retry_token is not None or opened.reason != REASON_CODE_NOT_CONFIRMED:
            return opened  # Verified, kept under a handle, or already ended by the service
        try:  # The open challenge has no browser that could retry it, so this call ends it
            self.release_challenge(challenge)  # Raises when the release stays open
        except OperatorCleanupError as error:  # The kept release keeps its handle
            return OpenedSession(False, REASON_CLEANUP_FAILED, retry_token=error.retry_token)  # Never a session
        return opened  # The code was not confirmed, and the worker and its slot are released

    def begin_sign_in(self, email: str, password: str, cloud_host: str | None = None) -> PasswordStep:
        """Run the password step. Keep the worker open when Mist asks for a second factor.

        The returned challenge holds one reserved slot. The caller must finish it with ``complete_sign_in``
        or end it with ``release_challenge``. A failed worker release returns a typed cleanup failure with a
        ``retry_token``. That token never authenticates, and ``retry_unbound`` finishes the release.
        """
        if cloud_host is not None and not OperatorCloudCatalog.accepts(cloud_host):  # Only catalog hosts run
            logger.info("Operator login refused: selected cloud is not in the catalog")  # Log the refusal only
            return PasswordStep(OpenedSession(False, REASON_CLOUD_REJECTED))  # Nothing is started
        self._retry_unbound()  # Earlier failed worker releases get one more try, so their slots can come back
        reservation = self._store.reserve_slot()  # Hold a slot before any worker or Mist call starts
        if reservation is None:  # Every slot is taken, so nothing starts
            logger.info("Operator login refused: session capacity reached")  # Log the refusal only
            return PasswordStep(OpenedSession(False, REASON_WORKER_LIMIT))  # Explicit, fixed reason
        keep_slot = False  # The slot stays held only while a challenge owns it
        try:  # The slot is released on every path that does not keep it
            step, keep_slot = self._begin_reserved(reservation, email, password, cloud_host)  # One password step
            return step  # The caller owns the result
        finally:  # Runs after success, refusal, and error alike
            if not keep_slot:  # A stored session already consumed its slot, so this is a no-op then
                self._store.release_slot(reservation)  # Return the slot when no challenge needs it

    def _begin_reserved(
        self,
        reservation: object,
        email: str,
        password: str,
        cloud_host: str | None,
    ) -> tuple[PasswordStep, bool]:
        """Start one worker under a held slot and run the password step. Return the step and the slot state."""
        session_id = secrets.token_urlsafe(16)  # Random worker session id, unrelated to the browser token
        directory = self._create_private_directory(session_id)  # Private export folder for this login only
        started = self._start_worker(session_id, email, directory, reservation)  # One worker, or its typed failure
        if isinstance(started, PasswordStep):  # The start failed, and the folder is kept or removed
            return started, False  # The slot is released by the caller unless a handle keeps it
        credentials: dict[str, Any] = {"email": email, "password": password}  # Credentials for the worker only
        if cloud_host is not None:  # The worker initializes the SDK for this catalog host
            credentials["cloud_host"] = cloud_host  # Host only, no secret
        replied = self._ask_password(started, session_id, credentials, reservation)  # The password step
        if isinstance(replied, PasswordStep):  # The request failed, and the worker is kept or stopped
            return replied, False  # The slot is released by the caller unless a handle keeps it
        return self._step_from_reply(started, replied, reservation)  # Challenge, refusal, or verified session

    def _start_worker(
        self,
        session_id: str,
        email: str,
        directory: Path,
        reservation: object,
    ) -> WorkerClient | PasswordStep:
        """Create the worker for one login. Return a typed failure when the start fails and a folder is kept."""
        try:  # A failed worker start must not leave its folder behind
            return self._worker_factory(session_id, email, directory)  # One worker for this login only
        except Exception as error:  # A kept folder is returned as a handle, not lost in the exception
            logger.error("Operator worker creation failed with %s", type(error).__name__)
            handle = self._remove_after_failure(directory, reservation)  # Handle only when the folder is kept
            if handle is None:  # Nothing is left to release, so the original error keeps its meaning
                raise  # The caller sees the original error
            return self._cleanup_step(handle)  # Typed failure with a browser-bound handle, slot kept
        except BaseException as error:  # Interrupts still release the folder, and the original error is re-raised
            logger.error("Operator worker creation was interrupted by %s", type(error).__name__)  # Type only
            self._remove_after_failure(directory, reservation)  # Kept for a retry if the folder cannot be removed
            raise  # The caller sees the interrupt

    def _ask_password(
        self,
        client: WorkerClient,
        session_id: str,
        credentials: dict[str, Any],
        reservation: object,
    ) -> dict[str, Any] | PasswordStep:
        """Send the password step to the worker. Return its reply, or a typed failure when the worker is kept."""
        try:  # The worker is ended on every error path
            return client.request(session_id, {"op": "login", "credentials": credentials})  # The password step
        except Exception as error:  # A kept worker is returned as a handle, not lost in the exception
            logger.error("Operator worker sign-in failed with %s", type(error).__name__)
            handle = self._discard_after_failure(
                client, reservation
            )  # Stop the worker and remove its folder, or keep both
            if handle is None:  # Nothing is left to release, so the original error keeps its meaning
                raise  # The caller sees the original error
            return self._cleanup_step(handle)  # Typed failure with a browser-bound handle, slot kept
        except BaseException as error:  # Interrupts still stop the unbound worker, and the original error is re-raised
            logger.error("Operator worker sign-in was interrupted by %s", type(error).__name__)  # Type only
            self._discard_after_failure(client, reservation)  # Stop the worker and remove its folder, or keep both
            raise  # The caller sees the interrupt

    def _step_from_reply(
        self,
        client: WorkerClient,
        reply: dict[str, Any],
        reservation: object,
    ) -> tuple[PasswordStep, bool]:
        """Turn one password reply into a challenge, a refusal, or a verified session, and report the slot state."""
        if reply.get("ok") is not True and reply.get("reason") == REASON_MFA_REQUIRED:  # Challenge is open
            logger.info("Operator sign-in is waiting for a second-factor code")  # Event only
            challenge = OperatorChallenge(client, reservation)  # The worker and the slot now belong to the challenge
            return PasswordStep(OpenedSession(False, REASON_MFA_REQUIRED), challenge), True  # Slot kept
        if reply.get("ok") is not True:  # Mist or the worker refused the login
            refused = self._refuse_unbound(client, _step_one_reason(reply.get("reason")), reservation)
            return refused, False  # The slot is released by the caller unless a handle keeps it
        return self._store_verified_session(client, reply, reservation), False  # Bind the worker

    def _cleanup_step(self, handle: str) -> PasswordStep:
        """Return the typed cleanup failure for a kept worker. It carries no session and no challenge."""
        return PasswordStep(OpenedSession(False, REASON_CLEANUP_FAILED), retry_token=handle)  # Handle only

    def complete_sign_in(self, challenge: OperatorChallenge, code: str) -> OpenedSession:
        """Finish an open challenge with one code, on the same worker and without the password.

        A confirmed refusal keeps the challenge open. A verified code hands its worker to the caller
        as a session. Any other outcome ends the challenge. The caller removes the pending record with
        ``take`` on success, and with ``discard`` on a refusal that keeps no challenge.
        """
        client = challenge.client  # The worker that holds the challenge cookies
        try:  # An interrupt must still end the challenge
            reply = client.request(
                client.session_id, {"op": "second_factor", "credentials": {"two_factor": code}}
            )  # One code, no password
        except BaseException as error:  # Interrupts must also stop the worker
            logger.error("Operator second-factor check failed with %s", type(error).__name__)  # Type only
            self._end_challenge_quietly(challenge)  # Stop the worker and remove its folder
            raise  # The caller sees the original error
        if reply.get("ok") is True:  # Mist and the identity check accepted the code
            step = self._store_verified_session(client, reply, challenge.reservation)  # The worker takes over
            self._store.release_slot(challenge.reservation)  # No-op once the session consumed the slot
            if step.retry_token is not None:  # The bind failed, and its worker release is kept under a handle
                return OpenedSession(False, REASON_CLEANUP_FAILED, retry_token=step.retry_token)  # Never a session
            return step.opened  # Session or refusal from the identity check
        reason = _code_step_reason(reply.get("reason"))  # Only known fixed reasons reach the browser
        logger.info("Operator second-factor check failed with reason %s", reason)  # Reason only
        if reason == REASON_CODE_NOT_CONFIRMED:  # An unconfirmed code keeps the worker and the slot
            return OpenedSession(False, reason)  # The caller may send another code
        try:  # Every other outcome ends the challenge
            handle = self._end_challenge(challenge)  # Stop the worker, remove the folder, return or keep the slot
        except OperatorCleanupError:  # A repeated end of a kept challenge, reported without detail
            return OpenedSession(False, REASON_CLEANUP_FAILED)  # Explicit cleanup failure
        if handle is not None:  # The release stays open, so its slot stays counted under the handle
            return OpenedSession(False, REASON_CLEANUP_FAILED, retry_token=handle)  # Handle only, never a session
        return OpenedSession(False, reason)  # Fixed reason only

    def _end_challenge(self, challenge: OperatorChallenge) -> str | None:
        """Stop the challenge worker and remove its folder. Return a retry handle when the release stays open.

        A failed release keeps the challenge slot counted, so the slot is not freed while its worker runs.
        Raises OperatorCleanupError when this challenge already has a kept release.
        """
        with self._unbound_lock:  # Read the kept remnants under the lock
            if any(remnant.reservation is challenge.reservation for remnant in self._unbound.values()):  # Already kept
                raise OperatorCleanupError("operator challenge release is already kept for a retry")  # No handle
        remnant = _UnboundRemnant(
            challenge.client, challenge.client.export_directory, reservation=challenge.reservation
        )  # The worker and folder still owned by this challenge
        try:  # An interrupt must still return the slot, as it did before retention
            handle = self._end_unbound(remnant, challenge.reservation)  # Kept when the release fails
        except BaseException as error:  # Interrupts and unexpected errors free the slot, and the error is re-raised
            logger.error("Operator challenge release was interrupted by %s", type(error).__name__)  # Type only
            self._store.release_slot(challenge.reservation)  # Idempotent, so a repeated call is harmless
            raise  # The caller sees the original error
        if handle is None:  # Worker stopped and folder removed, so the slot is free again
            self._store.release_slot(challenge.reservation)  # Idempotent, so a repeated call is harmless
        return handle  # None when released, else the handle that keeps the slot counted

    def _end_challenge_quietly(self, challenge: OperatorChallenge) -> None:
        """End a challenge after an unexpected error, and log, but never hide, a cleanup failure."""
        try:  # Best effort before the original error is re-raised by the caller
            handle = self._end_challenge(challenge)  # Same release as a normal end
        except OperatorCleanupError:  # The owner was already logged, so only the fact is recorded
            logger.error("Cleanup after an operator second-factor error failed")  # No detail
            return  # Nothing else to do before the original error is re-raised
        if handle is not None:  # Kept for a sweep, since the caller re-raises the original error
            logger.error("Cleanup after an operator second-factor error is kept for a retry")  # Fact only

    def release_challenge(self, challenge: OperatorChallenge) -> None:
        """End an open challenge: stop its worker, remove its folder, and return its slot. Safe to call twice.

        Raises OperatorCleanupError with ``retry_token`` when the release stays open and its slot stays counted.
        """
        logger.info("Releasing an open operator sign-in challenge")  # Event only
        handle = self._end_challenge(challenge)  # Same release as every other end
        if handle is not None:  # The folder or worker could not be released
            logger.error("Operator challenge release failed and is kept for a retry")  # No detail
            raise OperatorCleanupError("operator challenge release is kept for a retry", retry_token=handle)

    def register_pending(self, pending: PendingSignInStore) -> None:
        """Bind the pending store, so its removed challenges are released and its expiry joins the sweep."""
        pending.set_release(
            self._release_pending_challenge
        )  # Every removed record ends its worker through this service
        self._pending = pending  # Expiry sweeps also purge the pending records

    def _release_pending_challenge(self, challenge: object) -> None:
        """Release one challenge handed over by the pending store. Any other object is refused."""
        if not isinstance(challenge, OperatorChallenge):  # Only a real challenge owns a worker and a slot
            raise TypeError("pending record holds no operator challenge")  # The store logs the type only
        self.release_challenge(challenge)  # Same release as every other end

    def _create_private_directory(self, session_id: str) -> Path:
        """Create the export folder for one worker session under the trusted root."""
        self._export_root.mkdir(parents=True, exist_ok=True)  # Root holds one folder for each live session
        directory = self._export_root / session_id  # Named after the random worker id, never the token
        directory.mkdir(exist_ok=False)  # A fresh folder, so no earlier file can be reused
        logger.debug("Created a private export folder for one operator session")  # No name or path in the log
        return directory

    def _refuse_unbound(self, client: WorkerClient, reason: str, reservation: object) -> PasswordStep:
        """End an unbound worker and return the refusal. A failed release keeps a handle, and the reply says so."""
        handle = self._end_unbound(_UnboundRemnant(client, client.export_directory), reservation)  # Kept when it fails
        if handle is not None:  # The worker is still open, so the browser receives the handle
            logger.error("Operator login refused, and its worker could not be released, so it is kept for a retry")
            return self._cleanup_step(handle)  # Explicit cleanup failure with a handle, no detail
        logger.info("Operator login refused: reason %s", _refusal_log_label(reason))  # Fixed label only
        return PasswordStep(OpenedSession(False, reason))  # Fixed reason

    def _discard_after_failure(self, client: WorkerClient, reservation: object) -> str | None:
        """Stop an unbound worker after an unexpected error. Return a handle when the release stays open."""
        return self._end_unbound(_UnboundRemnant(client, client.export_directory), reservation)  # Outcome logged inside

    def _remove_after_failure(self, directory: Path, reservation: object) -> str | None:
        """Remove a folder after a failed worker start. Return a handle when the removal stays open."""
        return self._end_unbound(_UnboundRemnant(None, directory), reservation)  # Outcome logged inside

    def _end_unbound(self, remnant: _UnboundRemnant, reservation: object) -> str | None:
        """Stop what is left of an unbound worker and delete its folder. Return None when both are gone.

        A failure keeps the remnant and its slot, and returns the browser handle that retries it. Nothing is dropped.
        """
        try:  # Stop, then delete, and any failure keeps the remnant
            self._finish_remnant(remnant)  # Stop the worker first, then delete the folder
        except Exception as error:  # pylint: disable=broad-exception-caught  # Kept for a retry, never dropped
            logger.error("Operator unbound worker cleanup failed with %s", type(error).__name__)  # Type only
            return self._retain_unbound(remnant, reservation)  # The slot stays counted, and the handle is returned
        return None  # Stopped and removed

    def _finish_remnant(self, remnant: _UnboundRemnant) -> None:
        """Stop the remaining worker, then delete the remaining folder. A stopped worker is never stopped twice."""
        if remnant.client is not None:  # A worker still runs, so stop it first
            remnant.client.close()  # Raises when the worker cannot be stopped
            remnant.client = None  # Stopped, so a retry does not stop it again
        self._remove_directory(remnant.directory)  # Then delete the folder, when one is left

    def _retain_unbound(self, remnant: _UnboundRemnant, reservation: object) -> str:
        """Keep a failed remnant under its slot and return a random handle for its browser.

        The reservation becomes one retained slot, so it stays counted. Each handle maps to one remnant only.
        """
        handle = secrets.token_urlsafe(32)  # Random, unrelated to the session token and never stored raw
        remnant.handle_digest = _handle_digest(handle)  # Only the digest is kept in the table
        self._store.retain_slot(reservation)  # A later release of this reservation now does nothing
        with self._unbound_lock:  # Register under the lock
            self._unbound_seq += 1  # A new key for this remnant
            self._unbound[self._unbound_seq] = remnant  # Kept until a retry finishes it
            self._unbound_handles[remnant.handle_digest] = self._unbound_seq  # The browser handle finds it
        logger.error("Operator unbound worker is kept for a retry, and its slot stays taken")  # Fact only
        return handle  # The browser holds this handle for its retry

    def retry_unbound(self, handle: str | None) -> bool:
        """Finish the unbound release kept under this browser handle. Return True when none is left under it."""
        if not handle:  # No handle means nothing is kept for this browser
            return True  # Nothing to retry
        digest = _handle_digest(handle)  # The table holds the digest, never the raw handle
        with self._unbound_lock:  # Claim the remnant for this caller only
            key = self._unbound_handles.get(digest)  # Remnant key for this handle, if any
            if key is None:  # Unknown or already finished
                return True  # Nothing is left under this handle
            if key in self._unbound_busy:  # Another caller is releasing it right now
                return False  # Still open, so the browser keeps the handle
            self._unbound_busy.add(key)  # Claimed for this caller
            remnant = self._unbound[key]  # The remnant that the handle names
        return self._finish_claimed(key, remnant)  # Release outside the lock

    def _finish_claimed(self, key: int, remnant: _UnboundRemnant) -> bool:
        """Finish one claimed remnant. Return True when it is gone, and False when it stays counted."""
        try:  # Finish what is left of this remnant
            self._finish_remnant(remnant)  # Stop and delete, as the first attempt did
        except Exception as error:  # pylint: disable=broad-exception-caught  # Stays retained and counted
            logger.error("Retained operator worker cleanup failed again with %s", type(error).__name__)
            with self._unbound_lock:  # Release the claim, the remnant stays
                self._unbound_busy.discard(key)  # Another retry may claim it later
            return False  # Still open, so the caller must not report it finished
        with self._unbound_lock:  # Finished, so the remnant leaves both tables
            self._forget_remnant_locked(key, remnant)  # Removed under the lock
            self._unbound_busy.discard(key)  # The claim is over
        self._store.free_retained_slot()  # Its slot is free again
        logger.info("Retained operator worker cleanup finished")  # Event only
        return True

    def _forget_remnant_locked(self, key: int, remnant: _UnboundRemnant) -> None:
        """Remove one remnant and its handle from the tables. The caller holds the lock."""
        self._unbound.pop(key, None)  # The remnant leaves the table
        if remnant.handle_digest is not None:  # A remnant with a handle also leaves the handle table
            self._unbound_handles.pop(remnant.handle_digest, None)  # The handle no longer resolves

    def _retry_unbound(self) -> bool:
        """Retry each retained remnant once. Return True when none is left. Each remnant has one caller at a time."""
        with self._unbound_lock:  # Claim the remnants that nobody else is retrying
            claimable = [(key, remnant) for key, remnant in self._unbound.items() if key not in self._unbound_busy]
            self._unbound_busy.update(key for key, _remnant in claimable)  # Claimed for this caller
        for key, remnant in claimable:  # Each claimed remnant, outside the lock
            self._finish_claimed(key, remnant)  # Same release as a browser retry
        with self._unbound_lock:  # Read the table once more
            return not self._unbound  # True only when nothing is left

    def _remove_directory(self, directory: Path | None) -> None:
        """Delete one private folder under the trusted root. Raise OperatorCleanupError when it cannot."""
        if directory is None:  # No folder was created for this client
            return  # Nothing to delete
        target = directory.resolve()  # Follow links before the containment check
        if target.parent != self._export_root:  # Only folders under the trusted root are removed
            logger.error("Refused to delete a folder outside the operator export root")  # Log the fact only
            raise OperatorCleanupError("private folder is outside the export root")  # Explicit, never silent
        if not target.exists():  # A folder that is already gone needs no removal
            return  # Nothing left to delete
        try:  # Remove the folder and every generated export in it
            shutil.rmtree(target)  # No ignore_errors, so a failed delete stays visible
        except OSError as error:  # A file is locked, read-only, or missing mid-delete
            logger.error("Private operator export folder could not be removed: %s", type(error).__name__)  # Type only
            raise OperatorCleanupError("private folder could not be removed") from error  # Explicit failure
        logger.info("Removed a private operator export folder")  # Log the fact only

    def _release_session(self, digest: str, session: OperatorSession) -> None:
        """Run the owner cleanup for one removed session: hook, worker stop, then folder removal.

        Every step runs even after an earlier failure. One ``OperatorCleanupError`` names the failed steps.
        """
        failed_steps: list[str] = []  # Names only, never a path or a message from a worker
        if self._on_close is not None:  # The job registry cancels this owner's jobs first
            try:  # A failing hook must not keep the worker or the files alive
                self._on_close(digest)  # Cancel jobs for this digest
            except Exception as error:  # pylint: disable=broad-exception-caught  # Recorded as a failed step
                logger.error("Operator session close hook failed with %s", type(error).__name__)  # Type only
                failed_steps.append("close_hook")  # The failure is reported below
        client = session.api_session  # The worker owned by this session alone
        try:  # The worker must stop even when the hook failed
            client.close()  # Stop the worker before its folder is removed
        except Exception as error:  # pylint: disable=broad-exception-caught  # Recorded as a failed step
            logger.error("Operator worker stop failed with %s", type(error).__name__)  # Type only
            failed_steps.append("worker_stop")  # The failure is reported below
        try:  # The folder is removed last, and its failure is reported
            self._remove_directory(client.export_directory)  # Delete the folder
        except OperatorCleanupError:  # The removal error was already logged with its type
            failed_steps.append("private_directory")  # Named step only
        if not failed_steps and self._on_session_closed is not None:  # Keep the browser token if any cleanup failed
            try:  # Retention ends only after every resource is released
                self._on_session_closed(digest)  # Remove the matching browser entry after successful cleanup
            except Exception as error:  # pylint: disable=broad-exception-caught  # The store retains the session
                logger.error("Operator session retention cleanup failed with %s", type(error).__name__)  # Type only
                failed_steps.append("session_retention")  # The retained session can retry this cleanup hook
        if failed_steps:  # Surface every failed step together
            raise OperatorCleanupError(f"operator session cleanup failed: {', '.join(failed_steps)}")  # Step names only

    def _store_verified_session(self, client: WorkerClient, reply: dict[str, Any], reservation: object) -> PasswordStep:
        """Store the session only when the identity and MSP evidence are complete."""
        identity = _identity_from_reply(reply)  # The identity the worker reported
        if identity is None:  # The reply lacks evidence the portal needs
            return self._refuse_unbound(client, REASON_NOT_VERIFIED, reservation)  # Fail closed, folder removed
        if not identity.msp_operator:  # The campus clone requires a verified MSP operator
            return self._refuse_unbound(client, REASON_MSP_EVIDENCE_MISSING, reservation)  # Fixed reason, no folder
        try:  # The worker is ended if the session cannot be stored
            token = self._store.open_session(identity, client, reservation)  # Store with the held slot
        except Exception as error:  # A kept worker is returned as a handle, not lost in the exception
            logger.error("Operator session storage failed with %s", type(error).__name__)
            handle = self._discard_after_failure(
                client, reservation
            )  # Stop the worker and remove its folder, or keep both
            if handle is None:  # Nothing is left to release, so the original error keeps its meaning
                raise  # The caller sees the original error
            return self._cleanup_step(handle)  # Typed failure with a browser-bound handle, no session
        except BaseException as error:  # Interrupts still stop the worker, and the original error is re-raised
            logger.error("Operator session storage was interrupted by %s", type(error).__name__)  # Type only
            self._discard_after_failure(client, reservation)  # Stop the worker and remove its folder, or keep both
            raise  # The caller sees the interrupt
        logger.info("Operator session opened.")
        lifetime = self._store.effective_ttl(identity)  # Same value the store used for expiry
        return PasswordStep(OpenedSession(True, REASON_AUTHENTICATED, token, ttl_seconds=int(lifetime.total_seconds())))

    def read_org_sites(self, token: str | None, org_id: str) -> dict[str, Any]:
        """Return the sites of one organization for the session that owns ``token``.

        Direct grants are checked here. The worker verifies MSP organization membership.
        """
        session = self._store.resolve(token)  # Expired or unknown tokens end the worker through the store
        if session is None:  # No live session for this token
            return _refused(REASON_SESSION_NOT_FOUND)  # Nothing is sent
        needs_msp_check = False  # Direct organization grants retain the existing request deadline.
        try:  # Reject a foreign organization unless the worker can verify an MSP grant.
            require_org_access(session.identity, org_id)  # Raises when the org is not granted
        except OperatorAccessDenied:  # The verified grants do not include the organization
            if not isinstance(org_id, str) or not org_id.strip() or not session.identity.msp_operator:
                return _refused(REASON_ORG_NOT_PERMITTED)  # No MSP evidence or usable organization identifier.
            needs_msp_check = True  # The worker must check the complete MSP organization list.
        client = session.api_session  # The worker owned by this session alone
        if not session.gate.acquire(blocking=False):  # Another command is running, so do not wait for it
            logger.info("Operator session busy, so a read was refused")  # Log the refusal only
            return _refused(REASON_BUSY)  # Fixed reason, no worker is asked
        try:  # The gate is released on every path
            operation = {"op": "read", "name": "org_sites", "args": {"org_id": org_id}}  # Read-only command.
            if needs_msp_check:  # Allow the worker to return its bounded discovery result.
                reply: dict[str, Any] = client.request(
                    client.session_id, operation, timeout_seconds=MSP_SITE_READ_TIMEOUT_SECONDS + COMMAND_GRACE_SECONDS
                )
            else:  # A direct grant does not need the longer discovery deadline.
                reply = client.request(client.session_id, operation)
        finally:  # Let the next command for this session start
            session.gate.release()  # Always released
        return reply  # The worker's projected reply

    def status(self, token: str | None) -> dict[str, Any]:
        """Return the safe sign-in state for ``token``. Signed-out replies carry no identity fields."""
        session = self._store.resolve(token)  # Expired or unknown tokens resolve to nothing
        if session is None:  # No live session for this token
            return {"signed_in": False}  # Only the flag, never identity
        return {
            "signed_in": True,  # A live session exists for this token
            "account_email": session.identity.email,  # Shown on the page, server reply only
            "expires_at_utc": session.expires_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),  # UTC ISO form
            "msp_operator": session.identity.msp_operator,  # Verified MSP flag
        }

    def close(self, token: str | None) -> None:
        """End the session for ``token``. The owner cleanup stops its worker and removes its folder."""
        self._store.close_session(token)  # The store releases the session through the owner cleanup

    def retry_close(self, handle: str | None) -> bool:
        """Release again the sessions that a failed close kept under this handle. True when none is left for it."""
        return self._store.retry_close(handle)  # Release-only, never resolves a session

    def consolidate_retained(self, handles: list[str | None]) -> str | None:
        """Move every retained session of these handles under one new handle, and return it, or None if none is kept."""
        return self._store.consolidate_retained(handles)  # The browser keeps one handle for its retry

    def close_all(self) -> int:
        """End every session at application shutdown, and return how many were ended."""
        return self._store.close_all()  # Each session runs the same owner cleanup as a logout

    def purge_expired(self) -> int:
        """Remove every expired session and pending challenge without a request, and return the session count.

        Expired pending challenges release their workers first. Raises ``OperatorCleanupError`` after
        attempting every expired session when any release step failed.
        """
        self._retry_unbound()  # Retained unbound workers are retried by the same sweep that expires sessions
        if self._pending is not None:  # Expired challenges end with the same sweep as the sessions
            self._pending.purge_expired()  # Records and their workers are released outside the store lock
        return self._store.purge_expired()  # Same owner cleanup as a logout, for sessions nobody closed

    def export_directory(self, token: str | None) -> Path | None:
        """Return the private export folder of the live session for ``token``, or None when none is live."""
        session = self._store.resolve(token)  # Expired, unknown, or foreign tokens resolve to nothing
        if session is None:  # No live session for this token
            return None  # The parent cannot resolve a download
        client: WorkerClient = session.api_session  # The worker owned by this session alone
        return client.export_directory  # Only this operator's folder

    def run_campus(self, token: str, message: dict[str, object]) -> dict[str, object]:
        """Keep campus operations on the original worker and refuse competing requests."""
        session = self._store.resolve(token)
        if session is None or session.identity.msp_operator is not True:
            return _refused(REASON_SESSION_NOT_FOUND)
        seconds = CampusChannel.deadline(message)
        if seconds is None:
            return _refused("command_not_allowed")
        if not session.gate.acquire(blocking=False):
            return _refused(REASON_BUSY)
        try:
            deadline = seconds + COMMAND_GRACE_SECONDS
            if self._store.resolve(token) is not session:
                return _refused(REASON_SESSION_NOT_FOUND)
            if message["name"] == "apply" and session.expires_at <= datetime.now(UTC) + timedelta(seconds=deadline):
                return _refused("session_expiring")
            return self._campus_exchange(token, session, message, deadline)
        finally:
            session.gate.release()

    def _campus_exchange(
        self, token: str, session: OperatorSession, message: dict[str, object], deadline: float
    ) -> dict[str, object]:
        """Close a lost worker and discard private results that arrive after logout."""
        client: WorkerClient = session.api_session
        logger.info("Sending a verified campus command to the private worker.")
        reply = client.request(client.session_id, message, deadline)
        logger.debug("The private campus worker replied. Processed: %s.", reply.get("ok") is True)
        if self._store.resolve(token) is not session:
            return _refused(REASON_SESSION_NOT_FOUND)
        if reply.get("reason") in WORKER_FAILURE_REASONS:
            try:
                self._store.close_session(token)
            except OperatorCleanupError:
                logger.error("The failed campus worker did not release all private resources.")
                return _refused(REASON_CLEANUP_FAILED)
        return reply

    def run_licensing(self, token: str | None, command: str, payload: Any) -> dict[str, Any]:
        """Run one fixed licensing command for the session that owns ``token``, under its command deadline."""
        session = self._store.resolve(token)  # Authorization comes first, so no worker sees a stale token
        if session is None:  # No live session for this token
            return _refused(REASON_SESSION_NOT_FOUND)  # Nothing is sent
        if command not in LICENSING_COMMAND_DEADLINES:  # Only the fixed table reaches the worker
            return _refused("command_not_allowed")  # Nothing is sent
        if not isinstance(payload, dict):  # The payload must be an object
            return _refused("malformed_request")  # Nothing is sent
        if not session.gate.acquire(blocking=False):  # Another command is running, so do not wait for it
            logger.info("Operator session busy, so a licensing command was refused")  # Log the refusal only
            return _refused(REASON_BUSY)  # Fixed reason, no worker is asked
        try:  # The gate is released on every path, including a cleanup failure
            return self._run_gated_licensing(token, session, command, payload)  # One bounded command
        finally:  # Let the next command for this session start
            session.gate.release()  # Always released

    def _run_gated_licensing(
        self, token: str | None, session: OperatorSession, command: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """Send one licensing command under the session gate, and end the session when its worker is lost."""
        client: WorkerClient = session.api_session  # The worker owned by this session alone
        before = _file_names(client.export_directory)  # Files that existed before this command
        deadline = LICENSING_COMMAND_DEADLINES[command] + COMMAND_GRACE_SECONDS  # Worker reports its own timeout first
        reply: dict[str, Any] = client.request(
            client.session_id, {"op": "licensing", "command": command, "payload": payload}, deadline
        )  # One bounded command
        if reply.get("reason") in WORKER_FAILURE_REASONS:  # The worker is gone, so the session cannot continue
            logger.info("Operator worker failed during %s, so the session was closed", command)  # Command name only
            try:  # Owner cleanup stops the worker and removes its folder
                self._store.close_session(token)  # Remove the session and run the owner cleanup
            except OperatorCleanupError:  # The removal happened, but a release step failed
                return _refused(REASON_CLEANUP_FAILED)  # Explicit cleanup failure, no detail
            return reply  # The fixed reason only
        if command == "history_export" and reply.get("ok") is not True and client.export_directory is not None:
            _remove_new_files(client.export_directory, before)  # Delete only the files this command wrote
        return reply  # File metadata only, or a fixed refusal
