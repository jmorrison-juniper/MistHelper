"""Operator sign-in blueprint for the licensing portal: password, second-factor, and sign-out routes.

Routes (prefix ``/operator``, registered by the licensing record hook, not by ``web_portal/app.py``):
    POST /operator/login    verify one operator, then set the session cookie or the pending cookie
    POST /operator/logout   end the session and any pending sign-in, then clear both cookies

Every reply carries ``Cache-Control: no-store`` and one fixed reason code. The cookies carry only opaque
tokens. The portal-wide CSRF protection of ``SecurityMiddleware`` covers each POST. No route logs a
credential, a token, an email, or a Mist body.
"""

from __future__ import annotations

import logging  # Module logger for the sign-in decisions
import re
from contextlib import AbstractContextManager  # Type of the throttle attempt context
from dataclasses import dataclass
from datetime import timedelta  # Session lifetime bound for the retained session entries
from typing import Any, Protocol

from flask import Blueprint, Response, current_app, jsonify, request

from src.mist.access.auth.operator.login.clouds import OperatorCloudCatalog
from src.mist.access.auth.operator.login.login_policy import (
    PENDING_COOKIE_NAME,
    PENDING_LIFETIME,
    AttemptOutcome,
    AttemptTicket,
    CleanupStatus,
    CodeAttempt,
    FixedWindowLoginThrottle,
    PendingCapacityError,
    PendingSignIn,
    PendingSignInStore,
    PendingSlot,
    address_digest,
    is_loopback_address,
    name_digest,
    pending_cookie_attributes,
    socket_peer_address,
)
from src.mist.access.auth.operator.sessions.browser_attempts.attempt import CancelledAttempts, SignInAttempt
from src.mist.access.auth.operator.sessions.browser_attempts.identity import BrowserIdentity, cookie_name_for_port
from src.mist.access.auth.operator.sessions.browser_attempts.table import AttemptTable
from src.mist.access.auth.operator.sessions.operator_sessions import (
    REASON_BUSY,
    REASON_CLEANUP_FAILED,
    REASON_CLOUD_REJECTED,
    REASON_MSP_EVIDENCE_MISSING,
    REASON_WORKER_LIMIT,
    OpenedSession,
    OperatorChallenge,
    OperatorSessionService,
)
from src.mist.access.auth.operator.sessions.session_store import (
    SESSION_COOKIE_NAME,
    OperatorCleanupError,
    session_cookie_attributes,
)

__all__ = [
    "FixedWindowLoginThrottle",
    "OperatorSignInHandler",
    "RegistrationBlocked",
    "create_operator_blueprint",
]

logger = logging.getLogger(__name__)  # Module logger, named after this file

MIN_EMAIL_LENGTH = 3  # Shortest login email after trimming (DM-F1)
MAX_EMAIL_LENGTH = 320  # Longest login email after trimming (DM-F1)
MAX_PASSWORD_LENGTH = 1024  # Longest password, which is never trimmed (DM-F1)
TWO_FACTOR_PATTERN = re.compile(r"[0-9]{4,16}")  # Shape of the second-factor code (DM-F1)
REASON_AUTHENTICATED = "authenticated"  # Mist accepted the login and the identity check passed
REASON_LOGGED_OUT = "logged_out"  # The session was ended on request
REASON_INVALID_INPUT = "invalid_input"  # A field failed its length or shape check
REASON_CREDENTIALS_MISSING = "credentials_missing"  # Email or password was empty
REASON_LOGIN_REJECTED = "login_rejected"  # Mist refused the email or password
REASON_MFA_REQUIRED = "mfa_required"  # Mist asked for a second factor
REASON_CODE_NOT_CONFIRMED = "code_not_confirmed"  # Mist answered 401, which may mean a wrong code or no login
REASON_SECOND_FACTOR_LIMITED = "second_factor_limited"  # The wrong-code limit ended the pending sign-in
REASON_NOT_VERIFIED = "not_verified"  # The identity check failed
REASON_RATE_LIMITED = "rate_limited"  # The name or address attempt limit is reached
REASON_TRANSPORT_INSECURE = "transport_insecure"  # Neither HTTPS nor a loopback socket peer
REASON_TIMEOUT = "timeout"  # The worker missed its deadline
REASON_ALREADY_SIGNED_IN = "already_signed_in"  # This browser holds a live session, so a second sign-in is refused
REASON_WORKER_UNAVAILABLE = "worker_unavailable"  # The worker did not start or exited
REASON_SESSION_NOT_FOUND = "session_not_found"  # No live challenge matches this browser
REASON_BROWSER_IDENTITY_MISSING = "browser_identity_missing"  # The browser identity cookie is absent or invalid
BROWSER_IDENTITY_PATH = "/identity"  # Handshake route under the /operator prefix, unchanged by replacement
SESSION_CLEANUP_COOKIE_NAME = "misthelper_operator_cleanup"  # Release-only handle of a failed session close
UNBOUND_COOKIE_NAME = "misthelper_operator_unbound"  # Release-only handle of a failed unbound worker release
OK_REASONS = frozenset({REASON_AUTHENTICATED, REASON_LOGGED_OUT})  # Only these replies carry ok true
LOGIN_STATUS_BY_REASON = {  # HTTP status for each reason a sign-in can return
    REASON_AUTHENTICATED: 200,  # Session created
    REASON_CREDENTIALS_MISSING: 400,  # Empty email or password
    REASON_INVALID_INPUT: 400,  # Field shape or length refused
    REASON_CLOUD_REJECTED: 400,  # Cloud is not in the catalog
    REASON_LOGIN_REJECTED: 401,  # Password refused
    REASON_MFA_REQUIRED: 401,  # Second factor still needed
    REASON_CODE_NOT_CONFIRMED: 401,  # Code not confirmed, and the pending sign-in stays open
    REASON_NOT_VERIFIED: 401,  # Identity check failed
    REASON_SESSION_NOT_FOUND: 401,  # No live challenge for this browser, so the sign-in starts again
    REASON_BROWSER_IDENTITY_MISSING: 400,  # No valid browser identity, so the page must be loaded again
    REASON_MSP_EVIDENCE_MISSING: 403,  # Account has no MSP-scoped privilege
    REASON_TRANSPORT_INSECURE: 403,  # Credential POST refused on a non-protected transport
    REASON_RATE_LIMITED: 429,  # Attempt limit reached before any worker starts
    REASON_ALREADY_SIGNED_IN: 409,  # Sign out first. No worker, cookie, or record is changed
    REASON_SECOND_FACTOR_LIMITED: 429,  # Wrong-code limit reached, or the name is still refused
    REASON_BUSY: 503,  # Another command or second-factor attempt is running, so retry later
    REASON_WORKER_LIMIT: 503,  # All ten session slots are held, so retry when a session ends
    REASON_CLEANUP_FAILED: 500,  # A worker or private folder could not be released
    REASON_TIMEOUT: 503,  # Worker deadline missed
    REASON_WORKER_UNAVAILABLE: 503,  # Worker did not start
}
DEFAULT_LOGIN_FAILURE_STATUS = 503  # Any other worker failure reason, such as a closed process


