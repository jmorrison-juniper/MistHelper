"""Bind one isolated worker to one operator session, and end the worker with that session.

The service opens a worker per login, verifies the identity the worker reports, stores the
session in ``OperatorSessionStore``, and checks organization grants before any read. The
browser holds only the store token. Each reply carries a fixed reason, and no secret
reaches an error or a log line. Only a worker-owned switch review can authorize a campus creation.
"""

from __future__ import annotations

import logging
import secrets
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TypeGuard

from src.mist.access.auth.operator.identity.authorization import require_org_access
from src.mist.access.auth.operator.identity.errors import OperatorAccessDenied, OperatorAuthenticationError
from src.mist.access.auth.operator.identity.identity import OperatorIdentity, validated_session_lifetime_seconds
from src.mist.access.auth.operator.login.clouds import OperatorCloudCatalog
from src.mist.access.auth.operator.login.sdk_login import REASON_AUTHENTICATED
from src.mist.access.auth.operator.sessions.session_store import (
    EXPORT_DIRECTORY_NAME,
    OperatorCleanupError,
    OperatorSession,
    OperatorSessionStore,
)
from src.mist.access.auth.operator.worker.campus import CampusChannel
from src.mist.access.auth.operator.worker.licensing import LICENSING_COMMAND_DEADLINES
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
GRACE_SECONDS = 30.0  # Parent wait beyond a command deadline, so the worker reports its own timeout first
WORKER_FAILURE_REASONS = frozenset({"timeout", "worker_exited", "reply_too_large", "malformed_reply", "start_failed"})


@dataclass(frozen=True)
class OpenedSession:
    """Result of one login attempt. The token is set only on success."""

    ok: bool  # True only when a session was created
    reason: str  # Fixed reason code, or the authenticated code
    token: str | None = None  # Browser token for the store, present only on success
    ttl_seconds: int | None = None  # Effective lifetime of the new session, set only on success


def _refused(reason: str) -> dict[str, Any]:
    """Return a refusal that carries only a fixed reason code."""
    return {"ok": False, "reason": reason}  # No worker text is included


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


