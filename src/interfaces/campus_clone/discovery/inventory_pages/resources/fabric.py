"""Check site EVPN evidence against the original inventory before either interface shows it."""

from __future__ import annotations

import json
import logging
from collections import Counter
from dataclasses import dataclass

from src.interfaces.campus_clone.discovery.evpn.schemas.checks.switch import SwitchFieldRules
from src.interfaces.campus_clone.discovery.evpn.schemas.foundation.limits import MAX_SWITCHES
from src.interfaces.campus_clone.discovery.evpn.schemas.records.dependencies import FabricDependencies
from src.interfaces.campus_clone.discovery.evpn.schemas.records.placement import MemberPools
from src.interfaces.campus_clone.discovery.inventory_pages.resources.templates import LabPrefixes
from src.interfaces.campus_clone.discovery.site.devices.behavior.switch_interfaces import SwitchInterfaces
from src.interfaces.campus_clone.discovery.site.devices.schema.routers import RouterPair
from src.interfaces.campus_clone.domain.device_selection import Device
from src.interfaces.campus_clone.domain.plan.source import SourceEvidence
from src.interfaces.campus_clone.domain.selection import SiteScope
from src.interfaces.campus_clone.planning.addressing.placement.advisory import WanComparison
from src.interfaces.campus_clone.planning.addressing.placement.preview import FabricPool, LabPreview, PreviewError
from src.interfaces.campus_clone.planning.composition import AssignedTemplate, GatewayPairComposition
from src.interfaces.campus_clone.planning.composition.networks import NetworkReport
from src.interfaces.campus_clone.planning.evpn_options import EvpnOptionsSchema
from src.interfaces.campus_clone.planning.routing.gateway.schema import FabricDocument
from src.mist.access.auth.operator.worker.campus.schema import CampusRequest, CampusRows

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, repr=False)
class DeviceRouting:
    """Bind explicit device settings to the original source selection, not a template."""

    site: SiteScope
    gateways: tuple[Device, ...]

    def parse(self, reply: object) -> RouterPair:
        """Reject changed scope, order, or model before applying the lab map."""
        if not isinstance(reply, dict) or set(reply) != {"ok", "complete", "org_id", "site_id", "routers"}:
            raise ValueError("Invalid gateway evidence.")
        CampusRows.bounded(reply)
        if reply["ok"] is not True or reply["complete"] is not False:
            raise ValueError("Invalid gateway report status.")
        if (reply["org_id"], reply["site_id"]) != (self.site.org_id, self.site.site_id):
            raise ValueError("The source site changed.")
        pair = RouterPair.checked(reply["routers"], tuple(device.identifier for device in self.gateways))
        for device, row in zip(self.gateways, pair.rows(), strict=True):
            if device.model != row["model"]:
                raise ValueError("The source gateway model changed.")
        return pair

    @staticmethod
    def lines(pair: RouterPair, preview: LabPreview) -> tuple[str, ...]:
        """Use only the networks in this fabric and keep all device settings read-only."""
        try:
            fabric = FabricDocument.parse(json.loads(preview.routing)["fabric"])
            routing = GatewayPairComposition(preview.prefixes).device_routes(pair.rows(), fabric)
        except (ValueError, TypeError, RecursionError):
            LOGGER.error("Cannot translate both selected gateway configurations.")
            message = "Check both gateway router IDs, LAN peers, static routes, policies, and address ranges."
            raise PreviewError(message) from None
        return (
            "Device routing: two source gateways. The report shows explicit LAN BGP, BFD, policies, and static routes.",
            "Static interfaces require matching device and fabric subnets. The report omits inherited addresses.",
            "The preview does not combine inherited settings or verify ports, other routes, or live peers.",
            "No device will change.",
            json.dumps(routing, indent=2, ensure_ascii=True, allow_nan=False),
            *WanComparison.devices(routing),
        )


@dataclass(frozen=True, slots=True, repr=False)
class SwitchRole:
    """Use only a role that the worker tied to a listed topology and a specific switch."""

    identifier: str
    topology: str | None
    role: str | None

    @classmethod
    def parse(cls, row: object, device: Device, topologies: set[str]) -> SwitchRole:
        """Reject stale devices, unexpected fields, and partial membership evidence."""
        if not isinstance(row, dict) or set(row) != {"id", "model", "topology_id", "role"}:
            raise ValueError("Invalid fabric switch fields.")
        if row["id"] != device.identifier or row["model"] != device.model:
            raise ValueError("The switch inventory changed.")
        if row["topology_id"] is None and row["role"] is None:
            return cls(device.identifier, None, None)
        topology = CampusRequest.identifier(row["topology_id"])
        if topology not in topologies:
            raise ValueError("The switch topology is not listed.")
        return cls(device.identifier, topology, SwitchFieldRules.require_role("switch", row["role"]))

    def line(self, side: str) -> str:
        """Distinguish the Mist role code none from missing evidence."""
        label = f"{side} switch {self.identifier}"
        if self.role is None:
            return f"{label}: role unavailable."
        return f"{label}: role {self.role}, topology {self.topology}."


