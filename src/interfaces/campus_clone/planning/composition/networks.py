"""Keep organization network observations separate from local template routing instances."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from ipaddress import IPv4Network, IPv6Network, ip_network
from unicodedata import normalize

from src.interfaces.campus_clone.discovery.site.devices.rules.field_rules import FieldRules
from src.interfaces.campus_clone.domain.plan.source import SourceEvidence
from src.interfaces.campus_clone.domain.selection import SiteScope
from src.interfaces.campus_clone.planning.composition.names import TemplateNames
from src.interfaces.campus_clone.planning.composition.services import NamedRecords
from src.interfaces.campus_clone.planning.evpn_options import VrfLoopbacks
from src.interfaces.campus_clone.planning.routing.network import NetworkFields, StaticRoutes
from src.interfaces.campus_clone.planning.routing.network_source import AggregateRoutes
from src.interfaces.campus_clone.planning.routing.schema import NetworkDependencyResolver, NetworkReferenceNames

LOGGER = logging.getLogger(__name__)
FIELDS = frozenset({"name", "vlan_id", "subnet", "gateway", "subnet6", "gateway6", "routed_for_networks"})


@dataclass(frozen=True, slots=True, repr=False)
class InstanceRoutes:
    """Keep the route families with their ordered membership across the review boundary."""

    name: str
    members: tuple[str, ...]
    static: StaticRoutes
    aggregates: AggregateRoutes
    loopbacks: VrfLoopbacks

    def exclusions(self) -> set[str]:
        """Protect both kinds of destination and the static next hops."""
        return self.static.exclusions() | self.aggregates.exclusions()

    def translate(self, subnet: Callable[[str], str], host: Callable[[str], str]) -> dict[str, object]:
        """Preserve membership and route attributes without copying mutable input."""
        return {
            "networks": list(self.members),
            **self.static.translate(subnet, host),
            **self.aggregates.translate(subnet),
            **self.loopbacks.translate(subnet),
        }


@dataclass(frozen=True, slots=True, repr=False)
class RoutingInstances:
    """Keep each VRF's routes and ordered network references within one template."""

    enabled: bool | None
    entries: tuple[InstanceRoutes, ...] | None

    @classmethod
    def read(cls, record: dict[str, object], switch: bool) -> RoutingInstances:
        """Preserve an omitted flag or map without applying a device default."""
        enabled = None
        if "vrf_config" in record:
            config = record["vrf_config"]
            if not isinstance(config, dict) or set(config) != {"enabled"} or not isinstance(config["enabled"], bool):
                raise ValueError("Check the VRF enablement setting.")
            enabled = config["enabled"]
        if "vrf_instances" not in record:
            return cls(enabled, None)
        LOGGER.info("Checking template routing instances.")
        instances = record["vrf_instances"]
        if not isinstance(instances, dict):
            raise ValueError("Check the VRF instance map.")
        cls._unique(instances)
        networks = record.get("networks", {})
        local = networks if switch else NamedRecords.index(record.get("networks", []))
        if not isinstance(local, dict):
            raise ValueError("Check the local switch networks.")
        cls._unique(local)
        entries = cls._members(instances, set(local), switch)
        LOGGER.debug("Checked %d template routing instances.", len(entries))
        return cls(enabled, entries)

    @staticmethod
    def _unique(records: dict[str, object]) -> None:
        """Reject ambiguous spellings without changing the names that Mist receives."""
        if len(records) > 256 or not NetworkReferenceNames.network_labels(list(records)):
            raise ValueError("Check the VRF names and network count.")
        if len({TemplateNames.key(name) for name in records}) != len(records):
            raise ValueError("Remove ambiguous VRF or network names.")

    @staticmethod
    def _members(instances: dict[str, object], available: set[str], switch: bool) -> tuple[InstanceRoutes, ...]:
        """Consume a local network once so two instances cannot claim the same membership."""
        allowed = {"networks"}
        if switch:
            allowed.update((*StaticRoutes.FAMILIES, *AggregateRoutes.FAMILIES, *VrfLoopbacks.FIELDS))
        entries = []
        for name, settings in instances.items():
            if not isinstance(settings, dict) or set(settings) - allowed:
                raise ValueError("Unsupported VRF instance settings.")
            members = tuple(NamedRecords.names(settings.get("networks")))
            if not available.issuperset(members) or (switch and name not in members):
                raise ValueError("Check each local VRF network assignment.")
            available.difference_update(members)
            static = StaticRoutes.read(settings)
            aggregates = AggregateRoutes.read(settings)
            entries.append(InstanceRoutes(name, members, static, aggregates, VrfLoopbacks.read(settings)))
        return tuple(entries)

    def exclusions(self) -> set[str]:
        """Protect lab route destinations and next hops, not the default selector."""
        return {prefix for instance in self.entries or () for prefix in instance.exclusions()}

    def translate(self, subnet: Callable[[str], str], host: Callable[[str], str]) -> dict[str, object]:
        """Build fresh member lists and translate each instance with the reviewed map."""
        result: dict[str, object] = {}
        if self.enabled is not None:
            result["vrf_config"] = {"enabled": self.enabled}
        if self.entries is not None:
            LOGGER.info("Translating template routing instances.")
            result["vrf_instances"] = {entry.name: entry.translate(subnet, host) for entry in self.entries}
            LOGGER.debug("Translated %d template routing instances.", len(self.entries))
        return result


