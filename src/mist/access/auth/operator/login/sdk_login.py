"""Operator password and second-factor steps through public mistapi methods.

The password step uses ``APISession.login_with_return``. The second-factor step uses the public
``mistapi.api.v1.login.two_factor.twoFactor`` on the same session object, so the challenge cookies
stay in place and the password is never sent again. The wrapper never returns the SDK error value.
The SDK can hand back a raw Mist response body, so the wrapper maps each failure to one fixed reason.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from mistapi.api.v1.login.two_factor import twoFactor  # Public SDK method that posts one second-factor code

logger = logging.getLogger(__name__)  # Module logger, named after this file

REASON_AUTHENTICATED = "authenticated"  # Login and identity read both succeeded
REASON_CREDENTIALS_MISSING = "credentials_missing"  # Email or password was blank, so no Mist call was made
REASON_MFA_REQUIRED = "mfa_required"  # Mist requires a second factor, and the challenge session is kept open
REASON_CODE_NOT_CONFIRMED = "code_not_confirmed"  # Mist answered 401, which may mean a wrong code or no login
REASON_LOGIN_REJECTED = "login_rejected"  # Mist rejected the email or password
REASON_NOT_VERIFIED = "not_verified"  # Any other failure, including an unreadable self response
REASON_RATE_LIMITED = "rate_limited"  # Mist throttled the second-factor request (HTTP 429)
REASON_WORKER_UNAVAILABLE = "worker_unavailable"  # Mist answered with an unconfirmed status, or with no answer
REASON_CODE_ACCEPTED = "code_accepted"  # Internal: twoFactor answered 200, and the identity still needs a check

RATE_LIMIT_STATUS = 429  # HTTP status that Mist uses for a throttled request
ACCEPTED_STATUS = 200  # HTTP status of an accepted second-factor code
UNCONFIRMED_CODE_STATUS = 401  # Mist may mean a wrong code or no login, so the code is never blamed from this alone

SDK_MISSING_CREDENTIALS_MESSAGE = "credentials are missing"  # Exact text the SDK returns with no credentials


@dataclass(frozen=True)
class LoginOutcome:
    """Result of one operator login attempt, without any Mist response data."""

    authenticated: bool  # True only when Mist accepted the login and the self check passed
    reason: str  # One fixed code from the REASON_ constants above


def login_operator_session(api_session: Any, email: str, password: str) -> LoginOutcome:
    """Run the password step and return a fixed reason code.

    ``mfa_required`` means Mist opened a second-factor challenge on ``api_session``. The caller keeps
    that session object and finishes the challenge with ``complete_second_factor``. Any other failure
    means the caller must discard ``api_session``.
    """
    if not email.strip() or not password:  # Blank credentials never reach Mist
        logger.info("Operator login refused before the Mist call: credentials are missing")  # Log the refusal
        return LoginOutcome(False, REASON_CREDENTIALS_MISSING)  # Fail closed without a request
    _clear_environment_token(api_session)  # The operator login must not inherit a shared token
    logger.info("Starting operator password login")  # Log before the Mist call
    result = api_session.login_with_return(email=email.strip(), password=password)  # Password step only
    if result.get("authenticated") is True:  # The SDK says Mist accepted the login
        logger.info("Operator password login succeeded")  # Log the success without any identity data
        return LoginOutcome(True, REASON_AUTHENTICATED)  # Caller still runs the identity check
    reason = _classify_failure(result.get("error"))  # Map the raw SDK error to a fixed code
    logger.info("Operator login did not authenticate with reason %s", _reason_log_label(reason))  # Literal label only
    return LoginOutcome(False, reason)  # The raw error value is dropped here


def complete_second_factor(api_session: Any, code: str) -> str:
    """Submit one second-factor code on the open challenge session and return a fixed reason.

    The call uses the public SDK method on the same session object. It never sends the password.
    ``REASON_CODE_ACCEPTED`` means Mist answered 200, so the caller must still verify the identity.
    """
    logger.info("Submitting a second-factor code to the open challenge")  # Before the Mist call, no code
    try:  # The SDK can raise on a retry path, and such a fault is unconfirmed
        response = twoFactor(api_session, {"two_factor": code})  # Public SDK method, same session object
    except Exception as error:  # pylint: disable=broad-exception-caught  # Recorded by type, never by text
        logger.error("Second-factor request failed with %s", type(error).__name__)  # Type only, no detail
        return REASON_WORKER_UNAVAILABLE  # Unconfirmed, so never a wrong code
    reason = classify_second_factor_response(response)  # Only the status decides the reason
    logger.info("Second-factor response classified as %s", reason)  # Reason only, no body
    return reason


def classify_second_factor_response(response: Any) -> str:
    """Map one twoFactor answer to a fixed reason. Only a verified status can mean a wrong code."""
    if response.proxy_error or response.status_code is None:  # No answer from Mist, so nothing is confirmed
        return REASON_WORKER_UNAVAILABLE  # Transport fault, never a wrong code
    if response.status_code == ACCEPTED_STATUS:  # Mist accepted the code
        return REASON_CODE_ACCEPTED  # The caller verifies the identity next
    if response.status_code == RATE_LIMIT_STATUS:  # Mist throttled the request
        return REASON_RATE_LIMITED  # Not a wrong code
    if response.status_code == UNCONFIRMED_CODE_STATUS:  # Retained challenge, and the reply stays generic
        return REASON_CODE_NOT_CONFIRMED  # The code is unconfirmed, never reported as wrong
    return REASON_WORKER_UNAVAILABLE  # Unverified status, so the code is not blamed


def _clear_environment_token(api_session: Any) -> None:
    """Remove any token the SDK loaded from the environment, so the password path runs."""
    # pylint: disable=protected-access  # The SDK has no public reset, the same reset login_orchestrator uses
    if getattr(api_session, "_apitoken", None):  # An environment token would select the token branch
        api_session._apitoken = []  # Same reset that login_orchestrator applies
        api_session._apitoken_index = -1  # Reset the rotation cursor with the token list
        logger.info("Cleared an inherited API token before the password login")  # Log that the reset happened


_REASON_LOG_LABELS = ("mfa_required", "credentials_missing", "worker_unavailable", "not_verified")  # Literal text only


def _reason_log_label(reason: str) -> str:
    """Return the literal log label for a fixed reason. Any other value becomes ``unknown``."""
    for label in _REASON_LOG_LABELS:  # Each entry is a literal, so the log never receives the reason value
        if reason == label:  # Exact match only, so no other text is accepted
            return label  # The literal table entry
    return "unknown"  # Any other value fails closed to one literal label


def _classify_failure(error: Any) -> str:
    """Return the fixed reason for a raw SDK error value."""
    if isinstance(error, dict) and error.get("two_factor_required") is True:  # The raw self body says MFA is open
        return REASON_MFA_REQUIRED  # The challenge is open on this session object
    if error == SDK_MISSING_CREDENTIALS_MESSAGE:  # The SDK saw no credentials
        return REASON_CREDENTIALS_MISSING  # Report the same reason as the wrapper check
    if isinstance(error, str) and error:  # The SDK discards the password response status
        return REASON_WORKER_UNAVAILABLE  # A throttle or service error cannot be called a wrong password
    return REASON_NOT_VERIFIED  # Anything else fails closed
