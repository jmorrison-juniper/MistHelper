"""Validate the reduced generation report independently of private Mist hardware addresses."""

from __future__ import annotations

import json
from dataclasses import dataclass

from src.interfaces.campus_clone.discovery.evpn.schemas.checks.switch import SwitchFieldRules
from src.interfaces.campus_clone.domain.plan.source import SwitchIds
from src.interfaces.campus_clone.planning.addressing.placement.preview import LabInputs, LabPreview
from src.interfaces.campus_clone.planning.evpn_options import EvpnOptionsSchema
from src.mist.access.auth.operator.worker.campus.staging.inventory.generation import BuildOptions, PortRoles
from src.mist.access.auth.operator.worker.campus.staging.schema import BuildRequest
from src.mist.access.auth.operator.worker.campus.templates import Record


class ReportFields:
    """Validate the two nested lists before the interface formats any row."""

    REQUIRED = {
        "labels",
        "topology",
        "prefixes",
        "exclusions",
        "options",
        "switches",
        "models",
        "pod_names",
        "port_roles",
        "port_overrides",
    }

    @staticmethod
    def statuses(value: object, keys: set[str]) -> dict[str, str]:
        """Accept only a complete set of requested device or origin comparisons."""
        if not isinstance(value, dict) or value.keys() != keys:
            raise ValueError("Incomplete EVPN port comparison.")
        if any(status not in PortRoles.STATUSES for status in value.values()):
            raise ValueError("Invalid EVPN port comparison.")
        return value

    @staticmethod
    def prefixes(value: object) -> str:
        """Reject incomplete or malformed prefix pairs before reconstruction."""
        if not isinstance(value, list) or not 1 <= len(value) <= 32:
            raise ValueError("Incomplete EVPN translation list.")
        if not all(isinstance(pair, list) and len(pair) == 2 for pair in value):
            raise ValueError("Invalid EVPN prefix pair.")
        return ",".join(pair[0] for pair in value)

    @staticmethod
    def switch(row: object, targets: set[str]) -> str:
        """Validate a single target and its ordered peer lists."""
        links = {"uplinks", "downlinks", "esilaglinks"}
        if not isinstance(row, dict) or set(row) - links - {"device", "role", "pod", "pods"}:
            raise ValueError("Unexpected EVPN switch settings.")
        target = row.get("device")
        if (
            not isinstance(target, str)
            or target not in targets
            or SwitchFieldRules.require_role("role", row.get("role")) == "none"
        ):
            raise ValueError("Invalid EVPN switch or role.")
        SwitchFieldRules.optional_int("pod", row.get("pod"), 1, 255)
        SwitchFieldRules.pods(row)
        for key in links.intersection(row):
            if not set(SwitchIds.parse(row[key])) <= targets - {target}:
                raise ValueError("Invalid EVPN peer.")
        return target


