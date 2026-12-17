"""Bind one isolated worker to one operator session, and end the worker with that session.

The service opens a worker per login, verifies the identity the worker reports, stores the
session in ``OperatorSessionStore``, and checks organization grants before any read. The
browser holds only the store token. Each reply carries a fixed reason, and no secret
reaches an error or a log line. Writes are not offered.
"""

from __future__ import annotations

import logging
import secrets
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.mist.access.auth.operator.identity.authorization import require_org_access
from src.mist.access.auth.operator.identity.errors import OperatorAccessDenied
from src.mist.access.auth.operator.identity.identity import OperatorIdentity
from src.mist.access.auth.operator.login.sdk_login import REASON_AUTHENTICATED
from src.mist.access.auth.operator.sessions.session_store import OperatorSession, OperatorSessionStore
from src.mist.access.auth.operator.worker.licensing import LICENSING_COMMAND_DEADLINES
from src.mist.access.auth.operator.worker.worker_client import WorkerClient

logger = logging.getLogger(__name__)  # Module logger, named after this file

REASON_MSP_EVIDENCE_MISSING = "msp_evidence_missing"  # Mist did not report an MSP-scoped privilege
REASON_NOT_VERIFIED = "not_verified"  # The worker reply lacks the identity fields the portal needs
REASON_SESSION_NOT_FOUND = "session_not_found"  # The token is unknown, expired, or closed
REASON_ORG_NOT_PERMITTED = "org_not_permitted"  # The verified grants do not include the organization
GRACE_SECONDS = 30.0  # Parent wait beyond a command deadline, so the worker reports its own timeout first
WORKER_FAILURE_REASONS = frozenset({"timeout", "worker_exited", "reply_too_large", "malformed_reply", "start_failed"})
EXPORT_DIRECTORY_NAME = "operator_exports"  # Folder under the trusted data directory for session exports