class OperatorSessionService:
    """Create, read through, and end operator sessions, each backed by its own worker."""

    def __init__(
        self,
        store: OperatorSessionStore,
        worker_factory: Callable[[str, str, Path], WorkerClient],
        data_directory: Path,
        on_close: Callable[[str], None] | None = None,
    ) -> None:
        """Bind the service to a store, a worker factory, the trusted data directory, and an optional close hook.

        The factory receives the worker session id, the email, and the private export directory.
        The close hook receives the 64-character session digest, so the job registry can cancel that owner's jobs.
        """
        self._store = store  # Holds the operator sessions and their workers
        self._worker_factory = worker_factory  # Builds one worker for one login
        self._export_root = Path(data_directory).resolve() / EXPORT_DIRECTORY_NAME  # Trusted root of private exports
        self._on_close = on_close  # Owner hook invoked first on every session removal
        self._store.set_release(self._release_session)  # Every removal path runs the owner cleanup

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
        """Log in one operator. Failure ends the worker and stores nothing.

        ``cloud_host`` is optional. When given, it must be one catalog host, and the worker uses it for the SDK.
        """
        if cloud_host is not None and not OperatorCloudCatalog.accepts(cloud_host):  # Only catalog hosts run
            logger.info("Operator login refused: selected cloud is not in the catalog")  # Log the refusal only
            return OpenedSession(False, REASON_CLOUD_REJECTED)  # Nothing is started
        reservation = self._store.reserve_slot()  # Hold a slot before any worker or Mist call starts
        if reservation is None:  # Every slot is taken, so nothing starts
            logger.info("Operator login refused: session capacity reached")  # Log the refusal only
            return OpenedSession(False, REASON_WORKER_LIMIT)  # Explicit, fixed reason
        try:  # The slot is released on every path, and a stored session already holds its own slot
            return self._open_reserved(reservation, email, password, two_factor, cloud_host)  # One login
        finally:  # Runs after success, refusal, and error alike
            self._store.release_slot(reservation)  # No-op once the session is stored

    def _open_reserved(
        self,
        reservation: object,
        email: str,
        password: str,
        two_factor: str | None,
        cloud_host: str | None,
    ) -> OpenedSession:
        """Start one worker under a held slot, log in, and bind the verified session."""
        session_id = secrets.token_urlsafe(16)  # Random worker session id, unrelated to the browser token
        directory = self._create_private_directory(session_id)  # Private export folder for this login only
        try:  # A failed worker start must not leave its folder behind
            client = self._worker_factory(session_id, email, directory)  # One worker for this login only
        except BaseException as error:  # Interrupts must also release the private folder.
            logger.error("Operator worker creation failed with %s", type(error).__name__)
            self._remove_after_failure(directory)  # Cleanup failure is logged, the original error still raises
            raise  # The caller sees the original error
        credentials: dict[str, Any] = {"email": email, "password": password}  # Credentials for the worker only
        if two_factor is not None:  # An MFA code is passed only when the operator supplied one
            credentials["two_factor"] = two_factor  # Forwarded to the worker, never logged
        if cloud_host is not None:  # The worker initializes the SDK for this catalog host
            credentials["cloud_host"] = cloud_host  # Host only, no secret
        try:  # The worker is ended on every error path
            reply = client.request(session_id, {"op": "login", "credentials": credentials})  # The one login request
        except BaseException as error:  # Interrupts must also stop the unbound worker.
            logger.error("Operator worker sign-in failed with %s", type(error).__name__)
            self._discard_after_failure(client)  # Stop the worker and remove its folder
            raise  # The caller sees the original error
        if reply.get("ok") is not True:  # Mist or the worker refused the login
            return self._refuse_unbound(client, str(reply.get("reason", REASON_NOT_VERIFIED)))  # Fixed reason
        return self._store_verified_session(client, reply, reservation)  # Bind the verified worker to a session

    def _create_private_directory(self, session_id: str) -> Path:
        """Create the export folder for one worker session under the trusted root."""
        self._export_root.mkdir(parents=True, exist_ok=True)  # Root holds one folder for each live session
        directory = self._export_root / session_id  # Named after the random worker id, never the token
        directory.mkdir(exist_ok=False)  # A fresh folder, so no earlier file can be reused
        logger.debug("Created a private export folder for one operator session")  # No name or path in the log
        return directory

    def _discard(self, client: WorkerClient) -> None:
        """End a worker that was never bound to a session, and remove its folder. Raises on cleanup failure."""
        client.close()  # Stop the worker first
        self._remove_directory(client.export_directory)  # Then delete its folder

    def _refuse_unbound(self, client: WorkerClient, reason: str) -> OpenedSession:
        """End an unbound worker and return the refusal. A cleanup failure replaces the reason explicitly."""
        try:  # The worker and its folder must both be gone before the refusal is returned
            self._discard(client)  # Stop and delete, in that order
        except OperatorCleanupError:  # The owner was already logged; the reply names only the failure
            logger.error("Operator login refused, and its private folder could not be removed")  # No detail
            return OpenedSession(False, REASON_CLEANUP_FAILED)  # Explicit cleanup failure
        logger.info("Operator login refused: reason %s", reason)  # Reason only
        return OpenedSession(False, reason)  # Fixed reason

    def _discard_after_failure(self, client: WorkerClient) -> None:
        """Stop an unbound worker after an unexpected error, and log, but never hide, a cleanup failure."""
        try:  # Best effort before the original error is re-raised by the caller
            self._discard(client)  # Stop and delete
        except OperatorCleanupError:  # The original error is more useful to the caller
            logger.error("Cleanup after an operator worker error failed")  # Logged explicitly

    def _remove_after_failure(self, directory: Path) -> None:
        """Remove a folder after a failed worker start, and log, but never hide, a cleanup failure."""
        try:  # Best effort before the original error is re-raised by the caller
            self._remove_directory(directory)  # Delete only under the trusted root
        except OperatorCleanupError:  # The original error is more useful to the caller
            logger.error("Cleanup after a failed operator worker start failed")  # Logged explicitly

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
        if failed_steps:  # Surface every failed step together
            raise OperatorCleanupError(f"operator session cleanup failed: {', '.join(failed_steps)}")  # Step names only

    def _store_verified_session(
        self, client: WorkerClient, reply: dict[str, Any], reservation: object
    ) -> OpenedSession:
        """Store the session only when the identity and MSP evidence are complete."""
        identity = _identity_from_reply(reply)  # The identity the worker reported
        if identity is None:  # The reply lacks evidence the portal needs
            return self._refuse_unbound(client, REASON_NOT_VERIFIED)  # Fail closed, folder removed
        if not identity.msp_operator:  # The campus clone requires a verified MSP operator
            return self._refuse_unbound(client, REASON_MSP_EVIDENCE_MISSING)  # Fixed reason, folder removed
        try:  # The worker is ended if the session cannot be stored
            token = self._store.open_session(identity, client, reservation)  # Store with the held slot
        except BaseException as error:  # A failed bind must not leave an authenticated worker.
            logger.error("Operator session storage failed with %s", type(error).__name__)
            self._discard_after_failure(client)  # Stop the worker and remove its folder
            raise  # The caller sees the original error
        logger.info("Operator session opened.")
        lifetime = self._store.effective_ttl(identity)  # Same value the store used for expiry
        return OpenedSession(True, REASON_AUTHENTICATED, token, ttl_seconds=int(lifetime.total_seconds()))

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
                    client.session_id, operation, timeout_seconds=MSP_SITE_READ_TIMEOUT_SECONDS + GRACE_SECONDS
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

    def close_all(self) -> int:
        """End every session at application shutdown, and return how many were ended."""
        return self._store.close_all()  # Each session runs the same owner cleanup as a logout

    def purge_expired(self) -> int:
        """Remove every expired session without a request, and return how many were removed.

        Raises ``OperatorCleanupError`` after attempting every expired session when any release step failed.
        """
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
            deadline = seconds + GRACE_SECONDS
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
        deadline = LICENSING_COMMAND_DEADLINES[command] + GRACE_SECONDS  # Parent waits slightly after the worker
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