class FabricEvidence:
    """Check the private reply before either interface can use a site report."""

    @staticmethod
    def dependencies(
        reply: dict[str, object],
        options: tuple[tuple[str, bytes], ...],
        switches: tuple[SwitchRole, ...],
        unmatched: int,
    ) -> FabricDependencies:
        """Only a planning reply can have links after the scope check."""
        if "dependencies" not in reply:
            return FabricDependencies(())
        roles = {
            item.identifier: (item.topology, item.role)
            for item in switches
            if item.topology is not None and item.role is not None
        }
        pools = {key: MemberPools.read(FabricEvidence.decode(settings)) for key, settings in options}
        return FabricDependencies.parse(reply["dependencies"], pools, roles, unmatched)

    @staticmethod
    def scope(reply: dict[str, object], site: str, planning: bool, interfaces: bool = False) -> None:
        """Only an explicit planning request can receive site settings."""
        fields = {"ok", "complete", "site_id", "topologies", "unmatched", "rows"}
        if planning:
            fields.update(("options", "dependencies"))
            if interfaces:
                fields.update(("interfaces", "interface_sources"))
        if set(reply) != fields or reply["ok"] is not True or reply["complete"] is not False:
            raise ValueError("Invalid fabric evidence.")
        if reply["site_id"] != site:
            raise ValueError("Cannot verify the fabric scope.")

    @staticmethod
    def unmatched(unmatched: object, count: int, switches: tuple[SwitchRole, ...]) -> int:
        """Do not accept more members than the validated site topologies can hold."""
        if not isinstance(unmatched, int) or isinstance(unmatched, bool) or unmatched < 0:
            raise ValueError("Invalid unmatched member count.")
        if unmatched + sum(item.role is not None for item in switches) > count * MAX_SWITCHES:
            raise ValueError("The member count exceeds the topology limit.")
        return unmatched

    @staticmethod
    def topologies(values: object) -> set[str]:
        """Reject duplicate or unbounded topology identifiers before matching members."""
        if not isinstance(values, list) or len(values) > 5:
            raise ValueError("Invalid site topology list.")
        identifiers = {CampusRequest.identifier(value) for value in values}
        if len(identifiers) != len(values):
            raise ValueError("Duplicate site topology.")
        return identifiers

    @staticmethod
    def decode(settings: bytes | None) -> dict[str, object]:
        """Keep damaged private JSON out of the operator error and its exception context."""
        if settings is not None:
            try:
                return EvpnOptionsSchema.validate(json.loads(settings), "options")
            except (ValueError, RecursionError):
                LOGGER.error("Cannot verify the saved site EVPN settings.")
        raise PreviewError("Read both sites again. The EVPN settings are missing or invalid.")


@dataclass(frozen=True, slots=True, repr=False)
class FabricReport:
    """Compare the selected switches with lab members without assuming that roles are interchangeable."""

    count: int
    unmatched: int
    switches: tuple[SwitchRole, ...]
    options: tuple[tuple[str, bytes], ...]
    fingerprint: str
    dependencies: FabricDependencies
    interfaces: SwitchInterfaces = SwitchInterfaces(())

    @classmethod
    def parse(
        cls,
        reply: dict[str, object],
        site: str,
        devices: tuple[Device, ...],
        planning: bool = False,
        selected: tuple[str, ...] = (),
    ) -> FabricReport:
        """Verify all switch IDs and models, including switches outside the selection."""
        FabricEvidence.scope(reply, site, planning, bool(selected))
        rows = CampusRows.bounded(reply)["rows"]
        expected = tuple(device for device in devices if device.device_type == "switch")
        if not isinstance(rows, list) or len(rows) != len(expected):
            raise ValueError("The switch count changed.")
        ids = FabricEvidence.topologies(reply["topologies"])
        switches = tuple(SwitchRole.parse(row, item, ids) for row, item in zip(rows, expected, strict=True))
        options = FabricSettings.parse(reply["options"], ids) if planning else ()
        unmatched = FabricEvidence.unmatched(reply["unmatched"], len(ids), switches)
        return cls(
            len(ids),
            unmatched,
            switches,
            options,
            SourceEvidence.fingerprint(reply),
            FabricEvidence.dependencies(reply, options, switches, unmatched),
            SwitchInterfaces.report(reply, selected),
        )

    def interface_lines(self, result: LabPreview) -> tuple[str, ...]:
        """Keep the proposed switch settings separate from the template bodies."""
        if not self.interfaces.devices:
            return ()
        try:
            fabric = FabricDocument.parse(json.loads(result.routing)["fabric"])
            targets = self.interfaces.translate(list(fabric.networks), dict(result.prefixes))
        except ValueError:
            LOGGER.error("The selected switch interfaces do not match the translated fabric.")
            raise PreviewError("Check selected switch network names, VLANs, and subnets against the fabric.") from None
        lines = ["Device configuration: additional static switch interfaces only. No device will change."]
        for (identifier, settings), origins in zip(targets.items(), self.interfaces.origins, strict=True):
            lines.append(f"Interface sources for {identifier}: {', '.join(origins) or 'unavailable'}.")
            if settings:
                detail = json.dumps(settings, ensure_ascii=True, sort_keys=True)
            else:
                detail = "no interface map" if settings is None else "empty interface map"
            lines.append(f"Source switch {identifier}: {detail}")
        return tuple(lines)

    def lines(self, side: str, selected: set[str] | None = None) -> tuple[str, ...]:
        """Show site totals separately from the selected switch roles."""
        header = f"{side} site topologies: {self.count}. Unmatched members: {self.unmatched}."
        return (header, *(item.line(side) for item in self.switches if selected is None or item.identifier in selected))

    def compare(self, lab: FabricReport, selected: tuple[Device, ...]) -> tuple[str, ...]:
        """Exclude unobserved roles and the explicit none code from role capacity."""
        identifiers = {item.identifier for item in selected}
        source = Counter(item.role for item in self.switches if item.identifier in identifiers)
        target = Counter(item.role for item in lab.switches)
        roles = sorted(role for role in source if role not in (None, "none"))
        return (
            *self.lines("Source", identifiers),
            *lab.lines("Lab"),
            *(f"EVPN role {role}: requested {source[role]}, lab {target[role]}" for role in roles),
            "Site EVPN roles do not prove complete membership, available ports, or permission to attach devices.",
        )


