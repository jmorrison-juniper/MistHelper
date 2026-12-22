"""Bind device choices to the source and lab inventories that the operator reviewed."""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass

from src.interfaces.campus_clone.discovery.site.devices.rules.field_rules import FieldRules
from src.interfaces.campus_clone.domain.device_selection import Device, DeviceRequest, DeviceSelector
from src.interfaces.campus_clone.domain.plan.source import SourceEvidence
from src.interfaces.campus_clone.domain.selection import SelectionRules, SiteScope
from src.interfaces.campus_clone.planning.addressing.placement.preview import FabricPool, PreviewError

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, repr=False)
class CampusScope:
    """Require distinct sites in different organizations before any site read."""

    msp: str
    source: SiteScope
    destination: SiteScope

    def __post_init__(self) -> None:
        """Reject paths and ambiguous case before comparing the scope with worker evidence."""
        SelectionRules.validate_scope("source", self.source)
        SelectionRules.validate_scope("destination", self.destination)
        SelectionRules.require_distinct_scopes(self.source, self.destination)
        for site in (self.source, self.destination):
            for key in (self.msp, site.org_id, site.site_id):
                if FieldRules.require_uuid("campus identifier", key).lower() != key:
                    raise ValueError("Use lowercase campus identifiers.")


@dataclass(frozen=True, slots=True, repr=False)
class DeviceChoices:
    """Preserve the exact device and component choices across a second comparison."""

    request: DeviceRequest
    components: tuple[str, ...]
    pool: FabricPool | None

    def resolve(self, source: tuple[Device, ...]) -> SelectedDevices:
        """Use the same source selection for the report and every configuration read."""
        selected = DeviceSelector().resolve(self.request, source)
        gateways = tuple(item for item in selected if item.device_type == "gateway")
        requested = self.pool is not None and bool({"routing", "routing_policies"}.intersection(self.components))
        return SelectedDevices(self, selected, gateways if requested else ())


@dataclass(frozen=True, slots=True, repr=False)
class SelectedDevices:
    """Keep requested components separate from the available routing evidence."""

    choices: DeviceChoices
    selected: tuple[Device, ...]
    gateways: tuple[Device, ...]

    @property
    def device_routing(self) -> bool:
        """Never choose two gateways from a larger selection."""
        return len(self.gateways) == 2

    @property
    def interface_switches(self) -> tuple[str, ...]:
        """Do not read device settings for a role or template comparison alone."""
        if self.choices.pool is None or "device_configuration" not in self.choices.components:
            return ()
        return tuple(item.identifier for item in self.selected if item.device_type == "switch")


@dataclass(frozen=True, slots=True, repr=False)
class DeviceSurvey:
    """Keep both lists together so a type choice cannot silently select a new device."""

    scope: CampusScope
    source: tuple[Device, ...]
    lab: tuple[Device, ...]

    def __post_init__(self) -> None:
        """A lab can be empty, but a source must offer a selection."""
        if not self.source:
            raise PreviewError("The source has no devices. Select a different site.")
        for devices, site in ((self.source, self.scope.source), (self.lab, self.scope.destination)):
            if any(device.site_id != site.site_id for device in devices):
                raise PreviewError("A device belongs to a different site. Check both site inventories.")
        identifiers = {device.identifier for device in self.source + self.lab}
        if len(identifiers) != len(self.source) + len(self.lab):
            raise PreviewError("A device ID occurs more than once. Check both site inventories.")

    @property
    def types(self) -> tuple[str, ...]:
        """Offer only types present at the source site."""
        return tuple(sorted({device.device_type for device in self.source}))

    def source_fingerprint(self) -> str:
        """Match the exact private inventory, including devices selected by type."""
        rows = [{"id": item.identifier, "type": item.device_type, "model": item.model} for item in self.source]
        return SourceEvidence.fingerprint({"ok": True, "rows": rows})

    def report(self, selection: SelectedDevices, labels: dict[str, str]) -> tuple[str, ...]:
        """Compare quantities only. A count cannot prove that the lab hardware is suitable."""
        components = selection.choices.components
        if not components or len(set(components)) != len(components) or not set(components) <= labels.keys():
            raise PreviewError("Select one or more listed components without duplicates.")
        LOGGER.info("Comparing the selected source devices with the lab inventory.")
        capacity = DeviceCapacity(selection.selected, self.lab)
        lines = [
            f"MSP: {self.scope.msp}",
            f"Source organization: {self.scope.source.org_id} / site: {self.scope.source.site_id}",
            f"Lab organization: {self.scope.destination.org_id} / site: {self.scope.destination.site_id}",
            *(f"Selected: {item.label}" for item in selection.selected),
            *(f"Requested: {labels[key]}" for key in components),
            *capacity.counts(),
            *capacity.models(),
            "The model counts do not verify roles, port capacity, availability, or connectivity.",
            "This report does not copy settings, assign devices, or authorize changes.",
        ]
        LOGGER.debug("Compared %d devices for %d requested components.", len(selection.selected), len(components))
        return tuple(lines)


@dataclass(frozen=True, slots=True, repr=False)
class DeviceCapacity:
    """Compare the selected inventory without inferring a physical device mapping."""

    selected: tuple[Device, ...]
    lab: tuple[Device, ...]

    def counts(self) -> tuple[str, ...]:
        """Count each selected ID once even when its type is also selected."""
        requested = Counter(item.device_type for item in self.selected)
        lab = Counter(item.device_type for item in self.lab)
        return tuple(
            f"{kind}: requested {count}, lab {lab[kind]}, shortage {max(0, count - lab[kind])}"
            for kind, count in sorted(requested.items())
        )

    def models(self) -> tuple[str, ...]:
        """Show alternate lab models only for requested types. Never pair devices by position."""
        types = {device.device_type for device in self.selected}
        requested = Counter((device.device_type, device.model) for device in self.selected)
        lab = Counter((device.device_type, device.model) for device in self.lab if device.device_type in types)
        keys = sorted(requested.keys() | lab.keys(), key=lambda pair: (pair[0], pair[1] or ""))
        return tuple(
            f"{kind} model {model or 'unavailable'}: requested {requested[kind, model]}, lab {lab[kind, model]}"
            + (". No match inferred." if model is None else "")
            for kind, model in keys
        )
