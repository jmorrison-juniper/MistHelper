"""Map only writable infrastructure fields and compare the generated lab member settings."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

from src.interfaces.campus_clone.discovery.evpn.schemas.checks.switch import SwitchFieldRules
from src.interfaces.campus_clone.discovery.evpn.schemas.records.placement import MemberPools
from src.interfaces.campus_clone.discovery.evpn.schemas.records.topology import EvpnSwitchMember, EvpnTopologyDetail
from src.interfaces.campus_clone.discovery.evpn.site import FabricPools
from src.interfaces.campus_clone.discovery.evpn.validation import TopologyMembers
from src.interfaces.campus_clone.planning.composition.templates import TemplateSubnets
from src.interfaces.campus_clone.planning.evpn_options import EvpnOptionsPlanner, EvpnOptionsSchema
from src.mist.access.auth.operator.worker.campus.staging.inventory import LabNetworks
from src.mist.access.auth.operator.worker.campus.staging.inventory.generation import BuildOptions, BuildResult
from src.mist.access.auth.operator.worker.campus.staging.schema import Allocation, BuildRequest
from src.mist.access.auth.operator.worker.campus.templates import Record

LOGGER = logging.getLogger(__name__)


class MemberChecks:
    """Keep peer identity and generated address evidence independent."""

    @staticmethod
    def links(member: EvpnSwitchMember, mapping: dict[str, str]) -> dict[str, object]:
        """Do not confuse a missing list with an explicitly empty list."""
        result: dict[str, object] = {}
        for key, peers in zip(("uplinks", "downlinks", "esilaglinks"), member.links, strict=True):
            if peers is None:
                continue
            if member.mac in peers or not set(peers) <= mapping.keys() or len(peers) != len(set(peers)):
                raise ValueError("Invalid EVPN relationship.")
            result[key] = [mapping[peer] for peer in peers]
        return result

    @staticmethod
    def offsets(expected: object, returned: object) -> bool:
        """Compare only reported positions, not the private address fingerprints."""
        if not isinstance(expected, dict) or not isinstance(returned, dict):
            raise ValueError("Missing EVPN member address evidence.")
        if returned.get("router") == "unmapped" or "unmapped" in returned.get("downlinks", []):
            return False
        return all(value == returned.get(key) for key, value in expected.items() if key != "fingerprint")

    @staticmethod
    def response(request: BuildRequest, reply: object) -> dict[str, object]:
        """Reject any reported persistence or conflicting scope before comparing generated settings."""
        data = Record.detail(reply)
        scope = request.destination
        owners = {"org_id": scope.org_id, "site_id": scope.site_id, "name": request.name}
        if (
            any(data.get(key, value) != value for key, value in owners.items())
            or data.get("overwrite", False) is not False
        ):
            raise ValueError("Unexpected EVPN response scope.")
        return data


@dataclass(frozen=True, slots=True, repr=False)
class Infrastructure:
    """Keep the original member addresses inside the worker for the offset comparison."""

    source: EvpnTopologyDetail
    options: str
    prefixes: tuple[tuple[str, str], ...]

    @classmethod
    def translate(cls, source: EvpnTopologyDetail, inputs: Allocation, exclusions: tuple[str, ...]) -> Infrastructure:
        """Require explicit infrastructure, without introducing defaults or unresolved tenant names."""
        LOGGER.info("Translating the explicit EVPN infrastructure pools.")
        options = FabricPools((source,)).options()[source.topology_id.lower()]
        prefixes = BuildOptions.prefixes(options)
        allocation = Allocation(",".join(TemplateSubnets.combine(prefixes)), inputs.pool, inputs.protected)
        preview = LabNetworks.preview(allocation, exclusions)
        mapped = EvpnOptionsPlanner().preview(options, dict(preview.prefixes).__getitem__)
        LOGGER.debug("Translated %d EVPN infrastructure pools.", len(prefixes))
        return cls(source, json.dumps(mapped.options, sort_keys=True), preview.prefixes)

    def members(self, mapping: dict[str, str]) -> list[dict[str, object]]:
        """Use source order and explicit peers, never generated IDs or observed addresses."""
        rows = []
        if set(mapping) != {member.mac for member in self.source.switches}:
            raise ValueError("Supply one complete topology.")
        for member in self.source.switches:
            if member.role == "none":
                raise ValueError("Each member requires an EVPN role.")
            row: dict[str, object] = {"mac": mapping[member.mac], "role": member.role}
            if member.pod is not None:
                row["pod"] = member.pod
            if member.pods is not None:
                row["pods"] = list(member.pods)
            row.update(MemberChecks.links(member, mapping))
            rows.append(row)
        return rows

    def compare(self, request: BuildRequest, reply: object, expected: list[dict[str, object]]) -> BuildResult:
        """Do not interpret a different response scope or membership as a valid lab build."""
        data = MemberChecks.response(request, reply)
        actual = TopologyMembers.parse(data.get("switches"))
        planned = TopologyMembers.parse(expected)
        if tuple(item.mac for item in actual) != tuple(item.mac for item in planned):
            raise ValueError("The generated members do not match the requested lab switches.")
        options = EvpnOptionsSchema.validate(data.get("evpn_options"), "options")
        names = SwitchFieldRules.pod_names(data)
        if json.dumps(options, sort_keys=True) != self.options:
            return BuildResult("different", "routing settings")
        if names != self.source.settings.pod_names:
            return BuildResult("different", "pod names")
        for member, target in zip(actual, planned, strict=True):
            if (member.role, member.pod, member.pods, member.links) != (
                target.role,
                target.pod,
                target.pods,
                target.links,
            ):
                return BuildResult("different", "membership")
        return BuildResult("generated") if self._addresses(actual) else BuildResult("different", "addresses")

    def _addresses(self, actual: tuple[EvpnSwitchMember, ...]) -> bool:
        """Compare ordered downlink offsets separately from the ordered peer relationship."""
        source = FabricPools((self.source,)).options()[self.source.topology_id.lower()]
        before, after = MemberPools.read(source), MemberPools.read(json.loads(self.options))
        routers = [member.addresses.router_id for member in actual]
        if None in routers or len(set(routers)) != len(routers):
            return False
        for original, generated in zip(self.source.switches, actual, strict=True):
            expected = before.project(original.addresses).get("placement", {})
            returned = after.project(generated.addresses).get("placement", {})
            if not MemberChecks.offsets(expected, returned):
                return False
        return True