class RegistrationBlocked(RuntimeError):
    """Raised when the operator blueprint is built without a prerequisite the portal does not yet provide."""


class LoginThrottle(Protocol):
    """Reserves one login attempt for a login name and a client address."""

    def attempt(self, name_key: str, address_key: str) -> AbstractContextManager[AttemptTicket | None]:
        """Yield a reserved ticket, or None when either limit is reached."""


@dataclass(frozen=True)
class SignInFields:
    """Validated sign-in form values. The password and the code are passed on and never stored or logged."""

    email: str  # Trimmed login email
    password: str  # Password as typed, never trimmed
    two_factor: str | None  # Second-factor code when the form carries one
    cloud: str  # Exact catalog host the operator selected


@dataclass(frozen=True)
class _Reply:
    """One sign-in reply, described before it is rendered into a response."""

    reason: str  # Fixed reason code for the body
    session_token: str | None = None  # Session token to set in the session cookie
    session_ttl: int | None = None  # Effective session lifetime in seconds, when a session was created
    pending_token: str | None = None  # Pending token to set in the pending cookie
    clear_pending: bool = False  # True when the pending cookie must be deleted
    unbound_token: str | None = None  # Handle of a failed unbound release, set in its own cookie
    session_cleanup_token: str | None = None  # Handle of a failed session release, set in its own cookie


def _email_shape_is_valid(email: str) -> bool:
    """Check the existing email shape with linear scans instead of an ambiguous pattern."""
    local, separator, domain = email.partition("@")
    return bool(
        local
        and separator
        and "@" not in domain
        and "." in domain[1:-1]
        and not any(character.isspace() for character in email)
    )


def _form_refusal(email: str, password: str, two_factor: str | None) -> str | None:
    """Return the refusal reason for the form fields, or None when every field is valid.

    A password is required for the password step. A code step needs no password, because the open
    challenge already holds the Mist session. The password is never read on that path.
    """
    trimmed = email.strip()  # The email is trimmed before every check
    if not trimmed:  # An empty email is a missing credential
        return REASON_CREDENTIALS_MISSING  # Refused before any Mist call
    if two_factor is None and not password:  # The password step needs a password
        return REASON_CREDENTIALS_MISSING  # Refused before any Mist call
    if not MIN_EMAIL_LENGTH <= len(trimmed) <= MAX_EMAIL_LENGTH or not _email_shape_is_valid(trimmed):
        return REASON_INVALID_INPUT  # Email is not a valid login name
    if len(password) > MAX_PASSWORD_LENGTH:  # Oversized password is refused before the worker
        return REASON_INVALID_INPUT  # Length only, no value echoed
    if two_factor is not None and not TWO_FACTOR_PATTERN.fullmatch(two_factor):  # Code must be 4 to 16 digits
        return REASON_INVALID_INPUT  # Shape only, no value echoed
    return None  # Every field is valid


def _has_protected_transport() -> bool:
    """Return True for HTTPS, or for a plain connection whose real socket peer is loopback."""
    if request.is_secure:  # HTTPS, as the proxy configuration reports it
        return True  # Credentials may cross this connection
    return is_loopback_address(socket_peer_address(request.environ))  # Only the socket peer counts, never headers


def _outcome_for(opened: OpenedSession, code_sent: bool) -> AttemptOutcome:
    """Map one worker reply to the way the attempt limits count it."""
    if opened.ok:  # Mist accepted the login
        return AttemptOutcome.SUCCESS  # Clears the failure counts
    if opened.reason == REASON_MFA_REQUIRED and not code_sent:  # The expected first step of a second factor
        return AttemptOutcome.NEUTRAL  # Counts nothing
    if opened.reason in (REASON_WORKER_LIMIT, REASON_CLEANUP_FAILED):  # Server capacity or cleanup, not the operator
        return AttemptOutcome.NEUTRAL  # The operator's password is never judged here
    return AttemptOutcome.FAILURE  # Every other refusal counts once


def _session_lifetime(opened: OpenedSession) -> int | None:
    """Return the effective session lifetime in seconds, or None when the reply does not carry a usable one."""
    effective = getattr(opened, "ttl_seconds", None)  # Set by the session service on success, absent on old stubs
    if isinstance(effective, int) and not isinstance(effective, bool) and effective > 0:  # Positive whole seconds
        return effective  # The profile-capped lifetime the session will actually honor
    return None  # The renderer falls back to the store lifetime


def _no_store(response: Response) -> Response:
    """Forbid caching of every operator response, because each one is per operator."""
    response.headers["Cache-Control"] = "no-store"  # Keep operator replies out of shared caches
    return response  # The same response with the header set


def _kept_cookie_attributes(secure: bool, cookie_name: str) -> dict[str, Any]:
    """Return the pending cookie flags for a retained cleanup token, with no max age, so it lasts the session."""
    attributes = pending_cookie_attributes(
        0,
        secure=secure,
        cookie_name=_operator_cookie_name(cookie_name),
    )  # Same flags as the named operator cookie
    attributes.pop("max_age")  # No max age, so the browser keeps the retry token until it closes
    return attributes  # HttpOnly, SameSite=Strict, and Secure on HTTPS, as for the pending cookie


def _operator_cookie_name(cookie_name: str) -> str:
    """Return an operator cookie name scoped to the validated listening port."""
    portal = current_app.config.get("PORTAL") or {}  # Startup configuration is trusted, never a request header
    return cookie_name_for_port(portal.get("web_port"), cookie_name)  # A missing or invalid port fails closed


def _opaque_token(value: str | None) -> str | None:
    """Return a value only when it has the opaque token shape. Any other value is treated as absent."""
    if value is not None and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):  # Same shape as BrowserIdentity
        return value  # Only a value of the token shape reaches the caller
    return None  # Absent, so no retry runs and no cookie is set from it


def _request_token(cookie_name: str) -> str | None:
    """Return this port's operator cookie from the request, or None when it is absent or not a valid token."""
    return _opaque_token(request.cookies.get(_operator_cookie_name(cookie_name)))  # Validated before any use


def _identity_cookie_name() -> str:
    """Return this portal's identity cookie name, from the validated configured port and never from a request header."""
    return _operator_cookie_name(BrowserIdentity.COOKIE_NAME)  # Identity uses the same port namespace as other cookies


