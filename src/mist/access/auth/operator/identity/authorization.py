"""Organization authorization for a verified operator."""

from __future__ import annotations

import logging

from src.mist.access.auth.operator.identity.errors import OperatorAccessDenied  # Error raised on a denied request
from src.mist.access.auth.operator.identity.identity import OperatorIdentity  # Verified identity to check

logger = logging.getLogger(__name__)  # Module logger, named after this file


def require_org_access(identity: OperatorIdentity, org_id: str) -> str:
    """Return the org role when the operator may reach ``org_id``, else raise."""
    if not isinstance(org_id, str) or not org_id.strip():  # An empty or non-string org id is never granted
        raise OperatorAccessDenied("Organization id is missing")  # Fail closed before any lookup
    normalized_org_id = org_id.strip()  # Remove stray whitespace before the membership test
    if not identity.has_org(normalized_org_id):  # The org is absent from the verified privileges
        logger.info(
            "Denied operator %s access to organization %s", identity.mist_user_id, normalized_org_id
        )  # Log the denial
        raise OperatorAccessDenied("Operator has no privilege for this organization")  # Fail closed
    role = identity.org_roles[normalized_org_id]  # Role from the verified privilege entry
    logger.debug(
        "Granted operator %s access to organization %s", identity.mist_user_id, normalized_org_id
    )  # Log the grant
    return role  # Caller uses the role for later write checks
