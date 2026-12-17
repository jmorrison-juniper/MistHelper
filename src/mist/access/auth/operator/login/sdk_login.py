"""Operator password and MFA login through ``APISession.login_with_return``.

The wrapper never returns the SDK error value. The SDK can hand back a raw Mist
response body, so the wrapper maps each failure to one fixed reason code.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)  # Module logger, named after this file

REASON_AUTHENTICATED = "authenticated"  # Login and identity read both succeeded
REASON_CREDENTIALS_MISSING = "credentials_missing"  # Email or password was blank, so no Mist call was made
REASON_MFA_REQUIRED = "mfa_required"  # Mist requires a second factor and no valid code was passed
REASON_MFA_REJECTED = "mfa_rejected"  # Mist rejected the supplied second-factor code
REASON_LOGIN_REJECTED = "login_rejected"  # Mist rejected the email or password
REASON_NOT_VERIFIED = "not_verified"  # Any other failure, including an unreadable self response

SDK_MFA_REJECTED_MESSAGE = "2FA authentication failed"  # Exact text the SDK returns for a rejected code
SDK_MISSING_CREDENTIALS_MESSAGE = "credentials are missing"  # Exact text the SDK returns with no credentials


@dataclass(frozen=True)
class LoginOutcome:
    """Result of one operator login attempt, without any Mist response data."""

    authenticated: bool  # True only when Mist accepted the login and the self check passed
    reason: str  # One fixed code from the REASON_ constants above


def login_operator_session(
    api_session: Any,
    email: str,
    password: str,
    two_factor: str | None = None,
) -> LoginOutcome:
    """Log in one operator and return a fixed reason code.

    The caller must discard ``api_session`` when ``authenticated`` is False. The SDK
    sets the Mist HTTP cookies before the second-factor check, so the client can hold a
    partial login.
    """
    if not email.strip() or not password:  # Blank credentials never reach Mist
        logger.info("Operator login refused before the Mist call: credentials are missing")  # Log the refusal
        return LoginOutcome(False, REASON_CREDENTIALS_MISSING)  # Fail closed without a request
    _clear_environment_token(api_session)  # The operator login must not inherit a shared token
    logger.info("Starting operator password login")  # Log before the Mist call
    result = api_session.login_with_return(email=email.strip(), password=password, two_factor=two_factor or None)
    if result.get("authenticated") is True:  # The SDK says Mist accepted the login
        logger.info("Operator password login succeeded")  # Log the success without any identity data
        return LoginOutcome(True, REASON_AUTHENTICATED)  # Caller still runs the identity check
    reason = _classify_failure(result.get("error"))  # Map the raw SDK error to a fixed code
    logger.info("Operator login did not authenticate: reason %s", reason)  # Log the reason only
    return LoginOutcome(False, reason)  # The raw error value is dropped here


def _clear_environment_token(api_session: Any) -> None:
    """Remove any token the SDK loaded from the environment, so the password path runs."""
    # pylint: disable=protected-access  # The SDK has no public reset, the same reset login_orchestrator uses
    if getattr(api_session, "_apitoken", None):  # An environment token would select the token branch
        api_session._apitoken = []  # Same reset that login_orchestrator applies
        api_session._apitoken_index = -1  # Reset the rotation cursor with the token list
        logger.info("Cleared an inherited API token before the password login")  # Log that the reset happened


def _classify_failure(error: Any) -> str:
    """Return the fixed reason for a raw SDK error value."""
    if isinstance(error, dict) and error.get("two_factor_required") is True:  # The raw self body says MFA is open
        return REASON_MFA_REQUIRED  # No code was passed, or the code did not close the challenge
    if error == SDK_MFA_REJECTED_MESSAGE:  # The SDK rejected the code it was given
        return REASON_MFA_REJECTED  # Report the rejected code without the text
    if error == SDK_MISSING_CREDENTIALS_MESSAGE:  # The SDK saw no credentials
        return REASON_CREDENTIALS_MISSING  # Report the same reason as the wrapper check
    if isinstance(error, str) and error:  # A string error comes from the password POST
        return REASON_LOGIN_REJECTED  # Mist refused the password, and the detail is dropped
    return REASON_NOT_VERIFIED  # Anything else fails closed