def _request_browser_token() -> str:
    """Return the browser identity of this request from its cookie. Callers check the cookie before they call this."""
    cookie = request.cookies.get(_identity_cookie_name())  # Identity sent by the browser for this port
    if cookie is None or not BrowserIdentity.is_valid(cookie):  # No fallback: a missing identity is a caller error
        raise ValueError("browser identity cookie is missing or invalid")  # Fixed message, no value echoed
    return cookie  # The identity the browser holds


def _identity_cookie_attributes(secure: bool) -> dict[str, Any]:
    """Return the cookie flags for the browser identity. HttpOnly and SameSite=Strict, Secure on HTTPS only."""
    return {
        "key": _identity_cookie_name(),  # Cookie name for this port, which the portal reads back
        "httponly": True,  # Scripts in the page cannot read the identity
        "samesite": "Strict",  # The browser withholds the cookie on cross-site requests
        "secure": secure,  # Set only when the request is HTTPS
        "path": "/",  # Same path for set and delete
    }


class OperatorSignInHandler:
    """Runs one sign-in POST in a fixed order: transport, input, limits, pending second factor, and reply."""

    def __init__(
        self,
        service: OperatorSessionService,
        throttle: LoginThrottle,
        pending: PendingSignInStore,
        attempts: AttemptTable | None = None,
    ) -> None:
        """Bind the handler to the session service, the attempt limits, the pending store, and the attempt registry."""
        self._service = service  # Opens and ends the operator sessions
        self._throttle = throttle  # Reserves attempts for each login name and client address
        self._pending = pending  # Holds the pending second-factor records
        self._attempts = attempts if attempts is not None else AttemptTable()  # Browser-bound attempts
        service.register_pending(pending)  # Removed records release their open workers through the service

    def sign_in(self) -> tuple[Response, int]:
        """Handle one login POST from the first check to the reply."""
        if not _has_protected_transport():  # Transport is checked first, before any worker or record
            logger.info("Operator sign-in refused: insecure transport from a non-loopback peer")  # Reason only
            return self._render(_Reply(REASON_TRANSPORT_INSECURE))  # No cookie and no worker
        if self._has_live_session(_request_token(SESSION_COOKIE_NAME)):  # A working session is never replaced
            logger.info("Operator sign-in refused: this browser already holds a live session")  # Reason only
            return self._render(_Reply(REASON_ALREADY_SIGNED_IN))  # Sign-out is required first, nothing is closed
        email = request.form.get("email") or ""  # Login email from the form
        password = request.form.get("password") or ""  # Password from the form, never logged
        two_factor = request.form.get("two_factor") or None  # Optional code, empty means none
        cloud = request.form.get("cloud") or ""  # Selected cloud, checked against the catalog
        token = _request_token(PENDING_COOKIE_NAME)  # This port's pending sign-in token
        refusal = _form_refusal(email, password, two_factor)  # Shape checks before any state changes
        if refusal is not None:  # A malformed form changes no state
            return self._render(_Reply(refusal))  # Fixed reason only
        if not OperatorCloudCatalog.accepts(cloud):  # Exact catalog host only, no fallback region
            logger.info("Operator sign-in refused: the selected cloud is not in the catalog")  # Reason only
            if not self._end_pending(token):  # The cloud refusal still needs the earlier cleanup to finish
                return self._render(_Reply(REASON_CLEANUP_FAILED, clear_pending=token is not None))
            return self._render(_Reply(REASON_CLOUD_REJECTED, clear_pending=token is not None))
        return self._after_checks(SignInFields(email.strip(), password, two_factor, cloud), token)

    def _has_live_session(self, token: str | None) -> bool:
        """Return True only when the session cookie resolves to a live session. Read-only for a working session."""
        if not token:  # No cookie means no session to protect
            return False  # A sign-in may proceed
        return self._service.status(token).get("signed_in") is True  # Expired or unknown tokens report False

    def _after_checks(self, fields: SignInFields, token: str | None) -> tuple[Response, int]:
        """Register this browser's attempt first, so a sign-out can cancel it, then apply the checks and run it."""
        if not BrowserIdentity.is_valid(request.cookies.get(_identity_cookie_name())):  # No identity, no binding
            logger.info("Operator sign-in refused: the browser identity is missing or invalid")  # Reason only
            return self._render(_Reply(REASON_BROWSER_IDENTITY_MISSING))  # Refused before any worker or record
        attempt = self._attempts.begin(_request_browser_token())  # Registered before any check can block
        if attempt is None:  # The table of in-flight attempts is full, so nothing starts
            return self._render(_Reply(REASON_BUSY))  # Retry later, the cookie is unchanged
        try:  # The attempt ends after the reply is built, so a sign-out can still reach its state
            return self._checked_attempt(fields, token, attempt)
        finally:  # Runs after success, refusal, and error alike
            self._attempts.end(attempt)  # Remove the attempt from the in-flight table

    def _checked_attempt(self, fields: SignInFields, token: str | None, attempt: SignInAttempt) -> tuple[Response, int]:
        """Apply the login-name refusal and the attempt limits to a registered attempt, then run it."""
        digest = name_digest(fields.email)  # Table key for the login name, never the raw email
        if self._pending.is_name_locked(digest):  # Refused for the second-factor window
            logger.info("Operator sign-in refused: the login name is in the second-factor window")  # Reason only
            if not self._end_pending(token):  # The earlier challenge is still open, so the lock reply reports it
                return self._render(_Reply(REASON_CLEANUP_FAILED, clear_pending=True))
            return self._render(_Reply(REASON_SECOND_FACTOR_LIMITED, clear_pending=True))
        address = address_digest(socket_peer_address(request.environ))  # Socket peer, never a forwarded header
        with self._throttle.attempt(digest, address) as ticket:  # Reserves both limits, or refuses
            if ticket is None:  # Either limit is reached, so no worker starts
                return self._render(_Reply(REASON_RATE_LIMITED))  # Fixed reason only
            return self._attempt(fields, digest, token, ticket, attempt)

    def _attempt(
        self,
        fields: SignInFields,
        digest: str,
        token: str | None,
        ticket: AttemptTicket,
        attempt: SignInAttempt,
    ) -> tuple[Response, int]:
        """Route the attempt to the code step or the password step, from the pending record that matches this form."""
        pending, cleanup_complete = self._matching_pending(token, digest, fields.cloud)  # Live record for this browser
        if not cleanup_complete:  # A removed record still holds its challenge, so the reply reports it
            return self._render(_Reply(REASON_CLEANUP_FAILED, clear_pending=True))
        if fields.two_factor is None:  # No code means the password step, which may open a challenge
            return self._password_step(fields, digest, token, ticket, pending is not None, attempt)  # Password only
        if pending is None:  # A code without a live challenge never reaches Mist
            logger.info("Second-factor code refused, because no live challenge matches this browser")  # Event only
            ticket.outcome = AttemptOutcome.NEUTRAL  # Nothing was sent, so nothing is counted
            return self._render(_Reply(REASON_SESSION_NOT_FOUND, clear_pending=token is not None))  # Start again
        return self._code_step(fields, token, ticket, attempt)  # The open challenge finishes with the code only

    def _matching_pending(self, token: str | None, digest: str, cloud: str) -> tuple[PendingSignIn | None, bool]:
        """Return the live record when it matches, and whether every cleanup this lookup caused is complete."""
        pending = self._pending.find(token)  # Expired and unknown tokens resolve to None
        if pending is None:  # No live record, possibly because find expired it and its release failed
            return None, not self._pending.cleanup_open(token)  # Open cleanup for this browser is a failure
        if pending.name_digest == digest and pending.cloud == cloud:  # Same login name and same cloud
            return pending, True  # The sign-in continues
        logger.info("Pending sign-in did not match the form, so it was removed")  # Event only
        return None, self._end_pending(token)  # A different name or cloud starts a new attempt

    def _password_step(
        self,
        fields: SignInFields,
        digest: str,
        token: str | None,
        ticket: AttemptTicket,
        pending_present: bool,
        attempt: SignInAttempt,
    ) -> tuple[Response, int]:
        """Reserve one pending slot, then run the password step. The slot is released on every path."""
        if not attempt.is_current(self._attempts):  # A sign-out cancelled this request before the worker call
            logger.info("Operator password sign-in cancelled by sign-out before Mist was called")  # Event only
            ticket.outcome = AttemptOutcome.NEUTRAL  # Nothing was sent, so nothing is counted
            return self._render(_Reply(REASON_SESSION_NOT_FOUND, clear_pending=token is not None))  # Start again
        slot = self._pending.reserve_slot()  # Held before any worker starts, so a full table opens no worker
        if slot is None:  # The table is full, so Mist is never called and no worker is created
            logger.info("Operator password sign-in refused: pending sign-in capacity reached before Mist was called")
            ticket.outcome = AttemptOutcome.NEUTRAL  # Nothing was sent, so nothing is counted
            return self._render(_Reply(REASON_WORKER_LIMIT, clear_pending=False))  # Fixed reason, live record kept
        try:  # The slot is released on success, refusal, and error alike
            return self._password_step_reserved(fields, digest, token, ticket, pending_present, attempt, slot)
        finally:  # Runs after the reply is built, so an unused slot is always given back
            self._pending.release_slot(slot)  # A slot used by a record or a release does nothing here

    def _password_step_reserved(
        self,
        fields: SignInFields,
        digest: str,
        token: str | None,
        ticket: AttemptTicket,
        pending_present: bool,
        attempt: SignInAttempt,
        slot: PendingSlot,
    ) -> tuple[Response, int]:
        """Run the password step under a reserved slot. A challenge keeps its worker open, and the reply says so."""
        logger.info("Operator password sign-in started")  # Before the worker call, no identity logged
        step = self._service.begin_sign_in(fields.email, fields.password, cloud_host=fields.cloud)  # Explicit host
        opened = step.opened  # The authenticated session, or the fixed refusal reason
        logger.debug("Operator password sign-in finished with reason %s", opened.reason)  # Reason only
        ticket.outcome = _outcome_for(opened, code_sent=False)  # Count the result against the limits
        if opened.ok:  # Mist accepted the password with no second factor
            return self._commit_session(opened, token, ticket, attempt)  # Session kept only if still current
        if step.retry_token is not None:  # A failed worker release is kept under a browser-bound handle
            return self._render(
                _Reply(
                    REASON_CLEANUP_FAILED,
                    clear_pending=token is not None and not pending_present,
                    unbound_token=step.retry_token,
                )
            )  # The handle is the only value set, and it never authenticates
        if step.challenge is not None:  # Mist asked for a code, and the worker waits on this browser's record
            if pending_present and not self._end_pending(token):  # The earlier challenge is still open
                self._release_unrecorded(step.challenge, token, slot)  # The new worker must not stay open either
                return self._render(_Reply(REASON_CLEANUP_FAILED, clear_pending=True))  # Cleanup is reported
            return self._commit_challenge(step.challenge, digest, fields.cloud, ticket, attempt, slot)  # Record it
        stale = token is not None and not pending_present  # A cookie with no live record is cleared
        return self._render(_Reply(opened.reason, clear_pending=stale))  # Reason from the worker

    def _commit_session(
        self,
        opened: OpenedSession,
        token: str | None,
        ticket: AttemptTicket,
        attempt: SignInAttempt,
    ) -> tuple[Response, int]:
        """Hand a verified session to the browser, or close it when a sign-out cancelled the request first."""
        if not attempt.record_session(  # Recorded only while still current, with the service lifetime as the bound
            self._attempts, opened.token or "", lifetime=timedelta(seconds=self._service.session_ttl_seconds)
        ):
            logger.info("Operator sign-in cancelled by sign-out while the password ran, so its session will close")
            ticket.outcome = AttemptOutcome.NEUTRAL  # A cancelled sign-in is not a credential failure
            released, cleanup_token = self._release_unreceived_session(opened.token)
            pending_ended = self._end_pending(token)  # Any pending record of this browser ends too
            if not released or not pending_ended:  # The session or the cleanup may be open, so no success is reported
                return self._render(
                    _Reply(
                        REASON_CLEANUP_FAILED,
                        clear_pending=token is not None,
                        session_cleanup_token=cleanup_token,
                    )
                )
            return self._render(_Reply(REASON_SESSION_NOT_FOUND, clear_pending=token is not None))  # Start again
        if not self._end_pending(token):  # An earlier challenge is still open, so the session is not handed out
            _, cleanup_token = self._release_unreceived_session(opened.token)
            return self._render(
                _Reply(
                    REASON_CLEANUP_FAILED,
                    clear_pending=token is not None,
                    session_cleanup_token=cleanup_token,
                )
            )  # Cleanup is reported
        return self._render(
            _Reply(
                REASON_AUTHENTICATED,
                session_token=opened.token,
                session_ttl=_session_lifetime(opened),
                clear_pending=True,
            )
        )

    def _commit_challenge(
        self,
        challenge: OperatorChallenge,
        digest: str,
        cloud: str,
        ticket: AttemptTicket,
        attempt: SignInAttempt,
        slot: PendingSlot,
    ) -> tuple[Response, int]:
        """Issue the pending record for an open challenge, or end it when a sign-out cancelled the request."""
        try:  # The reserved slot is the record, so this only fails when the table was changed by a bug
            new_token = attempt.record_pending(
                self._attempts, lambda: self._pending.issue(digest, cloud, challenge, slot=slot)
            )
        except PendingCapacityError:  # The slot was not usable, so this challenge is released now
            logger.info("Operator sign-in refused: pending sign-in capacity reached")  # Event only
            ticket.outcome = AttemptOutcome.NEUTRAL  # Nothing is counted against the login name
            kept = self._release_unrecorded(challenge, None, slot)  # Release now, or keep it under a retry token
            if kept is not None:  # The worker may still run, so its token is handed to the browser
                return self._render(_Reply(REASON_CLEANUP_FAILED, pending_token=kept))  # Cleanup is reported
            return self._render(_Reply(REASON_WORKER_LIMIT, clear_pending=True))  # Fixed capacity reason
        if new_token is None:  # Cancelled before the record was issued, so nothing reaches the browser
            logger.info("Operator sign-in cancelled by sign-out while the password ran, so its challenge will close")
            ticket.outcome = AttemptOutcome.NEUTRAL  # A cancelled sign-in is not a credential failure
            kept = self._release_unrecorded(challenge, None, slot)  # The worker and its folder end here, or are kept
            if kept is not None:  # The worker may still run, so the reply must not say that it ended
                return self._render(_Reply(REASON_CLEANUP_FAILED, pending_token=kept))  # Cleanup is reported
            return self._render(_Reply(REASON_SESSION_NOT_FOUND, clear_pending=True))  # Start again, cookie cleared
        return self._render(_Reply(REASON_MFA_REQUIRED, pending_token=new_token))  # Set the new pending cookie

    def _release_unrecorded(self, challenge: OperatorChallenge, token: str | None, slot: PendingSlot) -> str | None:
        """End a challenge that no record holds. Return None when it ended, or the token that keeps its open release.

        A failed release uses the reserved slot, so the retained release stays inside the table bound.
        """
        if self._release_challenge(challenge):  # The worker and its folder ended
            return None  # Nothing is open
        return self._pending.hold_challenge(token, challenge, slot)  # Kept for a retry under this browser's token

    def _code_step(
        self,
        fields: SignInFields,
        token: str | None,
        ticket: AttemptTicket,
        attempt: SignInAttempt,
    ) -> tuple[Response, int]:
        """Finish the open challenge with the code, and reply for the result."""
        if not attempt.is_current(self._attempts):  # A sign-out cancelled this request before Mist was called
            logger.info("Operator second-factor sign-in cancelled by sign-out before Mist was called")  # Event only
            ticket.outcome = AttemptOutcome.NEUTRAL  # Nothing was sent, so nothing is counted
            return self._render(_Reply(REASON_SESSION_NOT_FOUND, clear_pending=True))  # Start again
        result = self._run_code(fields, token, ticket)  # Releases its code slot before returning
        if result is None:  # Another code attempt holds the slot, so nothing was sent
            return self._render(_Reply(REASON_BUSY))  # The challenge stays open, so the cookie is kept
        opened, code_ticket = result  # The worker reply and the code slot state after the release
        if opened.retry_token is not None:  # The worker release is kept, so the browser holds only the handle
            return self._render(_Reply(REASON_CLEANUP_FAILED, clear_pending=True, unbound_token=opened.retry_token))
        if opened.ok:  # The code passed, and the session now owns the challenge
            return self._verified_code_reply(opened, attempt, ticket)  # Keep the session, or close it when cancelled
        return self._refused_code_reply(opened, code_ticket, token)  # The challenge stays open, or it ended

    def _verified_code_reply(
        self,
        opened: OpenedSession,
        attempt: SignInAttempt,
        ticket: AttemptTicket,
    ) -> tuple[Response, int]:
        """Keep the verified session for the browser, or close it when a sign-out cancelled this request."""
        if not attempt.record_session(  # Sign-out cancelled it during the code, with the service lifetime bound
            self._attempts, opened.token or "", lifetime=timedelta(seconds=self._service.session_ttl_seconds)
        ):
            logger.info("Operator sign-in cancelled by sign-out while the code ran, so its session will close")
            ticket.outcome = AttemptOutcome.NEUTRAL  # A cancelled sign-in is not a credential failure
            released, cleanup_token = self._release_unreceived_session(opened.token)
            if not released:  # The session may still be live, so the reply must not say that it ended
                return self._render(
                    _Reply(
                        REASON_CLEANUP_FAILED,
                        clear_pending=True,
                        session_cleanup_token=cleanup_token,
                    )
                )
            return self._render(_Reply(REASON_SESSION_NOT_FOUND, clear_pending=True))  # Start again
        return self._render(
            _Reply(
                REASON_AUTHENTICATED,
                session_token=opened.token,
                session_ttl=_session_lifetime(opened),
                clear_pending=True,
            )
        )

    def _refused_code_reply(
        self,
        opened: OpenedSession,
        code_ticket: CodeAttempt,
        token: str | None,
    ) -> tuple[Response, int]:
        """Reply for a refused code: the limit, a sign-out or expiry, an unconfirmed code, or a worker reason."""
        if code_ticket.limit_reached:  # This wrong code was the last one allowed
            if self._pending.cleanup_open(token):  # The ended challenge still holds its worker, so cleanup is reported
                return self._render(_Reply(REASON_CLEANUP_FAILED, clear_pending=True))
            return self._render(_Reply(REASON_SECOND_FACTOR_LIMITED, clear_pending=True))  # Cookie cleared
        if opened.reason == REASON_CODE_NOT_CONFIRMED and code_ticket.retired:  # Sign-out or expiry ended it mid-code
            return self._render(_Reply(REASON_SESSION_NOT_FOUND, clear_pending=True))  # Sign-in starts again
        if opened.reason == REASON_CODE_NOT_CONFIRMED:  # The code is unconfirmed, and the challenge stays open
            return self._render(_Reply(REASON_CODE_NOT_CONFIRMED))  # The cookie stays as it is
        return self._render(_Reply(opened.reason, clear_pending=True))  # The challenge ended with its worker reason

    def _run_code(
        self,
        fields: SignInFields,
        token: str | None,
        ticket: AttemptTicket,
    ) -> tuple[OpenedSession, CodeAttempt] | None:
        """Send the code on the open challenge under one code slot. Return None when the slot is refused."""
        with self._pending.code_attempt(token) as code_ticket:  # Reserves the slot or yields None
            if code_ticket is None:  # Limit or a running attempt holds the slot
                ticket.outcome = AttemptOutcome.NEUTRAL  # Nothing was sent, so nothing is counted
                return None  # The caller replies busy and keeps the challenge
            logger.info("Operator second-factor sign-in started")  # Before the worker call, no code logged
            challenge = code_ticket.challenge  # The open challenge that the record holds
            if not isinstance(challenge, OperatorChallenge):  # A record without its worker cannot finish
                self._pending.retire_attempt(code_ticket)  # End the record, released when this attempt ends
                ticket.outcome = AttemptOutcome.FAILURE  # A broken record counts as one refused attempt
                return OpenedSession(False, REASON_WORKER_UNAVAILABLE), code_ticket  # Fixed reason only
            try:  # The service ends the challenge itself when the call raises
                opened = self._service.complete_sign_in(challenge, fields.two_factor or "")  # Code only
            except BaseException as error:  # Interrupts too, so the record never keeps a finished worker
                logger.error("Operator second-factor check was interrupted by %s", type(error).__name__)  # Type only
                # The owner outcome is unknown after an interrupt, so the release stays open for a retry
                self._pending.forget_ended(code_ticket, released=False)  # Forget the record, and keep the release open
                raise  # The caller sees the original error
            logger.debug("Operator second-factor sign-in finished with reason %s", opened.reason)  # Reason only
            if opened.retry_token is not None:  # The worker release is kept under a browser-bound handle
                self._pending.forget_ended(code_ticket, released=True)  # The record no longer owns the worker
                ticket.outcome = AttemptOutcome.NEUTRAL  # Cleanup cannot confirm whether the code was valid
                return opened, code_ticket  # The caller replies with the handle, never a session
            ticket.outcome = _outcome_for(opened, code_sent=True)  # Count the result against the limits
            code_ticket.wrong = (
                opened.reason == REASON_CODE_NOT_CONFIRMED
            )  # Each unconfirmed code counts toward the limit
            if opened.ok:  # The code passed, so the session may keep the worker only if the sign-in still stands
                return self._commit_verified(opened, code_ticket, ticket), code_ticket
            if (
                opened.reason != REASON_CODE_NOT_CONFIRMED
            ):  # The service already ended the challenge, so no second release
                # A cleanup failure from the service means the challenge may still be open
                ended = opened.reason != REASON_CLEANUP_FAILED  # True only when the service released the worker
                self._pending.forget_ended(code_ticket, released=ended)  # Forget the record, and keep an open release
            return opened, code_ticket  # The record is handled, and the reply uses the worker reason

    def _commit_verified(self, opened: OpenedSession, code_ticket: CodeAttempt, ticket: AttemptTicket) -> OpenedSession:
        """Keep a verified session only when its sign-in was not removed while the code ran. Otherwise close it."""
        if self._pending.commit_transfer(code_ticket):  # Atomic check, and the session now owns the worker
            return opened  # The browser receives this session
        logger.info("Operator sign-in ended while the code ran, so its new session will close")  # Event only
        ticket.outcome = AttemptOutcome.NEUTRAL  # A removed sign-in is not a credential failure
        try:  # The session holds the worker, so closing it releases the worker and its folder
            self._service.close(opened.token)  # Closes the session that nobody will receive
        except OperatorCleanupError as error:  # The cleanup did not complete
            logger.error("Closing a session of an ended sign-in failed with %s", type(error).__name__)  # Type only
            self._pending.forget_ended(code_ticket, released=False)  # The worker may still be open, so keep it tracked
            return OpenedSession(False, REASON_CLEANUP_FAILED)  # Report the incomplete release
        self._pending.forget_ended(code_ticket, released=True)  # The session close released the worker and folder
        return OpenedSession(False, REASON_SESSION_NOT_FOUND)  # Fixed reason, no token

    def identity(self) -> tuple[Response, int]:
        """Bind this browser to one identity. The server issues the cookie value, and it never writes a posted value.

        A browser that holds no identity cookie receives an identity that the server issues, and the page stores it.
        A posted value that equals the cookie is accepted without a cookie write. A different cookie is refused, and
        nothing changes, because that cookie may belong to another origin or port that shares the host.
        """
        posted = _opaque_token(request.form.get("identity"))  # Shape check only, the posted value is never written
        if posted is None:  # Missing or malformed identity is refused before any cookie
            logger.info("Browser identity handshake refused: the identity field is missing or invalid")  # Event only
            return self._identity_reply("invalid_input", 400)  # Fixed reason, no value echoed
        held = request.cookies.get(_identity_cookie_name())  # Identity the browser already holds for this port
        if held is None:  # No cookie, so the server issues the identity
            logger.info("Browser identity issued: the browser held no identity cookie")  # Event only, no value logged
            return self._issued_identity_reply(BrowserIdentity.new_token())  # Server-owned, never the posted value
        if held != posted:  # Another identity is set, so nothing is replaced
            logger.info("Browser identity handshake refused: this browser holds a different identity")  # Event only
            return self._identity_reply("browser_identity_conflict", 409)  # Fail closed, cookie unchanged
        logger.info("Browser identity handshake accepted")  # Event only, no identity logged
        return self._identity_reply("identity_ready", 200)  # The cookie already holds this identity, so none is written

    def _identity_reply(self, reason: str, status: int) -> tuple[Response, int]:
        """Build a handshake reply with fixed fields only. This reply never writes an identity cookie."""
        body = jsonify({"ok": reason == "identity_ready", "reason": reason})  # Fixed fields only
        return body, status  # The status describes the reason only

    def _issued_identity_reply(self, issued: str) -> tuple[Response, int]:
        """Build the reply for a new identity. The cookie and the page receive the same server-issued value."""
        body = jsonify({"ok": True, "reason": "identity_ready", "identity": issued})  # The page stores this value
        body.set_cookie(  # Same flags as the other operator cookies, from one helper
            value=issued,  # Issued by the server, so no request value reaches the cookie
            **_identity_cookie_attributes(request.is_secure),  # Secure only when this request is HTTPS
        )
        return body, 200  # Accepted, with the issued identity

    def sign_out(self) -> tuple[Response, int]:
        """End the session, pending sign-in, and every request in flight for this browser, then clear both cookies."""
        secure = request.is_secure  # Same Secure rule as the cookies that were set
        cancelled = self._attempts.cancel(request.cookies.get(_identity_cookie_name()))  # Stale requests drop state
        cookie_session = _request_token(SESSION_COOKIE_NAME)  # This port's session token
        cookie_cleanup = _request_token(SESSION_CLEANUP_COOKIE_NAME)  # Earlier failed release for this port
        handles: list[str | None] = [cookie_cleanup]  # Retry handles for every session that stays open
        cleaned = self._retry_handle(cookie_cleanup)  # The browser's own earlier failure runs again first
        cookie_unbound = _request_token(UNBOUND_COOKIE_NAME)  # Earlier failed worker release for this port
        unbound_done = self._service.retry_unbound(cookie_unbound)  # The unbound worker is released again first
        cleaned = unbound_done and cleaned  # An open unbound release is cleanup not yet complete
        cleaned = self._close_session(cookie_session, handles) and cleaned  # Explicit cleanup result
        cleaned = self._close_cancelled_sessions(cancelled, cookie_session, handles) and cleaned  # Every other session
        browser_tokens: list[str | None] = [
            _request_token(PENDING_COOKIE_NAME),
            *cancelled.pending_tokens,
        ]  # Pending records from this port and this browser's cancelled requests
        pending_done, kept = self._finish_pending(browser_tokens)  # This browser's records, and the open cleanup token
        cleaned = pending_done and cleaned  # A kept token means cleanup is still open, so it is not reported done
        session_handle = self._service.consolidate_retained(handles)  # Failed session releases keep one handle
        cleaned = session_handle is None and cleaned  # A kept session handle is open cleanup, so not reported done
        reason = REASON_LOGGED_OUT if cleaned else REASON_CLEANUP_FAILED  # Fixed reason for the browser
        response = jsonify({"ok": cleaned, "reason": reason})  # No detail from the cleanup error
        self._set_session_cookies(response, secure, session_handle)  # The session is always cleared
        self._set_pending_cookie(response, secure, kept)  # Kept only while its cleanup is open
        self._clear_unbound_cookie(response, secure, cookie_unbound, unbound_done)  # Cleared unless its release is open
        return response, (200 if cleaned else LOGIN_STATUS_BY_REASON[REASON_CLEANUP_FAILED])  # Status per outcome

    def _close_cancelled_sessions(
        self,
        cancelled: CancelledAttempts,
        cookie_session: str | None,
        handles: list[str | None],
    ) -> bool:
        """Close each session that a cancel took back, except the cookie session, which the caller already closed."""
        cleaned = True  # Nothing has failed yet
        for session_token in dict.fromkeys(cancelled.session_tokens):  # Each distinct session token once
            if session_token == cookie_session:  # The cookie session was closed above, so it is not closed again
                continue  # Already handled
            cleaned = self._release_session(session_token, handles) and cleaned  # Every other session is attempted
        return cleaned  # False when any release stayed open

    def _finish_pending(self, browser_tokens: list[str | None]) -> tuple[bool, str | None]:
        """End this browser's pending records. Return whether all are done, and the token of any open cleanup."""
        cleaned = True  # Nothing has failed yet
        for pending_token in browser_tokens:  # This browser's pending records only, the cookie one included
            cleaned = self._end_pending(pending_token) and cleaned  # Ends the record and retries its own release
        kept = self._pending.consolidate_cleanup(browser_tokens)  # Open releases of this browser move under one token
        return kept is None and cleaned, kept  # Done only when nothing is open and every record ended

    @staticmethod
    def _set_session_cookies(response: Response, secure: bool, session_handle: str | None) -> None:
        """Clear the session cookie, and keep the cleanup cookie only while a failed session release is open."""
        response.delete_cookie(
            _operator_cookie_name(SESSION_COOKIE_NAME), path="/", secure=secure, httponly=True, samesite="Strict"
        )  # Remove only this port's session
        if session_handle is None:  # No failed session release is left for this browser
            response.delete_cookie(
                _operator_cookie_name(SESSION_CLEANUP_COOKIE_NAME),
                path="/",
                secure=secure,
                httponly=True,
                samesite="Strict",
            )  # Remove only this port's cleanup handle
            return  # Nothing else to set for the session
        cleanup_attributes = _kept_cookie_attributes(secure, SESSION_CLEANUP_COOKIE_NAME)  # No fixed retry expiry
        response.set_cookie(value=session_handle, **cleanup_attributes)  # Release-only, never restores a session

    @staticmethod
    def _set_pending_cookie(response: Response, secure: bool, kept: str | None) -> None:
        """Clear the pending cookie, or keep the token of an open cleanup so a repeated sign-out retries it."""
        if kept is None:  # Nothing is open, so the pending cookie is cleared
            response.delete_cookie(
                _operator_cookie_name(PENDING_COOKIE_NAME),
                path="/",
                secure=secure,
                httponly=True,
                samesite="Strict",
            )  # Remove only this port's pending challenge
            return  # Nothing else to set for the pending record
        response.set_cookie(
            value=kept,
            **_kept_cookie_attributes(secure, PENDING_COOKIE_NAME),
        )  # Never a session token

    @staticmethod
    def _clear_unbound_cookie(
        response: Response,
        secure: bool,
        cookie_unbound: str | None,
        unbound_done: bool,
    ) -> None:
        """Clear the unbound cookie once its release is done. While the release stays open, no cookie is written.

        The browser already holds an open handle with the same attributes, so the server does not send it again.
        """
        if cookie_unbound is None or unbound_done:  # Nothing is open under the unbound handle, so its cookie is cleared
            response.delete_cookie(  # Removes this port's unbound handle with the flags that set it
                _operator_cookie_name(UNBOUND_COOKIE_NAME),  # Name scoped to this port
                path="/",  # Same path as the cookie that was set
                secure=secure,  # Same Secure rule as the cookie that was set
                httponly=True,  # Same HttpOnly rule as the cookie that was set
                samesite="Strict",  # Same SameSite rule as the cookie that was set
            )  # The browser drops the handle

    def _end_pending(self, token: str | None) -> bool:
        """End one pending record and retry its open release. Return False while that token's cleanup is open."""
        return self._pending.discard(token) is CleanupStatus.COMPLETE  # Explicit, never a silent success

    def _release_session(self, token: str | None, handles: list[str | None] | None = None) -> bool:
        """Close a session that no browser will receive. Return False when its cleanup failed.

        A failed close adds its retry handle to ``handles`` when the caller collects them.
        """
        try:  # The worker and its folder end here, and a failing close is logged by type
            self._service.close(token)  # Owner cleanup stops the worker and removes its folder
        except (
            Exception
        ) as error:  # pylint: disable=broad-exception-caught  # Only the type is logged, never the detail
            logger.error("Operator cancelled session cleanup failed with %s", type(error).__name__)  # Type only
            if handles is not None:  # The caller keeps the handle so the browser can retry the release
                handles.append(getattr(error, "retry_token", None))  # Release-only handle, or None
            return False  # The caller reports the incomplete release
        return True  # The session is closed

    def _release_unreceived_session(self, token: str | None) -> tuple[bool, str | None]:
        """Close a session that the browser will not receive and retain a retry handle if cleanup fails."""
        handles = [_request_token(SESSION_CLEANUP_COOKIE_NAME)]  # Existing failures stay reachable beside the new one
        released = self._release_session(token, handles)  # Close the session before returning a refusal
        cleanup_token = (  # Preserve old and new handles only while cleanup remains open
            self._service.consolidate_retained(handles) if not released else None
        )
        return released, cleanup_token  # The caller reports cleanup and preserves any open handle

    def _release_challenge(self, challenge: OperatorChallenge) -> bool:
        """End a challenge that no pending record holds. Return False when its cleanup failed."""
        try:  # The worker and its folder end here
            self._service.release_challenge(challenge)  # Owner release, the same one the store uses
        except (
            Exception
        ) as error:  # pylint: disable=broad-exception-caught  # Only the type is logged, never the detail
            logger.error("Operator cancelled challenge cleanup failed with %s", type(error).__name__)  # Type only
            return False  # The caller reports the incomplete release
        return True  # The challenge is ended

    def _close_session(self, token: str | None, handles: list[str | None]) -> bool:
        """Close the session for a token. Return False when the owner cleanup reported an incomplete release.

        A failed close adds its retry handle to ``handles``, so the browser can retry the release.
        """
        logger.info("Operator sign-out started")  # Before the cleanup, no token logged
        try:  # Any close failure must still end in cleared cookies and an explicit reply
            self._service.close(token)  # Unknown tokens do nothing
        except (
            Exception
        ) as error:  # pylint: disable=broad-exception-caught  # Only the type is logged, never the detail
            logger.error("Operator sign-out cleanup failed with %s", type(error).__name__)  # Type only
            handles.append(getattr(error, "retry_token", None))  # Kept for the browser's retry, or None
            return False  # The caller replies with cleanup_failed
        logger.info("Operator sign-out completed")  # Event only
        return True  # Every release step finished

    def _retry_handle(self, handle: str | None) -> bool:
        """Run the browser's earlier failed session release again. Return False while that release is still open."""
        if handle is None:  # No handle means no earlier failure for this browser
            return True  # Nothing to retry
        return self._service.retry_close(handle)  # Release-only, and the handle stays until it completes

    def _render(self, reply: _Reply) -> tuple[Response, int]:
        """Build the JSON body, the cookies, and the status for one reply."""
        secure = request.is_secure  # Secure only when the request is HTTPS
        body = jsonify({"ok": reply.reason in OK_REASONS, "reason": reply.reason})  # Fixed fields only
        if reply.session_token is not None:  # A verified login sets the session cookie
            lifetime = reply.session_ttl if reply.session_ttl is not None else self._service.session_ttl_seconds
            body.set_cookie(  # The cookie holds only the opaque token
                value=reply.session_token,
                **session_cookie_attributes(
                    lifetime,
                    secure=secure,
                    cookie_name=_operator_cookie_name(SESSION_COOKIE_NAME),
                ),
            )
        if reply.pending_token is not None:  # A new pending sign-in sets the pending cookie
            token_attributes = (  # A cleanup token has no lifetime, so the browser keeps it for its retry
                _kept_cookie_attributes(secure, PENDING_COOKIE_NAME)
                if reply.reason == REASON_CLEANUP_FAILED
                else pending_cookie_attributes(
                    int(PENDING_LIFETIME.total_seconds()),
                    secure=secure,
                    cookie_name=_operator_cookie_name(PENDING_COOKIE_NAME),
                )
            )
            body.set_cookie(value=reply.pending_token, **token_attributes)  # Lifetime matches the pending record
        if reply.clear_pending:  # The pending cookie is no longer valid, unless an open cleanup still needs it
            kept = self._pending.consolidate_cleanup(
                [_request_token(PENDING_COOKIE_NAME)]
            )  # Open cleanup for this browser
            if kept is None:  # Nothing is open for this browser
                body.delete_cookie(
                    _operator_cookie_name(PENDING_COOKIE_NAME),
                    path="/",
                    secure=secure,
                    httponly=True,
                    samesite="Strict",
                )  # Remove only this port's pending token
            else:  # The browser keeps one token, so its retry finds the open cleanup
                body.set_cookie(value=kept, **_kept_cookie_attributes(secure, PENDING_COOKIE_NAME))
        status = LOGIN_STATUS_BY_REASON.get(reply.reason, DEFAULT_LOGIN_FAILURE_STATUS)  # Fixed mapping
        if reply.unbound_token is not None:  # A failed worker release sets its own release-only handle
            unbound_attributes = _kept_cookie_attributes(secure, UNBOUND_COOKIE_NAME)  # HttpOnly, no max age
            body.set_cookie(value=reply.unbound_token, **unbound_attributes)  # The handle never authenticates
        if reply.session_cleanup_token is not None:  # A failed session release has a separate retry-only cookie
            cleanup_attributes = _kept_cookie_attributes(secure, SESSION_CLEANUP_COOKIE_NAME)  # No fixed retry expiry
            body.set_cookie(value=reply.session_cleanup_token, **cleanup_attributes)  # Never restores a session
        return body, status  # The status describes the reason only


