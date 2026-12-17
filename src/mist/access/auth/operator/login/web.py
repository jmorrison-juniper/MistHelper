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
from typing import Protocol

from flask import Blueprint, Response, jsonify, request

from src.mist.access.auth.operator.login.clouds import OperatorCloudCatalog
from src.mist.access.auth.operator.login.login_policy import (
    PENDING_COOKIE_NAME,
    PENDING_LIFETIME,
    AttemptOutcome,
    AttemptTicket,
    CodeAttempt,
    FixedWindowLoginThrottle,
    PendingSignIn,
    PendingSignInStore,
    address_digest,
    is_loopback_address,
    name_digest,
    pending_cookie_attributes,
    socket_peer_address,
)
from src.mist.access.auth.operator.sessions.operator_sessions import (
    REASON_BUSY,
    REASON_CLEANUP_FAILED,
    REASON_CLOUD_REJECTED,
    REASON_MSP_EVIDENCE_MISSING,
    REASON_WORKER_LIMIT,
    OpenedSession,
    OperatorSessionService,
)
from src.mist.access.auth.operator.sessions.session_store import (
    SESSION_COOKIE_NAME,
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
REASON_MFA_REJECTED = "mfa_rejected"  # Mist refused the second-factor code
REASON_SECOND_FACTOR_LIMITED = "second_factor_limited"  # The wrong-code limit ended the pending sign-in
REASON_NOT_VERIFIED = "not_verified"  # The identity check failed
REASON_RATE_LIMITED = "rate_limited"  # The name or address attempt limit is reached
REASON_TRANSPORT_INSECURE = "transport_insecure"  # Neither HTTPS nor a loopback socket peer
REASON_TIMEOUT = "timeout"  # The worker missed its deadline
REASON_ALREADY_SIGNED_IN = "already_signed_in"  # This browser holds a live session, so a second sign-in is refused
REASON_WORKER_UNAVAILABLE = "worker_unavailable"  # The worker did not start or exited
OK_REASONS = frozenset({REASON_AUTHENTICATED, REASON_LOGGED_OUT})  # Only these replies carry ok true
LOGIN_STATUS_BY_REASON = {  # HTTP status for each reason a sign-in can return
    REASON_AUTHENTICATED: 200,  # Session created
    REASON_CREDENTIALS_MISSING: 400,  # Empty email or password
    REASON_INVALID_INPUT: 400,  # Field shape or length refused
    REASON_CLOUD_REJECTED: 400,  # Cloud is not in the catalog
    REASON_LOGIN_REJECTED: 401,  # Password refused
    REASON_MFA_REQUIRED: 401,  # Second factor still needed
    REASON_MFA_REJECTED: 401,  # Code refused, and the pending sign-in stays open
    REASON_NOT_VERIFIED: 401,  # Identity check failed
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
    """Return the refusal reason for the form fields, or None when every field is valid."""
    trimmed = email.strip()  # The email is trimmed before every check
    if not trimmed or not password:  # Empty email or password is a missing credential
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


class OperatorSignInHandler:
    """Runs one sign-in POST in a fixed order: transport, input, limits, pending second factor, and reply."""

    def __init__(
        self,
        service: OperatorSessionService,
        throttle: LoginThrottle,
        pending: PendingSignInStore,
    ) -> None:
        """Bind the handler to the session service, the attempt limits, and the pending store."""
        self._service = service  # Opens and ends the operator sessions
        self._throttle = throttle  # Reserves attempts for each login name and client address
        self._pending = pending  # Holds the pending second-factor records

    def sign_in(self) -> tuple[Response, int]:
        """Handle one login POST from the first check to the reply."""
        if not _has_protected_transport():  # Transport is checked first, before any worker or record
            logger.info("Operator sign-in refused: insecure transport from a non-loopback peer")  # Reason only
            return self._render(_Reply(REASON_TRANSPORT_INSECURE))  # No cookie and no worker
        if self._has_live_session(request.cookies.get(SESSION_COOKIE_NAME)):  # A working session is never replaced
            logger.info("Operator sign-in refused: this browser already holds a live session")  # Reason only
            return self._render(_Reply(REASON_ALREADY_SIGNED_IN))  # Sign-out is required first, nothing is closed
        email = request.form.get("email") or ""  # Login email from the form
        password = request.form.get("password") or ""  # Password from the form, never logged
        two_factor = request.form.get("two_factor") or None  # Optional code, empty means none
        cloud = request.form.get("cloud") or ""  # Selected cloud, checked against the catalog
        token = request.cookies.get(PENDING_COOKIE_NAME)  # Browser token of a pending sign-in, if any
        refusal = _form_refusal(email, password, two_factor)  # Shape checks before any state changes
        if refusal is not None:  # A malformed form changes no state
            return self._render(_Reply(refusal))  # Fixed reason only
        if not OperatorCloudCatalog.accepts(cloud):  # Exact catalog host only, no fallback region
            logger.info("Operator sign-in refused: the selected cloud is not in the catalog")  # Reason only
            self._pending.discard(token)  # A refused cloud ends any pending sign-in
            return self._render(_Reply(REASON_CLOUD_REJECTED, clear_pending=token is not None))
        return self._after_checks(SignInFields(email.strip(), password, two_factor, cloud), token)

    def _has_live_session(self, token: str | None) -> bool:
        """Return True only when the session cookie resolves to a live session. Read-only for a working session."""
        if not token:  # No cookie means no session to protect
            return False  # A sign-in may proceed
        return self._service.status(token).get("signed_in") is True  # Expired or unknown tokens report False

    def _after_checks(self, fields: SignInFields, token: str | None) -> tuple[Response, int]:
        """Apply the login-name refusal and the attempt limits, then run the attempt."""
        digest = name_digest(fields.email)  # Table key for the login name, never the raw email
        if self._pending.is_name_locked(digest):  # Refused for the second-factor window
            logger.info("Operator sign-in refused: the login name is in the second-factor window")  # Reason only
            self._pending.discard(token)  # The browser's pending sign-in ends too
            return self._render(_Reply(REASON_SECOND_FACTOR_LIMITED, clear_pending=True))
        address = address_digest(socket_peer_address(request.environ))  # Socket peer, never a forwarded header
        with self._throttle.attempt(digest, address) as ticket:  # Reserves both limits, or refuses
            if ticket is None:  # Either limit is reached, so no worker starts
                return self._render(_Reply(REASON_RATE_LIMITED))  # Fixed reason only
            return self._attempt(fields, digest, token, ticket)

    def _attempt(
        self,
        fields: SignInFields,
        digest: str,
        token: str | None,
        ticket: AttemptTicket,
    ) -> tuple[Response, int]:
        """Choose the password step or the code step, from the pending record that matches this form."""
        pending = self._matching_pending(token, digest, fields.cloud)  # Live record for this browser and name
        if pending is None or fields.two_factor is None:  # No code is sent without a matching challenge
            if pending is None and fields.two_factor is not None:  # A code arrived with no pending challenge
                logger.info("Second-factor code ignored, because no pending sign-in matches this browser")  # Event
            return self._password_step(fields, digest, token, ticket, pending is not None)  # Password only
        return self._code_step(fields, token, ticket)  # Password and code, with the pending record open

    def _matching_pending(self, token: str | None, digest: str, cloud: str) -> PendingSignIn | None:
        """Return the live pending record when it matches the login name and cloud. Remove a mismatch."""
        pending = self._pending.find(token)  # Expired and unknown tokens resolve to None
        if pending is None:  # No live record for this browser
            return None  # Nothing to match
        if pending.name_digest == digest and pending.cloud == cloud:  # Same login name and same cloud
            return pending  # The sign-in continues
        self._pending.discard(token)  # A different name or cloud starts a new attempt
        logger.info("Pending sign-in did not match the form, so it was removed")  # Event only
        return None  # The attempt is new

    def _password_step(
        self,
        fields: SignInFields,
        digest: str,
        token: str | None,
        ticket: AttemptTicket,
        pending_present: bool,
    ) -> tuple[Response, int]:
        """Run the worker login with the password only, and reply for its result."""
        logger.info("Operator password sign-in started")  # Before the worker call, no identity logged
        opened = self._service.open(fields.email, fields.password, None, cloud_host=fields.cloud)  # Explicit host
        logger.debug("Operator password sign-in finished with reason %s", opened.reason)  # Reason only
        ticket.outcome = _outcome_for(opened, code_sent=False)  # Count the result against the limits
        if opened.ok:  # Mist accepted the password with no second factor
            self._pending.discard(token)  # Any pending record is no longer needed
            return self._render(
                _Reply(
                    REASON_AUTHENTICATED,
                    session_token=opened.token,
                    session_ttl=_session_lifetime(opened),
                    clear_pending=True,
                )
            )
        if opened.reason == REASON_MFA_REQUIRED:  # Mist asks for a code, so a pending sign-in opens
            return self._open_second_factor(digest, fields.cloud, pending_present)  # Record and cookie
        stale = token is not None and not pending_present  # A cookie with no live record is cleared
        return self._render(_Reply(opened.reason, clear_pending=stale))  # Reason from the worker

    def _open_second_factor(self, digest: str, cloud: str, pending_present: bool) -> tuple[Response, int]:
        """Create the pending record when none exists, and ask for the password and the code again."""
        if pending_present:  # The record already waits, so its cookie stays as it is
            return self._render(_Reply(REASON_MFA_REQUIRED))  # The cookie is left alone
        new_token = self._pending.issue(digest, cloud)  # A new record for this browser only
        return self._render(_Reply(REASON_MFA_REQUIRED, pending_token=new_token))  # Set the new pending cookie

    def _code_step(self, fields: SignInFields, token: str | None, ticket: AttemptTicket) -> tuple[Response, int]:
        """Run the worker login with the password and the code, and count a wrong code."""
        result = self._run_code(fields, token, ticket)  # Releases its code slot before returning
        if result is None:  # Another code attempt holds the slot, so nothing was sent
            return self._render(_Reply(REASON_BUSY))  # Fixed reason only
        opened, code_ticket = result  # The worker reply and the code slot state after the release
        if opened.ok:  # The code passed, so the pending sign-in is finished
            return self._render(
                _Reply(
                    REASON_AUTHENTICATED,
                    session_token=opened.token,
                    session_ttl=_session_lifetime(opened),
                    clear_pending=True,
                )
            )
        if code_ticket.limit_reached:  # This wrong code was the last one allowed
            return self._render(_Reply(REASON_SECOND_FACTOR_LIMITED, clear_pending=True))  # Cookie cleared
        if code_ticket.wrong:  # Mist refused the code, and the pending sign-in stays open
            return self._render(_Reply(REASON_MFA_REJECTED))  # The cookie stays as it is
        return self._render(_Reply(opened.reason))  # A password refusal keeps the pending sign-in open

    def _run_code(
        self,
        fields: SignInFields,
        token: str | None,
        ticket: AttemptTicket,
    ) -> tuple[OpenedSession, CodeAttempt] | None:
        """Send the password and the code under one code slot. Return None when the slot is refused."""
        with self._pending.code_attempt(token) as code_ticket:  # Reserves the slot or yields None
            if code_ticket is None:  # Limit or a running attempt holds the slot
                ticket.outcome = AttemptOutcome.NEUTRAL  # Nothing was sent, so nothing is counted
                return None  # The caller replies busy
            logger.info("Operator second-factor sign-in started")  # Before the worker call
            opened = self._service.open(  # Password and code, with the explicit catalog host
                fields.email, fields.password, fields.two_factor, cloud_host=fields.cloud
            )
            logger.debug("Operator second-factor sign-in finished with reason %s", opened.reason)  # Reason only
            ticket.outcome = _outcome_for(opened, code_sent=True)  # Count the result against the limits
            code_ticket.wrong = opened.reason in (REASON_MFA_REJECTED, REASON_MFA_REQUIRED)  # Code did not pass
            if opened.ok:  # The pending record is finished on success
                self._pending.discard(token)  # Removed while the slot is still reserved
            return opened, code_ticket  # The release runs after this return and sets limit_reached

    def sign_out(self) -> tuple[Response, int]:
        """End the session and any pending sign-in, then clear both cookies, even when cleanup fails."""
        secure = request.is_secure  # Same Secure rule as the cookies that were set
        cleaned = self._close_session(request.cookies.get(SESSION_COOKIE_NAME))  # Explicit cleanup result
        self._pending.discard(request.cookies.get(PENDING_COOKIE_NAME))  # Pending record ends too
        reason = REASON_LOGGED_OUT if cleaned else REASON_CLEANUP_FAILED  # Fixed reason for the browser
        response = jsonify({"ok": cleaned, "reason": reason})  # No detail from the cleanup error
        response.delete_cookie(SESSION_COOKIE_NAME, path="/", secure=secure, httponly=True, samesite="Strict")
        response.delete_cookie(PENDING_COOKIE_NAME, path="/", secure=secure, httponly=True, samesite="Strict")
        return response, (200 if cleaned else LOGIN_STATUS_BY_REASON[REASON_CLEANUP_FAILED])  # Status per outcome

    def _close_session(self, token: str | None) -> bool:
        """Close the session for a token. Return False when the owner cleanup reported an incomplete release."""
        logger.info("Operator sign-out started")  # Before the cleanup, no token logged
        try:  # Any close failure must still end in cleared cookies and an explicit reply
            self._service.close(token)  # Unknown tokens do nothing
        except (
            Exception
        ) as error:  # pylint: disable=broad-exception-caught  # Only the type is logged, never the detail
            logger.error("Operator sign-out cleanup failed with %s", type(error).__name__)  # Type only
            return False  # The caller replies with cleanup_failed
        logger.info("Operator sign-out completed")  # Event only
        return True  # Every release step finished

    def _render(self, reply: _Reply) -> tuple[Response, int]:
        """Build the JSON body, the cookies, and the status for one reply."""
        secure = request.is_secure  # Secure only when the request is HTTPS
        body = jsonify({"ok": reply.reason in OK_REASONS, "reason": reply.reason})  # Fixed fields only
        if reply.session_token is not None:  # A verified login sets the session cookie
            lifetime = reply.session_ttl if reply.session_ttl is not None else self._service.session_ttl_seconds
            body.set_cookie(  # The cookie holds only the opaque token
                value=reply.session_token,
                **session_cookie_attributes(lifetime, secure=secure),
            )
        if reply.pending_token is not None:  # A new pending sign-in sets the pending cookie
            body.set_cookie(  # Lifetime equals the pending record lifetime
                value=reply.pending_token,
                **pending_cookie_attributes(int(PENDING_LIFETIME.total_seconds()), secure=secure),
            )
        if reply.clear_pending:  # The pending cookie is no longer valid
            body.delete_cookie(PENDING_COOKIE_NAME, path="/", secure=secure, httponly=True, samesite="Strict")
        status = LOGIN_STATUS_BY_REASON.get(reply.reason, DEFAULT_LOGIN_FAILURE_STATUS)  # Fixed mapping
        return body, status  # The status describes the reason only


def create_operator_blueprint(
    service: OperatorSessionService,
    throttle: LoginThrottle | None,
    pending: PendingSignInStore | None = None,
) -> Blueprint:
    """Build the operator blueprint around one session service. Nothing is registered on an app here.

    Raises RegistrationBlocked when no login throttle is supplied, because the portal has no login rate limit.
    ``pending`` is optional. When it is None, a store with the default clock is created.
    """
    if throttle is None:  # No throttle means no limit on password guessing, so refuse to build the routes
        raise RegistrationBlocked("login rate limiting is required before the operator blueprint can be registered")
    handler = OperatorSignInHandler(service, throttle, pending if pending is not None else PendingSignInStore())
    blueprint = Blueprint("operator_auth", __name__, url_prefix="/operator")  # Routes under /operator only
    blueprint.after_request(_no_store)  # Every response from this blueprint is marked no-store

    @blueprint.post("/login")
    def login() -> tuple[Response, int]:
        """Verify one operator. Set the session cookie on success, or the pending cookie for a second factor."""
        return handler.sign_in()  # All checks and the reply are in the handler

    @blueprint.post("/logout")
    def logout() -> tuple[Response, int]:
        """End the session and any pending sign-in, then clear both cookies."""
        return handler.sign_out()  # Cookies and records are handled in the handler

    return blueprint  # Caller registers it on an app, after the owner releases the portal