@dataclass(frozen=True, slots=True, repr=False)
class FabricSettings:
    """Bind the source options to selected switch roles and all observed lab pools."""

    source: FabricReport
    lab: FabricReport
    exclusions: LabPrefixes
    templates: tuple[AssignedTemplate, ...] = ()

    @staticmethod
    def parse(raw: object, expected: set[str]) -> tuple[tuple[str, bytes], ...]:
        """Require settings for exactly the topologies that the worker observed."""
        if not isinstance(raw, dict) or set(raw) != expected:
            raise ValueError("The EVPN options do not match the listed topologies.")
        return tuple(
            (key, json.dumps(EvpnOptionsSchema.validate(raw[key], "options"), sort_keys=True).encode("ascii"))
            for key in sorted(expected)
        )

    def selected_topology(self, selected: tuple[Device, ...]) -> str:
        """Refuse a missing role and a selection that spans multiple collision domains."""
        identifiers = {device.identifier for device in selected if device.device_type == "switch"}
        members = [member for member in self.source.switches if member.identifier in identifiers]
        if not members or len(members) != len(identifiers):
            raise PreviewError("Select switches with verified site EVPN roles for the address preview.")
        return self._single_topology(members)

    @staticmethod
    def _single_topology(members: list[SwitchRole]) -> str:
        """An explicit none role cannot identify a usable switch assignment."""
        if any(item.role in (None, "none") for item in members):
            raise PreviewError("Select switches with verified site EVPN roles for the address preview.")
        topology = members[0].topology
        if topology is None or any(item.topology != topology for item in members):
            raise PreviewError("Select switches from one source site topology.")
        return topology

    def preview(
        self,
        selected: tuple[Device, ...],
        networks: tuple[NetworkReport, NetworkReport],
        pool: FabricPool,
        routers: RouterPair | None = None,
    ) -> tuple[LabPreview, tuple[str, ...]]:
        """Keep the address map separate from the display text for a later comparison."""
        topology = self.selected_topology(selected)
        options = FabricEvidence.decode(dict(self.source.options).get(topology))
        excluded = self.exclusions.combined()
        for _, settings in self.lab.options:
            excluded.update(EvpnOptionsSchema.protected_prefixes(FabricEvidence.decode(settings)))
        try:
            devices = FabricPool.DeviceInputs.read(self.source.interfaces, routers)
            result = pool.translate(options, networks, excluded, self.templates, devices)
            targets = MemberPools.read(options, dict(result.prefixes))
            members = self.source.dependencies.lines(topology, {item.identifier for item in selected}, targets)
        except PreviewError:
            raise
        except ValueError:
            raise PreviewError("Check the lab pool, source address ranges, and network dependencies.") from None
        lines = self._lines(topology, members, pool, result)
        return result, (*lines, *self.source.interface_lines(result))

    def _lines(self, topology: str, members: tuple[str, ...], pool: FabricPool, result: LabPreview) -> tuple[str, ...]:
        """Report the proposed map and its scope without granting permission to write."""
        return (
            f"Address preview for source topology {topology}. This comparison makes no changes.",
            *members,
            f"Lab pool: {pool.pool}. Operator protections: {pool.protected}.",
            *self.exclusions.lines(),
            "Protect dynamic and unreported routes separately. The check cannot verify live connectivity.",
            *(f"Prefix: {source} -> {target}" for source, target in result.prefixes),
            f"Translated source templates: {len(self.templates)}. Only supported assigned settings appear.",
            f"Application services: {sum(len(item.services) for item in self.templates)}. Gateway templates only.",
            "Template routing does not establish device overrides or verify a dual-router deployment.",
            "Check site use, shared names, management routes, transit routes, and inherited settings separately.",
            result.routing,
        )
