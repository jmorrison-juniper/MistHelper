"""Operator-bound authentication and session isolation for the web portal.

Public entry points are ``OperatorVerifier``, ``OperatorSessionStore``, and
``require_org_access``. ``web_portal/app.py`` does not import this package yet.
"""

from src.mist.access.auth.operator.authorization import require_org_access
from src.mist.access.auth.operator.errors import OperatorAccessDenied, OperatorAuthenticationError
from src.mist.access.auth.operator.identity import OperatorIdentity, identity_from_self_payload
from src.mist.access.auth.operator.session_store import OperatorSession, OperatorSessionStore
from src.mist.access.auth.operator.verifier import OperatorVerifier, build_self_fetcher, normalize_operator_token

__all__ = [
    "OperatorAccessDenied",
    "OperatorAuthenticationError",
    "OperatorIdentity",
    "OperatorSession",
    "OperatorSessionStore",
    "OperatorVerifier",
    "build_self_fetcher",
    "identity_from_self_payload",
    "normalize_operator_token",
    "require_org_access",
]