@dataclass(frozen=True, slots=True, repr=False)
class NetworkObservation:
    """Keep only the name, VLAN, address ranges, and explicit routing links for one network."""

    identifier: str
    name: str
    vlan: int | None
    prefixes: tuple[IPv4Network | IPv6Network, ...]
    settings: bytes

    @staticmethod
    def project(identifier: str, settings: dict[str, object]) -> dict[str, object]:
        """Exclude access settings and unrelated metadata from the worker reply."""
        return {"id": identifier, **{key: value for key, value in settings.items() if key in FIELDS}}

    @classmethod
    def parse(cls, row: object) -> NetworkObservation:
        """Reject any field outside the comparison contract, even if the SDK supports it."""
        if not isinstance(row, dict) or set(row) - FIELDS - {"id"}:
            raise ValueError("Invalid network observation.")
        fields = row.copy()
        identifier = FieldRules.require_uuid("network", fields.pop("id", None)).lower()
        settings = NetworkFields.validate(fields)
        name, vlan = settings["name"], settings.get("vlan_id")
        if not isinstance(name, str) or (vlan is not None and not isinstance(vlan, int)):
            raise ValueError("Invalid network identity or references.")
        prefixes = tuple(ip_network(row[key]) for key in ("subnet", "subnet6") if key in row)
        return cls(identifier, name, vlan, prefixes, json.dumps(settings, sort_keys=True).encode("ascii"))

    @property
    def key(self) -> str:
        """Detect equivalent names without altering the exact routing reference."""
        return normalize("NFKC", self.name).casefold().strip()

    def conflicts(self, lab: NetworkIndex) -> tuple[str, ...]:
        """Compare the original ranges only. A conflict is not permission to reuse a network."""
        reasons = []
        if self.key in lab.names:
            reasons.append("name")
        if self.vlan in lab.vlans:
            reasons.append("VLAN")
        for prefix in self.prefixes:
            if lab.overlaps(prefix):
                reasons.append(f"IPv{prefix.version}")
        return tuple(reasons)


@dataclass(frozen=True, slots=True, repr=False)
class NetworkIndex:
    """Index each lab observation once. Omitted VLANs cannot establish a conflict."""

    names: frozenset[str]
    vlans: frozenset[int]
    prefixes: tuple[IPv4Network | IPv6Network, ...]

    @classmethod
    def build(cls, rows: tuple[NetworkObservation, ...]) -> NetworkIndex:
        """Keep original address families and explicit values."""
        return cls(
            frozenset(row.key for row in rows),
            frozenset(row.vlan for row in rows if row.vlan is not None),
            tuple(prefix for row in rows for prefix in row.prefixes),
        )

    def overlaps(self, prefix: IPv4Network | IPv6Network) -> bool:
        """Check containment in either direction within one address family."""
        return any(prefix.overlaps(other) for other in self.prefixes if prefix.version == other.version)


