"""Bind one isolated worker to one operator session, and end the worker with that session.

The service opens a worker per login, verifies the identity the worker reports, stores the
session in ``OperatorSessionStore``, and checks organization grants before any read. The
browser holds only the store token. Each reply carries a fixed reason, and no secret
reaches an error or a log line. Writes are not offered.
"""

from __future__ import annotations

import logging
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from src.mist.access.auth.operator.identity.authorization import require_org_access
from src.mist.access.auth.operator.identity.errors import OperatorAccessDenied
from src.mist.access.auth.operator.identity.identity import OperatorIdentity
from src.mist.access.auth.operator.login.sdk_login import REASON_AUTHENTICATED
from src.mist.access.auth.operator.sessions.session_store import OperatorSessionStore
from src.mist.access.auth.operator.worker.worker_client import WorkerClient

logger = logging.getLogger(__name__)  # Module logger, named after this file

REASON_MSP_EVIDENCE_MISSING = "msp_evidence_missing"  # Mist did not report an MSP-scoped privilege
REASON_NOT_VERIFIED = "not_verified"  # The worker reply lacks the identity fields the portal needs
REASON_SESSION_NOT_FOUND = "session_not_found"  # The token is unknown, expired, or closed
REASON_ORG_NOT_PERMITTED = "org_not_permitted"  # The verified grants do not include the organization


@dataclass(frozen=True)
class OpenedSession:
    """Result of one login attempt. The token is set only on success."""

    ok: bool  # True only when a session was created
    reason: str  # Fixed reason code, or the authenticated code
    token: str | None = None  # Browser token for the store, present only on success


def _refused(reason: str) -> dict[str, Any]:
    """Return a refusal that carries only a fixed reason code."""
    return {"ok": False, "reason": reason}  # No worker text is included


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
        worker_factory: Callable[[str, str], WorkerClient],
    ) -> None:
        """Bind the service to a session store and to a factory that starts one worker per login."""
        self._store = store  # Holds the operator sessions and their workers
        self._worker_factory = worker_factory  # Builds one worker for one login, from its session id and email

    @property
    def session_ttl_seconds(self) -> int:
        """Return the store lifetime in whole seconds, the value the browser cookie must match."""
        return int(self._store.ttl.total_seconds())  # Same absolute lifetime the store enforces

    def open(self, email: str, password: str, two_factor: str | None = None) -> OpenedSession:
        """Log in one operator. Failure ends the worker and stores nothing."""
        session_id = secrets.token_urlsafe(16)  # Random worker session id, unrelated to the browser token
        client = self._worker_factory(session_id, email)  # One worker for this login only
        credentials: dict[str, Any] = {"email": email, "password": password}  # Credentials for the worker only
        if two_factor is not None:  # An MFA code is passed only when the operator supplied one
            credentials["two_factor"] = two_factor  # Forwarded to the worker, never logged
        reply = client.request(session_id, {"op": "login", "credentials": credentials})  # The one login request
        if reply.get("ok") is not True:  # Mist or the worker refused the login
            client.close()  # End the worker, which may already have ended itself
            logger.info("Operator login refused: reason %s", reply.get("reason"))  # Reason only
            return OpenedSession(False, str(reply.get("reason", REASON_NOT_VERIFIED)))  # Fixed reason
        return self._store_verified_session(client, reply)  # Bind the verified worker to a session

    def _store_verified_session(self, client: WorkerClient, reply: dict[str, Any]) -> OpenedSession:
        """Store the session only when the identity and MSP evidence are complete."""
        identity = _identity_from_reply(reply)  # The identity the worker reported
        if identity is None:  # The reply lacks evidence the portal needs
            client.close()  # End the worker, because it cannot be bound to an identity
            logger.info("Operator login refused: identity evidence incomplete")  # Reason only
            return OpenedSession(False, REASON_NOT_VERIFIED)  # Fail closed
        if not identity.msp_operator:  # The campus clone requires a verified MSP operator
            client.close()  # End the worker, because the operator is not MSP-scoped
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
        """End the session for ``token``, which ends its worker."""
        self._store.close_session(token)  # The store releases the worker