@dataclass(frozen=True, slots=True, repr=False)
class BuildReport:
    """Show only reviewed lab IDs, switch roles, ordered links, and translated infrastructure."""

    request: BuildRequest
    models: tuple[str, ...]

    def lines(self, value: object) -> tuple[str, ...]:
        """Reject extra fields, private identifiers, and an incomplete address map."""
        if not isinstance(value, dict) or set(value) != ReportFields.REQUIRED or value["models"] != list(self.models):
            raise ValueError("The EVPN build review changed.")
        topology = SwitchIds.required([value["topology"]])[0]
        source, lab = self._labels(value["labels"])
        settings = self._settings(value)
        names = SwitchFieldRules.pod_names(value) if value["pod_names"] is not None else None
        return (
            f"MSP: {self.request.msp}",
            f"Source: {source[0]} ({self.request.source.org_id}) / {source[1]} ({self.request.source.site_id})",
            f"Lab: {lab[0]} ({self.request.destination.org_id}) / {lab[1]} ({self.request.destination.site_id})",
            f"Source topology: {topology}. Lab build: {self.request.name}. overwrite=false.",
            *self._pairs(value["port_roles"], value["port_overrides"]),
            "The review compares each override separately. It does not determine which setting takes priority.",
            "Direct roles exclude inherited settings and cabling. The generation result excludes the port comparison.",
            *settings,
            "Pod names: " + ("not supplied" if names is None else json.dumps(dict(names))),
            *self._members(value["switches"]),
            "Warning: Another client can change the lab after the check. This request does not activate EVPN. "
            "It excludes ports, member overrides, tenant networks, and policies. It cannot verify connectivity.",
        )

    def _pairs(self, roles: object, overrides: object) -> tuple[str, ...]:
        """Require one recognized status for every mapped lab switch before displaying any pair."""
        targets = set(self.request.targets)
        direct = ReportFields.statuses(roles, targets)
        if not isinstance(overrides, dict) or overrides.keys() != targets:
            raise ValueError("Incomplete EVPN port comparison.")
        comparisons = {key: ReportFields.statuses(row, set(PortRoles.ORIGINS)) for key, row in overrides.items()}
        pairs = zip(self.request.members, self.request.targets, self.models, strict=True)
        return tuple(
            f"{model}: {member} -> {target}. Direct fabric port roles: {direct[target]}. "
            f"Source overrides against direct lab roles: member {comparisons[target]['member']}, "
            f"topology {comparisons[target]['topology']}."
            for member, target, model in pairs
        )

    @staticmethod
    def _labels(value: object) -> list[list[str]]:
        """Require the organization and site names from both authorized scopes."""
        if not isinstance(value, list) or len(value) != 2:
            raise ValueError("Missing EVPN scope labels.")
        if not all(isinstance(pair, list) and len(pair) == 2 for pair in value):
            raise ValueError("Invalid EVPN scope labels.")
        return [[Record.name(label) for label in pair] for pair in value]

    def _settings(self, report: dict[str, object]) -> tuple[str, ...]:
        """Recompute the complete allocation from the reviewed inputs and additional lab protections."""
        pairs, excluded = report["prefixes"], report["exclusions"]
        inputs = self.request.allocation
        if not isinstance(excluded, list) or not isinstance(pairs, list):
            raise ValueError("Incomplete EVPN protection evidence.")
        if LabInputs.pool_inputs(inputs.pool, inputs.protected).additional(set(excluded)) != tuple(excluded):
            raise ValueError("Unexpected EVPN exclusion.")
        sources = ReportFields.prefixes(pairs)
        preview = LabPreview.build(sources, inputs.pool, ",".join((inputs.protected, *excluded)), "")
        options = EvpnOptionsSchema.validate(report["options"], "options")
        if pairs != [list(pair) for pair in preview.prefixes]:
            raise ValueError("Invalid EVPN translations.")
        if sorted(BuildOptions.prefixes(options)) != sorted(pair[1] for pair in pairs):
            raise ValueError("Unexpected EVPN pools.")
        return (
            f"Lab pool: {inputs.pool}. Protected: {inputs.protected}.",
            f"Additional lab protections: {', '.join(excluded) or 'none'}.",
            *(f"Prefix: {source} -> {target}" for source, target in preview.prefixes),
            json.dumps(options, sort_keys=True),
        )

    def _members(self, rows: object) -> tuple[str, ...]:
        """Never render a MAC, a foreign peer, or an unreviewed setting."""
        targets = set(self.request.targets)
        if not isinstance(rows, list) or len(rows) != len(targets):
            raise ValueError("Incomplete EVPN switch list.")
        seen: set[str] = set()
        output = []
        for row in rows:
            target = ReportFields.switch(row, targets)
            if target in seen:
                raise ValueError("Repeated EVPN switch.")
            seen.add(target)
            settings = {key: value for key, value in row.items() if key != "device"}
            output.append(f"Lab switch {target}: {json.dumps(settings, sort_keys=True)}")
        return tuple(output)