@dataclass(frozen=True, slots=True, repr=False)
class NetworkReport:
    """Keep blocked identifiers visible without relying on unsupported network settings."""

    rows: tuple[NetworkObservation, ...]
    blocked: tuple[str, ...]
    fingerprint: str

    @classmethod
    def parse(cls, reply: dict[str, object], scope: SiteScope) -> NetworkReport:
        """Bind the bounded worker projection to both the organization and the selected site."""
        cls._scope(reply, scope)
        raw, blocked = reply["rows"], reply["blocked"]
        if not isinstance(raw, list) or not isinstance(blocked, list) or len(raw) + len(blocked) > 200:
            raise ValueError("Invalid network inventory size.")
        rows = tuple(NetworkObservation.parse(row) for row in raw)
        identifiers = tuple(FieldRules.require_uuid("network", key).lower() for key in blocked)
        keys = {item.identifier for item in rows}.union(identifiers)
        if len(keys) != len(raw) + len(blocked) or len({item.key for item in rows}) != len(rows):
            raise ValueError("The network inventory is ambiguous.")
        return cls(rows, identifiers, SourceEvidence.fingerprint(reply))

    @staticmethod
    def _scope(reply: dict[str, object], scope: SiteScope) -> None:
        """A valid inventory must identify the expected organization and site."""
        if set(reply) != {"ok", "complete", "org_id", "site_id", "rows", "blocked"}:
            raise ValueError("Invalid network inventory envelope.")
        if reply["ok"] is not True or reply["complete"] is not False:
            raise ValueError("Invalid network inventory status.")
        if reply["org_id"] != scope.org_id or reply["site_id"] != scope.site_id:
            raise ValueError("The network scope changed.")

    def lines(self, side: str) -> tuple[str, ...]:
        """Report every observed link, including cycles and missing dependencies."""
        entries = tuple((row.name, tuple(json.loads(row.settings).get("routed_for_networks", []))) for row in self.rows)
        graph = NetworkDependencyResolver.resolve(tuple(row.name for row in self.rows), entries)
        return (
            f"{side} organization networks: {len(self.rows)} supported, {len(self.blocked)} blocked.",
            *(f"{side} blocked network {key}: unsupported or invalid settings." for key in self.blocked),
            *(self._describe(side, row) for row in self.rows),
            *(f"{side} routing reference: {source} -> {target}" for source, target in graph.edges),
            *(f"{side} unresolved network: {name}" for name in graph.missing),
        )

    @staticmethod
    def _describe(side: str, row: NetworkObservation) -> str:
        """Distinguish an omitted prefix or VLAN from an available resource."""
        ranges = ", ".join(map(str, row.prefixes)) or "not reported"
        return f"{side} network {row.name} ({row.identifier}): VLAN {row.vlan or 'not reported'}, prefixes {ranges}."

    def compare(self, lab: NetworkReport) -> tuple[str, ...]:
        """Flag observed collisions before translation without claiming that any other range is free."""
        LOGGER.info("Comparing organization network names, VLANs, and prefixes.")
        lines = [*self.lines("Source"), *lab.lines("Lab")]
        index = NetworkIndex.build(lab.rows)
        for row in self.rows:
            if reasons := row.conflicts(index):
                lines.append(f"Source network {row.name} conflicts with the lab: {', '.join(reasons)}.")
        lines.append("Organization networks do not prove site use. These checks precede translation.")
        LOGGER.debug("Compared %d source and %d lab networks.", len(self.rows), len(lab.rows))
        return tuple(lines)