def create_operator_blueprint(
    service: OperatorSessionService,
    throttle: LoginThrottle | None,
    pending: PendingSignInStore | None = None,
    attempts: AttemptTable | None = None,
) -> Blueprint:
    """Build the operator blueprint around one session service. Nothing is registered on an app here.

    Raises RegistrationBlocked when no login throttle is supplied, because the portal has no login rate limit.
    ``pending`` is optional. When it is None, a store with the default clock is created.
    ``attempts`` is optional. When it is None, a registry with the default size is created.
    """
    if throttle is None:  # No throttle means no limit on password guessing, so refuse to build the routes
        raise RegistrationBlocked("login rate limiting is required before the operator blueprint can be registered")
    handler = OperatorSignInHandler(
        service,
        throttle,
        pending if pending is not None else PendingSignInStore(),
        attempts,
    )
    blueprint = Blueprint("operator_auth", __name__, url_prefix="/operator")  # Routes under /operator only
    blueprint.after_request(_no_store)  # Every response from this blueprint is marked no-store

    @blueprint.post("/login")
    def login() -> tuple[Response, int]:
        """Verify one operator. Set the session cookie on success, or the pending cookie for a second factor."""
        return handler.sign_in()  # All checks and the reply are in the handler

    @blueprint.post(BROWSER_IDENTITY_PATH)
    def identity() -> tuple[Response, int]:
        """Bind this browser to one identity, issued by the server when the browser holds none."""
        return handler.identity()  # The handshake rules are in the handler

    @blueprint.post("/logout")
    def logout() -> tuple[Response, int]:
        """End the session and any pending sign-in, then clear both cookies."""
        return handler.sign_out()  # Cookies and records are handled in the handler

    return blueprint  # Caller registers it on an app, after the owner releases the portal
