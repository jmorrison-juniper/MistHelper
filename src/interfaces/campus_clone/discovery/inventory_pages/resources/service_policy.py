"""Project service policy references without resolving their dependencies."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

LOGGER = logging.getLogger(__name__)


class ServicePolicyReferenceError(ValueError):
    """Report invalid policy references without exposing their values."""


@dataclass(frozen=True)
class ServicePolicyReference:
    """Record the state and ordered values of one policy reference field."""

    field_name: str
    state: Literal["missing", "null", "present"]
    values: tuple[str, ...] = field(default=(), repr=False)


@dataclass(frozen=True)
class ServicePolicyReferences:
    """Hold unresolved references without claiming configuration completeness."""

    policy_id: str = field(repr=False)
    org_id: str = field(repr=False)
    references: tuple[ServicePolicyReference, ...] = field(repr=False)
    complete: Literal[False] = field(default=False, init=False)
    write_authorized: Literal[False] = field(default=False, init=False)


class ServicePolicyReferenceProjector:
    """Validate policy identity and preserve explicit reference fields.

    The caller must validate the HTTP status before it supplies a record.
    """

    FIELDS = ("services", "tenants", "path_preference")

    def project(self, record: object, policy_id: str, org_id: str) -> ServicePolicyReferences:
        """Return unresolved references without reading Mist or authorizing writes."""
        LOGGER.info("Projecting service policy references")
        try:
            result = self._project(record, policy_id, org_id)
        except ServicePolicyReferenceError:
            LOGGER.error("The service policy reference projection failed")
            raise
        LOGGER.debug("Projected %d service policy reference fields", len(result.references))
        return result

    def _project(self, record: object, policy_id: str, org_id: str) -> ServicePolicyReferences:
        """Reject an invalid policy scope before accepting its references."""
        policy_id = self._uuid(policy_id)
        org_id = self._uuid(org_id)
        if not isinstance(record, dict) or "error" in record:
            raise ServicePolicyReferenceError("The service policy record is invalid")
        if self._uuid(record.get("id")) != policy_id or self._uuid(record.get("org_id")) != org_id:
            raise ServicePolicyReferenceError("The service policy record does not match the requested scope")
        references = tuple(self._reference(record, name) for name in self.FIELDS)
        return ServicePolicyReferences(policy_id, org_id, references)

    def _reference(self, record: dict[str, object], name: str) -> ServicePolicyReference:
        """Preserve absent and null values without inferring their meaning."""
        if name not in record:
            return ServicePolicyReference(name, "missing")
        if record[name] is None:
            return ServicePolicyReference(name, "null")
        value = record[name]
        if name == "path_preference":
            return ServicePolicyReference(name, "present", (self._text(value),))
        if not isinstance(value, list) or len(value) > 256:
            raise ServicePolicyReferenceError("A service policy reference list is invalid")
        return ServicePolicyReference(name, "present", tuple(self._text(item) for item in value))

    @staticmethod
    def _text(value: object) -> str:
        """Reject invalid or excessive text without disclosing its content."""
        if not isinstance(value, str) or not value.strip() or len(value) > 1024 or not value.isprintable():
            raise ServicePolicyReferenceError("A service policy reference value is invalid")
        return value

    @staticmethod
    def _uuid(value: object) -> str:
        """Require a canonical identifier without disclosing malformed input."""
        if not isinstance(value, str) or len(value) != 36:
            raise ServicePolicyReferenceError("A service policy identifier is invalid")
        parsed = None
        try:
            parsed = UUID(value)
        except ValueError:
            parsed = None
        if parsed is None or str(parsed) != value.lower():
            raise ServicePolicyReferenceError("A service policy identifier is invalid")
        return str(parsed)
