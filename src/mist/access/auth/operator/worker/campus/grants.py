"""Check the current Mist identity against the private worker login before using MSP grants."""

import logging

from mistapi import APISession
from mistapi.api.v1.self.self import getSelf

from src.interfaces.campus_clone.discovery.identity.rules.identifiers import IdentifierRules
from src.interfaces.campus_clone.discovery.identity.rules.privileges import PrivilegeRules
from src.interfaces.campus_clone.discovery.identity.schema.records import MspGrant
from src.mist.access.auth.operator.identity.identity import OperatorIdentity, identity_from_self_payload
from src.mist.access.auth.operator.worker.campus.schema import AccessDenied, CampusRequest, CampusRows

LOGGER = logging.getLogger(__name__)


class OperatorGrants:
    """Never use a direct organization grant or an aggregate MSP flag as selected-MSP evidence."""

    def __init__(self, session: APISession, operator: OperatorIdentity) -> None:
        """Use the worker login, not an identity supplied in a request."""
        self._session = session
        self._operator = operator

    def current(self, *, admin_msp: str | None = None) -> CampusRows:
        """Require a successful profile read with a verified operator and current MSP privileges."""
        if self._operator.msp_operator is not True:
            raise AccessDenied
        LOGGER.info("Checking the current campus operator profile.")
        response = getSelf(self._session)
        if response.status_code != 200 or response.proxy_error or not isinstance(response.data, dict):
            raise ValueError("Campus profile unavailable.")
        self._verify(response.data)
        grants = PrivilegeRules(IdentifierRules()).grants(response.data["privileges"])
        names = MspGrant.names(grants)
        if admin_msp is not None:
            roles = {grant.role for grant in grants if grant.msp_id.lower() == admin_msp}
            if roles != {"admin"}:  # An unrelated grant cannot authorize this destination.
                raise AccessDenied
        LOGGER.debug("Verified %d distinct campus MSP grants.", len(names))
        return CampusRows(tuple(names.items()))

    def require_msp(self, msp: str) -> None:
        """Refuse a stale selection even if the operator still has other grants."""
        if msp not in dict(self.current().entries):
            raise AccessDenied

    def _verify(self, data: dict[str, object]) -> None:
        """Bind the profile to the login ID. A separate administrator ID cannot replace it."""
        self._require_authenticated(data)
        expected = CampusRequest.identifier(self._operator.mist_user_id)
        if data.get("id") is None or CampusRequest.identifier(data["id"]) != expected:
            raise AccessDenied
        if "admin_id" in data and CampusRequest.identifier(data["admin_id"]) != expected:
            raise AccessDenied
        current = identity_from_self_payload(data)
        if not current.msp_operator or current.email != self._operator.email:
            raise AccessDenied

    @staticmethod
    def _require_authenticated(data: dict[str, object]) -> None:
        """Reject a pending challenge or an ambiguous authentication response."""
        required = data.get("two_factor_required", False)
        if "error" in data or not isinstance(required, bool):
            raise AccessDenied
        if required and data.get("two_factor_passed") is not True:
            raise AccessDenied
