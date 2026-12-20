"""Resolve only explicit application services and network tenants in a template preview."""

import logging
from collections.abc import Callable

from src.interfaces.campus_clone.planning.routing.gateway.policy import GatewayPolicyPlanner
from src.interfaces.campus_clone.planning.routing.gateway.schema import TemplateReferenceError
from src.interfaces.campus_clone.planning.routing.schema import NetworkReferenceNames

LOGGER = logging.getLogger(__name__)


class NamedRecords:
    """Keep the original record order and reject ambiguous names before reference checks."""

    @staticmethod
    def index(records: object) -> dict[str, dict[str, object]]:
        """Require a bounded list with a unique name for each record."""
        if not isinstance(records, list) or len(records) > 256:
            raise ValueError("Invalid template record list.")
        result: dict[str, dict[str, object]] = {}
        for record in records:
            if not isinstance(record, dict) or not NetworkReferenceNames.network_labels([record.get("name")]):
                raise ValueError("Invalid template record name.")
            name = record["name"]
            if name in result:
                raise ValueError("Duplicate template record name.")
            result[name] = record
        return result

    @staticmethod
    def names(value: object) -> list[str]:
        """Do not interpret an empty match as a wildcard."""
        if not isinstance(value, list) or not value or not NetworkReferenceNames.network_labels(value):
            raise ValueError("Invalid application reference list.")
        if len(value) > 256 or len(set(value)) != len(value):
            raise ValueError("Excess or duplicate application references.")
        return value


class ApplicationServices:
    """Translate custom subnets and retain explicit application matches in policy order."""

    @staticmethod
    def translate(record: dict[str, object], subnet: Callable[[str], str]) -> dict[str, object]:
        """Reject mixed match modes, unsupported fields, and addresses outside the allocation."""
        mode = record.get("type")
        if not isinstance(mode, str) or mode not in ("apps", "app_categories", "custom"):
            raise ValueError("Unsupported application service type.")
        field = "addresses" if mode == "custom" else mode
        if set(record) != {"name", "type", field}:
            raise ValueError("Unsupported application service settings.")
        values = record[field]
        if mode != "custom":
            return {**record, field: NamedRecords.names(values)}
        return {**record, field: ApplicationServices._addresses(values, subnet)}

    @staticmethod
    def _addresses(values: object, subnet: Callable[[str], str]) -> list[str]:
        """Require distinct subnets before the planner translates their full ranges."""
        if not isinstance(values, list) or not values or not all(isinstance(item, str) for item in values):
            raise ValueError("Invalid custom application subnets.")
        if len(values) > 256 or len(set(values)) != len(values):
            raise ValueError("Excess or duplicate service subnets.")
        return [GatewayPolicyPlanner.translate(item, subnet) for item in values]

    @staticmethod
    def policies(records: object, services: set[str], networks: set[str]) -> list[dict[str, object]]:
        """Keep explicit allow and deny decisions only when every match resolves locally."""
        LOGGER.info("Checking service policy references against supplied services and networks.")
        policies = NamedRecords.index(records)
        for policy in policies.values():
            if set(policy) != {"name", "action", "services", "tenants"} or policy["action"] not in ("allow", "deny"):
                raise ValueError("Unsupported service policy settings.")
            if not services.issuperset(NamedRecords.names(policy["services"])):
                raise TemplateReferenceError("Supply each service that a gateway template policy references.")
            if not networks.issuperset(NamedRecords.names(policy["tenants"])):
                raise TemplateReferenceError("Supply each policy tenant as a network in the same gateway template.")
        LOGGER.debug("Checked %d service policies in input order.", len(policies))
        return list(policies.values())