@dataclass(frozen=True)
class OpenedSession:
    """Result of one login attempt. The token is set only on success."""

    ok: bool  # True only when a session was created
    reason: str  # Fixed reason code, or the authenticated code
    token: str | None = None  # Browser token for the store, present only on success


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
    """Build the identity from a worker login reply, or return None when a field is missing."""
    data = reply.get("identity")  # The identity block the worker verified
    if not isinstance(data, dict):  # No identity block means no evidence
        return None  # Fail closed
    user_id, email = data.get("mist_user_id"), data.get("email")  # Required text fields
    org_roles, msp = data.get("org_roles"), data.get("msp_operator")  # Required grant and MSP fields
    if not (isinstance(user_id, str) and user_id and isinstance(email, str) and email):  # Ids and email must be text
        return None  # Fail closed
    if not (isinstance(org_roles, dict) and isinstance(msp, bool)):  # Grants must be a map and MSP a flag
        return None  # Fail closed
    if not all(isinstance(org, str) and isinstance(role, str) for org, role in org_roles.items()):  # Text pairs only
        return None  # Fail closed
    return OperatorIdentity(mist_user_id=user_id, email=email, org_roles=dict(org_roles), msp_operator=msp)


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

    def open(self, email: str, password: str, two_factor: str | None = None) -> OpenedSession:
        """Log in one operator. Failure ends the worker and stores nothing."""
        session_id = secrets.token_urlsafe(16)  # Random worker session id, unrelated to the browser token
        directory = self._create_private_directory(session_id)  # Private export folder for this login only
        client = self._worker_factory(session_id, email, directory)  # One worker for this login only
        credentials: dict[str, Any] = {"email": email, "password": password}  # Credentials for the worker only
        if two_factor is not None:  # An MFA code is passed only when the operator supplied one
            credentials["two_factor"] = two_factor  # Forwarded to the worker, never logged
        reply = client.request(session_id, {"op": "login", "credentials": credentials})  # The one login request
        if reply.get("ok") is not True:  # Mist or the worker refused the login
            self._discard(client)  # End the worker and remove its folder, which may already have ended
            logger.info("Operator login refused: reason %s", reply.get("reason"))  # Reason only
            return OpenedSession(False, str(reply.get("reason", REASON_NOT_VERIFIED)))  # Fixed reason
        return self._store_verified_session(client, reply)  # Bind the verified worker to a session

    def _create_private_directory(self, session_id: str) -> Path:
        """Create the export folder for one worker session under the trusted root."""
        self._export_root.mkdir(parents=True, exist_ok=True)  # Root holds one folder for each live session
        directory = self._export_root / session_id  # Named after the random worker id, never the token
        directory.mkdir(exist_ok=False)  # A fresh folder, so no earlier file can be reused
        logger.debug("Created a private export folder for one operator session")  # No name or path in the log
        return directory

    def _discard(self, client: WorkerClient) -> None:
        """End a worker that was never bound to a session, and remove its folder."""
        client.close()  # Stop the worker first
        self._remove_directory(client.export_directory)  # Then delete its folder

    def _remove_directory(self, directory: Path | None) -> None:
        """Delete one private folder, but only when it sits directly under the trusted root."""
        if directory is None:  # No folder was created for this client
            return  # Nothing to delete
        target = directory.resolve()  # Follow links before the containment check
        if target.parent != self._export_root:  # Only folders under the trusted root are removed
            logger.error("Refused to delete a folder outside the operator export root")  # Log the fact only
            return  # Fail closed
        shutil.rmtree(target, ignore_errors=True)  # Remove the folder and every generated export in it
        logger.info("Removed a private operator export folder")  # Log the fact only

    def _release_session(self, digest: str, session: OperatorSession) -> None:
        """Run the owner cleanup for one removed session: hook, worker stop, then folder removal."""
        if self._on_close is not None:  # The job registry cancels this owner's jobs first
            try:  # A failing hook must not keep the worker or the files alive
                self._on_close(digest)  # Cancel jobs for this digest
            except Exception as error:  # pylint: disable=broad-exception-caught  # Only the type is logged
                logger.error("Operator session close hook failed with %s", type(error).__name__)  # Type only
        client = session.api_session  # The worker owned by this session alone
        client.close()  # Stop the worker before its folder is removed
        self._remove_directory(client.export_directory)  # Delete the folder last

    def _store_verified_session(self, client: WorkerClient, reply: dict[str, Any]) -> OpenedSession:
        """Store the session only when the identity and MSP evidence are complete."""
        identity = _identity_from_reply(reply)  # The identity the worker reported
        if identity is None:  # The reply lacks evidence the portal needs
            self._discard(client)  # End the worker and remove its folder, because it cannot be bound
            logger.info("Operator login refused: identity evidence incomplete")  # Reason only
            return OpenedSession(False, REASON_NOT_VERIFIED)  # Fail closed
        if not identity.msp_operator:  # The campus clone requires a verified MSP operator
            self._discard(client)  # End the worker and remove its folder, because the operator is not MSP-scoped
            logger.info("Operator login refused: MSP evidence missing for %s", identity.mist_user_id)  # Id only
            return OpenedSession(False, REASON_MSP_EVIDENCE_MISSING)  # Fixed reason
        token = self._store.open_session(identity, client)  # Store the session with its own worker
        logger.info("Operator session opened for %s", identity.mist_user_id)  # Id only, never the token
        return OpenedSession(True, REASON_AUTHENTICATED, token)  # The browser receives only the token

    def read_org_sites(self, token: str | None, org_id: str) -> dict[str, Any]:
        """Return the sites of one organization for the session that owns ``token``.

        Authorization runs before the worker is asked. A denied organization sends nothing.
        """
        session = self._store.resolve(token)  # Expired or unknown tokens end the worker through the store
        if session is None:  # No live session for this token
            return _refused(REASON_SESSION_NOT_FOUND)  # Nothing is sent
        try:  # The grant check comes first, so a denied organization never reaches the worker
            require_org_access(session.identity, org_id)  # Raises when the org is not granted
        except OperatorAccessDenied:  # The verified grants do not include the organization
            return _refused(REASON_ORG_NOT_PERMITTED)  # Nothing is sent
        client = session.api_session  # The worker owned by this session alone
        reply: dict[str, Any] = client.request(
            client.session_id, {"op": "read", "name": "org_sites", "args": {"org_id": org_id}}
        )
        return reply  # The worker's projected reply

    def close(self, token: str | None) -> None:
        """End the session for ``token``. The owner cleanup stops its worker and removes its folder."""
        self._store.close_session(token)  # The store releases the session through the owner cleanup

    def close_all(self) -> int:
        """End every session at application shutdown, and return how many were ended."""
        return self._store.close_all()  # Each session runs the same owner cleanup as a logout

    def export_directory(self, token: str | None) -> Path | None:
        """Return the private export folder of the live session for ``token``, or None when none is live."""
        session = self._store.resolve(token)  # Expired, unknown, or foreign tokens resolve to nothing
        if session is None:  # No live session for this token
            return None  # The parent cannot resolve a download
        client: WorkerClient = session.api_session  # The worker owned by this session alone
        return client.export_directory  # Only this operator's folder

    def run_licensing(self, token: str | None, command: str, payload: Any) -> dict[str, Any]:
        """Run one fixed licensing command for the session that owns ``token``, under its command deadline."""
        session = self._store.resolve(token)  # Authorization comes first, so no worker sees a stale token
        if session is None:  # No live session for this token
            return _refused(REASON_SESSION_NOT_FOUND)  # Nothing is sent
        if command not in LICENSING_COMMAND_DEADLINES:  # Only the fixed table reaches the worker
            return _refused("command_not_allowed")  # Nothing is sent
        if not isinstance(payload, dict):  # The payload must be an object
            return _refused("malformed_request")  # Nothing is sent
        client: WorkerClient = session.api_session  # The worker owned by this session alone
        before = _file_names(client.export_directory)  # Files that existed before this command
        deadline = LICENSING_COMMAND_DEADLINES[command] + GRACE_SECONDS  # Parent waits slightly after the worker
        reply: dict[str, Any] = client.request(
            client.session_id, {"op": "licensing", "command": command, "payload": payload}, deadline
        )  # One bounded command
        if reply.get("reason") in WORKER_FAILURE_REASONS:  # The worker is gone, so the session cannot continue
            logger.info("Operator worker failed during %s, so the session was closed", command)  # Command name only
            self._store.close_session(token)  # Owner cleanup stops the worker and removes its folder
            return reply  # The fixed reason only
        if command == "history_export" and reply.get("ok") is not True and client.export_directory is not None:
            _remove_new_files(client.export_directory, before)  # Delete only the files this command wrote
        return reply  # File metadata only, or a fixed refusal
