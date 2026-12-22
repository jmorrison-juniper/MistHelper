"""Limit the private device projection to explicit LAN routing on two selected gateways."""

from __future__ import annotations

import json
from dataclasses import dataclass

from src.interfaces.campus_clone.discovery.site.devices.rules.field_rules import FieldRules
from src.interfaces.campus_clone.planning.routing.gateway.policy import GatewayPolicySchema
from src.interfaces.campus_clone.planning.routing.gateway.schema import GatewayBgpSchema, GatewayDocument
from src.interfaces.campus_clone.planning.routing.network import NetworkFields, StaticRoutes
from src.interfaces.campus_clone.planning.routing.schema import NetworkReferenceNames


@dataclass(frozen=True, slots=True, repr=False)
class RouterPair:
    """Keep each router's local policy definitions and named sessions together."""

    records: tuple[str, ...]

    @classmethod
    def checked(cls, rows: object, identifiers: tuple[str, ...]) -> RouterPair:
        """Validate both projections before either one leaves the worker or enters the planner."""
        if not isinstance(rows, list) or len(rows) != 2 or len(identifiers) != 2 or len(set(identifiers)) != 2:
            raise ValueError("Select two distinct source gateways.")
        for row, identifier in zip(rows, identifiers, strict=True):
            cls._check(row, identifier)
        if rows[0]["router_id"] == rows[1]["router_id"]:
            raise ValueError("The source gateway router IDs conflict.")
        return cls(tuple(json.dumps(row, allow_nan=False) for row in rows))

    @staticmethod
    def _check(row: object, identifier: str) -> None:
        """Reject unsupported fields, including BGP secrets, before serialization."""
        fields = {"id", "model", "router_id", "bgp_config", "routing_policies"}
        if not isinstance(row, dict) or set(row).difference(StaticRoutes.FAMILIES) != fields or row["id"] != identifier:
            raise ValueError("Unexpected gateway routing fields.")
        StaticRoutes.read(row)
        FieldRules.optional_model(row["model"])
        NetworkFields.address(row["router_id"], 4)
        sessions, policies = row["bgp_config"], row["routing_policies"]
        for group in (sessions, policies):
            if not isinstance(group, dict) or not NetworkReferenceNames.network_labels(list(group)):
                raise ValueError("Invalid routing names.")
        if not sessions:
            raise ValueError("Explicit gateway BGP settings are missing.")
        for policy in policies.values():
            GatewayPolicySchema.validate(policy)
        for session in sessions.values():
            settings, neighbors = GatewayBgpSchema.validate(session)
            GatewayDocument.require_policies({**settings, "neighbors": neighbors}, policies)

    def rows(self) -> list[dict[str, object]]:
        """Give each consumer an independent copy of the validated settings."""
        return [json.loads(record) for record in self.records]
