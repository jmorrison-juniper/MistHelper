"""Separate unresolved service references from verified organization policy links."""

from __future__ import annotations

import json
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
        policy_id = self.identifier(policy_id)
        org_id = self.identifier(org_id)
        if not isinstance(record, dict) or "error" in record:
            raise ServicePolicyReferenceError("The service policy record is invalid")
        if self.identifier(record.get("id")) != policy_id or self.identifier(record.get("org_id")) != org_id:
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
    def identifier(value: object) -> str:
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


@dataclass(frozen=True, slots=True, repr=False)
class PolicyLinks:
    """Keep ordered private identities and canonical rules separate from the public comparison."""

    records: tuple[tuple[str, str], ...] = ()

    class OverrideError(ValueError):
        """Identify a linked rule override, because no API defines which linked setting it replaces."""

    @staticmethod
    def identifiers(settings: dict[str, object]) -> tuple[str, ...]:
        """Accept only pure links because overrides can change the effective policy."""
        rules = settings.get("service_policies", [])
        if not isinstance(rules, list) or len(rules) > 256:
            raise ValueError("Check the gateway rule list.")
        identifiers = []
        for rule in rules:
            if not isinstance(rule, dict):
                raise ValueError("Check the gateway rule.")
            if "servicepolicy_id" in rule:
                if len(rule) != 1:  # Any field beside the link overrides part of the organization policy.
                    raise PolicyLinks.OverrideError("Remove policy overrides before cloning.")
                identifier = ServicePolicyReferenceProjector.identifier(rule["servicepolicy_id"])
                if identifier != rule["servicepolicy_id"]:
                    raise ValueError("Use canonical organization policy identifiers.")
                identifiers.append(identifier)
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("Check repeated organization policy links.")
        return tuple(identifiers)

    @property
    def names(self) -> tuple[str, ...]:
        """Use names instead of cloud identifiers on the private worker channel."""
        return tuple(json.loads(text)["name"] for _, text in self.records)

    def expand(self, settings: dict[str, object]) -> dict[str, object]:
        """Resolve the source links in place without changing the original inventory."""
        if not self.records:
            return settings
        LOGGER.info("Resolving organization policies for the gateway comparison.")
        definitions = {identifier: json.loads(text) for identifier, text in self.records}
        if self.identifiers(settings) != tuple(definitions):
            raise ValueError("The gateway policy links changed.")
        rules = settings["service_policies"]
        if not isinstance(rules, list):
            raise ValueError("Check the gateway rule list.")
        expanded = [definitions.get(rule.get("servicepolicy_id"), rule) for rule in rules]
        LOGGER.debug("Resolved %d links in %d gateway rules.", len(definitions), len(expanded))
        return {**settings, "service_policies": expanded}

    def submission(self, body: str) -> str:
        """Replace only verified linked rules with their lab IDs for submission and recovery."""
        if not self.records:
            return body
        LOGGER.info("Preparing verified lab policy references.")
        settings = json.loads(body)
        names = self.names
        linked = set(names)
        if len(linked) != len(names):
            raise ValueError("Duplicate linked policy names.")
        remaining = iter(self.records)
        for index, rule in enumerate(settings["service_policies"]):
            if rule["name"] in linked:
                identifier, expected = next(remaining, ("", ""))
                if json.dumps(rule, sort_keys=True, allow_nan=False) != expected:
                    raise ValueError("The lab policy differs from the approved rule.")
                settings["service_policies"][index] = {"servicepolicy_id": identifier}
        if next(remaining, None) is not None:
            raise ValueError("A required policy link is missing.")
        LOGGER.debug("Prepared %d lab policy references.", len(self.records))
        return json.dumps(settings, sort_keys=True, allow_nan=False)
