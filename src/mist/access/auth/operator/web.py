"""Read-only operator blueprint for the web portal. It stays unregistered until the portal owner releases ``app.py``.

Routes:
    POST /operator/login                   verify the operator and set the session cookie
    POST /operator/logout                  end the session, which ends its worker, and clear the cookie
    GET  /operator/orgs/<org_id>/sites     read one granted organization's sites

The cookie carries only the opaque store token. The identity never comes from the cookie.
Every POST depends on the portal-wide CSRF protection that ``SecurityMiddleware`` enables.
Responses carry fixed reason codes, and no route logs a credential or a Mist body.
"""

from __future__ import annotations

import logging
from typing import Any

from flask import Blueprint, Response, jsonify, request

from src.mist.access.auth.operator.operator_sessions import OperatorSessionService
from src.mist.access.auth.operator.session_store import SESSION_COOKIE_NAME, session_cookie_attributes

logger = logging.getLogger(__name__)  # Module logger, named after this file

MAX_EMAIL_LENGTH = 320  # Longest login email the form accepts
MAX_PASSWORD_LENGTH = 1024  # Longest password the form accepts, to bound the input
MAX_TWO_FACTOR_LENGTH = 16  # Longest MFA code the form accepts
MAX_ORG_ID_LENGTH = 64  # Longest organization id the path accepts before the worker checks it
REASON_INVALID_INPUT = "invalid_input"  # Input failed the length or presence checks
REASON_LOGGED_OUT = "logged_out"  # The session was ended on request
LOGIN_STATUS_BY_REASON = {  # HTTP status for each login refusal reason
    "credentials_missing": 400,  # The form lacked a credential
    "login_rejected": 401,  # Mist refused the password
    "mfa_required": 401,  # A second factor is still needed
    "mfa_rejected": 401,  # The second factor was refused
    "not_verified": 401,  # The identity could not be verified
    "msp_evidence_missing": 403,  # The account is not MSP-scoped
}
READ_STATUS_BY_REASON = {  # HTTP status for each read refusal reason
    "session_not_found": 401,  # No live session for the cookie
    "org_not_permitted": 403,  # The organization is not in the verified grants
    "invalid_arguments": 400,  # The organization id is not a UUID
    "upstream_error": 502,  # Mist returned an error, without its body
}
DEFAULT_LOGIN_FAILURE_STATUS = 503  # A worker failure such as a timeout or a closed process
DEFAULT_READ_FAILURE_STATUS = 503  # A worker failure such as a timeout or a closed process


def _is_bounded_text(value: str | None, limit: int, required: bool) -> bool:
    """Return True when the value is text within the limit, and present when it is required."""
    if value is None:  # An absent field is valid only when it is optional
        return not required  # Required fields must be present
    return isinstance(value, str) and len(value) <= limit and (not required or bool(value.strip()))  # Bounded text


def _no_store(response: Response) -> Response:
    """Forbid caching of every operator response, because each one is per operator."""
    response.headers["Cache-Control"] = "no-store"  # Keep operator data out of shared caches
    return response  # The same response with the header set


def create_operator_blueprint(
    service: OperatorSessionService,
    secure_cookie: bool = True,
    cookie_max_age_seconds: int = 8 * 60 * 60,
) -> Blueprint:
    """Build the operator blueprint around one session service. Nothing is registered on an app here."""
    blueprint = Blueprint("operator_auth", __name__, url_prefix="/operator")  # Routes under /operator only
    blueprint.after_request(_no_store)  # Every response from this blueprint is marked no-store

    @blueprint.post("/login")
    def login() -> tuple[Response, int] | Response:
        """Verify one operator and set the session cookie on success."""
        email = request.form.get("email")  # Login email from the form
        password = request.form.get("password")  # Password from the form, never logged
        two_factor = request.form.get("two_factor")  # Optional MFA code from the form
        if not (
            _is_bounded_text(email, MAX_EMAIL_LENGTH, required=True)
            and _is_bounded_text(password, MAX_PASSWORD_LENGTH, required=True)
            and _is_bounded_text(two_factor, MAX_TWO_FACTOR_LENGTH, required=False)
        ):  # Reject bad input before any worker starts
            return jsonify({"ok": False, "reason": REASON_INVALID_INPUT}), 400  # Fixed reason only
        opened = service.open(str(email).strip(), str(password), two_factor or None)  # One login attempt
        if not opened.ok:  # The worker or the policy refused the login
            status = LOGIN_STATUS_BY_REASON.get(opened.reason, DEFAULT_LOGIN_FAILURE_STATUS)  # Fixed mapping
            return jsonify({"ok": False, "reason": opened.reason}), status  # No cookie is set
        response = jsonify({"ok": True, "reason": opened.reason})  # Body carries no identity
        response.set_cookie(  # The cookie holds only the opaque token
            value=str(opened.token),
            **session_cookie_attributes(cookie_max_age_seconds, secure_cookie),
        )
        return response  # The browser keeps the token in an HttpOnly cookie

    @blueprint.post("/logout")
    def logout() -> Response:
        """End the session for the cookie, which ends its worker, and clear the cookie."""
        service.close(request.cookies.get(SESSION_COOKIE_NAME))  # Unknown tokens do nothing
        response = jsonify({"ok": True, "reason": REASON_LOGGED_OUT})  # Fixed reason
        response.delete_cookie(SESSION_COOKIE_NAME, secure=secure_cookie, httponly=True, samesite="Strict")  # Clear it
        return response  # The browser drops the cookie

    @blueprint.get("/orgs/<org_id>/sites")
    def read_sites(org_id: str) -> tuple[Response, int] | Response:
        """Return the sites of one granted organization for the session in the cookie."""
        if not _is_bounded_text(org_id, MAX_ORG_ID_LENGTH, required=True):  # Reject an empty or oversized path
            return jsonify({"ok": False, "reason": REASON_INVALID_INPUT}), 400  # Fixed reason only
        result: dict[str, Any] = service.read_org_sites(request.cookies.get(SESSION_COOKIE_NAME), org_id)  # Read path
        if result.get("ok") is True:  # The worker returned projected, bounded data
            return jsonify(result), 200  # Only the worker's fixed fields leave the portal
        status = READ_STATUS_BY_REASON.get(str(result.get("reason")), DEFAULT_READ_FAILURE_STATUS)  # Fixed mapping
        return jsonify({"ok": False, "reason": result.get("reason")}), status  # Reason only

    return blueprint  # Caller registers it on an app, after the owner releases the portal
