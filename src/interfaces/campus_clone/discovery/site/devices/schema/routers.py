"""Limit the private device projection to explicit LAN routing on two selected gateways."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass

from src.interfaces.campus_clone.discovery.site.devices.rules.field_rules import FieldRules
from src.interfaces.campus_clone.planning.composition.names import GatewayTenants
from src.interfaces.campus_clone.planning.composition.services import NamedRecords
from src.interfaces.campus_clone.planning.composition.templates import GatewayInterface
from src.interfaces.campus_clone.planning.routing.gateway.policy import GatewayPolicySchema
from src.interfaces.campus_clone.planning.routing.gateway.schema import GatewayBgpSchema, GatewayDocument
from src.interfaces.campus_clone.planning.routing.network import NetworkFields, StaticRoutes
from src.interfaces.campus_clone.planning.routing.schema import NetworkReferenceNames


class RouterInterfaces:
    """Limit an explicit interface report to the network evidence its addresses require."""

    @staticmethod
    def project(entry: Mapping[str, object]) -> dict[str, object]:
        """Omit unrelated networks and never return an unvalidated interface setting."""
        if "ip_configs" not in entry:
            return {}
        settings = {"ip_configs": entry["ip_configs"], "networks": entry.get("networks", [])}
        interfaces = GatewayInterface.read(settings)
        sources = NamedRecords.index(settings["networks"])
        selected: dict[str, dict[str, object]] = {}
        for item in sorted(interfaces, key=lambda item: item.name):
            # Only an active static family can establish the parent range for a tenant.
            network: dict[str, object] = {"name": item.name}
            network.update({"subnet" + host.suffix: str(host.prefix) for host in item.hosts})
            if "tenants" in sources[item.name]:
                network["tenants"] = sources[item.name]["tenants"]
            selected[item.name] = network
        tenants = GatewayTenants.read(selected)
        for name, matches in tenants.project(selected, selected).items():
            selected[name]["tenants"] = matches
        return {"ip_configs": entry["ip_configs"], "networks": list(selected.values())}

    @classmethod
    def check(cls, row: dict[str, object]) -> None:
        """Require the same minimal evidence after the worker serializes the report."""
        fields = {key: row[key] for key in ("ip_configs", "networks") if key in row}
        if fields != cls.project(row):
            raise ValueError("Unexpected gateway interface evidence.")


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
        optional = {*StaticRoutes.FAMILIES, "ip_configs", "networks"}
        if not isinstance(row, dict) or set(row).difference(optional) != fields or row["id"] != identifier:
            raise ValueError("Unexpected gateway routing fields.")
        RouterInterfaces.check(row)
        StaticRoutes.read(row)
        FieldRules.optional_model(row["model"])
        NetworkFields.address(row["router_id"], 4)
        RouterPair._routing(row["bgp_config"], row["routing_policies"])

    @staticmethod
    def _routing(sessions: dict[str, object], policies: dict[str, object]) -> None:
        """Resolve each session only within this router's policy namespace."""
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

    def secondary_prefixes(self) -> tuple[str, ...]:
        """Share one range across the pair without inferring a prefix from a peer address."""
        prefixes = {
            str(block)
            for row in self.rows()
            if "ip_configs" in row
            for interface in GatewayInterface.read(row)
            for block in interface.additional()
        }
        return tuple(sorted(prefixes))
