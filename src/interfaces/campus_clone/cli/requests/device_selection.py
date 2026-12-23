"""Select candidate devices from a read-only source inventory for a clone request."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from src.interfaces.campus_clone.cli.models import SelectionStatus
from src.interfaces.campus_clone.cli.validation import ChoiceValidator, SelectionValidationError
from src.interfaces.campus_clone.discovery.evpn.schemas.records.dependencies import MemberLinks
from src.interfaces.campus_clone.discovery.inventory_pages.resources.fabric import FabricReport
from src.interfaces.campus_clone.discovery.inventory_pages.resources.selection import DeviceSurvey
from src.interfaces.campus_clone.domain.device_selection import Device, DeviceRequest, DeviceSelectionError
from src.interfaces.campus_clone.planning.addressing.placement.preview import PreviewError

LOGGER = logging.getLogger(__name__)


class DeviceConsole(Protocol):
    """Describe the operator input and output used for device selection."""

    def ask(self, prompt: str) -> str:
        """Return one line from the operator."""

    def show(self, text: str) -> None:
        """Show one line to the operator."""


@dataclass(frozen=True)
class DeviceSelectionOutcome:
    """Hold the selected device IDs without authorizing any changes."""

    status: SelectionStatus
    reason: str
    device_ids: tuple[str, ...] = ()


class DeviceSelectionCli:
    """Let an operator select device numbers and types from candidate records."""

    def __init__(
        self,
        console: DeviceConsole,
        resolve: Callable[[DeviceRequest, tuple[Device, ...]], tuple[Device, ...]],
    ) -> None:
        """Store the console and the injected selection resolver."""
        self._console = console
        self._resolve = resolve

    def run(self, site_id: str, devices: tuple[Device, ...]) -> DeviceSelectionOutcome:
        """Show candidates and resolve one selection, or stop without a selection."""
        try:
            return self._select(site_id, devices)
        except KeyboardInterrupt:
            LOGGER.info("Device selection was interrupted")
            return DeviceSelectionOutcome(SelectionStatus.CANCELLED, "Device selection was cancelled.")

    @staticmethod
    def numbered(devices: tuple[Device, ...]) -> tuple[str, ...]:
        """Use the same row numbers for an individual selection and a device pair."""
        return tuple(f"{number}. {device.label}" for number, device in enumerate(devices, 1))

    def _select(self, site_id: str, devices: tuple[Device, ...]) -> DeviceSelectionOutcome:
        """Bound the operator attempts before returning a final result."""
        if not devices:
            self._console.show("No source devices were found. No selection was accepted.")
            return DeviceSelectionOutcome(SelectionStatus.FAILED, "No source devices were found.")
        self._console.show("The device list is not a proven consistent snapshot.")
        for line in self.numbered(devices):
            self._console.show(line)
        for _ in range(5):
            outcome = self._attempt(site_id, devices)
            if outcome is not None:
                return outcome
        self._console.show("Too many invalid device selections. No selection was accepted.")
        return DeviceSelectionOutcome(SelectionStatus.FAILED, "Too many invalid device selections.")

    def _attempt(self, site_id: str, devices: tuple[Device, ...]) -> DeviceSelectionOutcome | None:
        """Read and validate one choice without exposing rejected input."""
        LOGGER.info("Reading a device selection")
        try:
            answer = self._console.ask("Enter device numbers or type:<type>, separated by commas, or q to cancel: ")
        except (EOFError, KeyboardInterrupt):
            LOGGER.info("Device selection ended before input was received")
            return DeviceSelectionOutcome(SelectionStatus.CANCELLED, "Device selection was cancelled.")
        LOGGER.debug("Received a device selection")
        if answer.strip().casefold() in {"q", "quit"}:
            return DeviceSelectionOutcome(SelectionStatus.CANCELLED, "Device selection was cancelled.")
        LOGGER.info("Validating the device selection")
        try:
            request = self._request(site_id, answer, devices)
            selected = self._resolve(request, devices)
        except DeviceSelectionError:
            LOGGER.error("The device selection was not valid")
            self._console.show("The device selection is not valid.")
            return None
        LOGGER.debug("Validated a selection of %d devices", len(selected))
        for device in selected:
            self._console.show(f"Selected: {device.label}")
        return DeviceSelectionOutcome(
            SelectionStatus.SELECTED, "Device selection recorded.", tuple(device.identifier for device in selected)
        )

    @staticmethod
    def _request(site_id: str, answer: str, devices: tuple[Device, ...]) -> DeviceRequest:
        """Convert device numbers and type names to an explicit selection request."""
        identifiers: list[str] = []
        types: list[str] = []
        for entry in answer.split(","):
            value = entry.strip()
            if value.casefold().startswith("type:"):
                types.append(value[5:].strip())
            elif value.isascii() and value.isdecimal() and len(value) <= 8 and 1 <= int(value) <= len(devices):
                identifiers.append(devices[int(value) - 1].identifier)
            else:
                raise DeviceSelectionError("Device choice is invalid")
        return DeviceRequest(site_id=site_id, device_ids=tuple(identifiers), device_types=tuple(types))


@dataclass(frozen=True, slots=True, repr=False)
class DeviceMap:
    """Keep explicit hardware choices separate from a template or profile approval."""

    pairs: tuple[tuple[Device, Device], ...]

    @classmethod
    def parse(cls, survey: DeviceSurvey, text: str) -> DeviceMap:
        """Resolve each number against the list that the operator saw."""
        if not text or len(text) > 2048 or text.count(",") >= 200:
            raise PreviewError("Supply 1 to 200 source:lab pairs.")
        LOGGER.info("Checking the device pairs against both inventories.")
        try:
            pairs = tuple(cls._pair(survey, entry) for entry in text.split(","))
        except SelectionValidationError:
            raise PreviewError("Use listed device numbers in each source:lab pair.") from None
        if len({device.identifier for pair in pairs for device in pair}) != 2 * len(pairs):
            raise PreviewError("Use each source and lab device only once.")
        LOGGER.debug("Verified the models of %d device pairs.", len(pairs))
        return cls(pairs)

    @staticmethod
    def _pair(survey: DeviceSurvey, entry: str) -> tuple[Device, Device]:
        """Never treat two missing models as a match."""
        left, _, right = entry.partition(":")
        index = ChoiceValidator().menu_index
        source = survey.source[index(left, len(survey.source))]
        lab = survey.lab[index(right, len(survey.lab))]
        if source.device_type not in ("switch", "gateway") or source.device_type != lab.device_type:
            raise PreviewError("Pair each switch with a switch and each gateway with a gateway.")
        if not source.model or source.model != lab.model:
            raise PreviewError("Each pair needs the same known model at both sites.")
        return source, lab

    @property
    def switches(self) -> dict[str, str]:
        """Keep gateway IDs outside the EVPN member namespace."""
        return {source.identifier: lab.identifier for source, lab in self.pairs if source.device_type == "switch"}

    def links(self, source: FabricReport, lab: FabricReport) -> tuple[str, ...]:
        """Resolve a complete source topology before displaying any translated links."""
        switches = self.switches
        targets = {item.identifier for item in lab.switches if item.topology is None}
        if lab.unmatched or not targets.issuperset(switches.values()):
            raise PreviewError("Check unresolved lab members. Use only switches without a reported site membership.")
        LOGGER.info("Checking all members of the selected source topology.")
        topology, members = self._topology(source, switches)
        # Peer numbers use the original topology order, not the order of the operator input.
        ids = tuple(switches[member.device] for member in members if member.device is not None)
        lines = tuple(f"Lab switch {key}: {item.details(ids)}." for key, item in zip(ids, members, strict=True))
        LOGGER.debug("Translated the reported links for %d switches.", len(lines))
        return (f"Source EVPN topology: {topology}", *lines)

    @staticmethod
    def _topology(source: FabricReport, switches: dict[str, str]) -> tuple[str, tuple[MemberLinks, ...]]:
        """Do not infer the role or target of a missing member."""
        for topology, members in source.dependencies.groups:
            if not members or {member.device for member in members} != switches.keys():
                continue
            if any(member.role == "none" for member in members):
                raise PreviewError("Each source switch needs a reported EVPN role.")
            return topology, members
        raise PreviewError("Map every member of one source topology. Check unmatched members and switch roles.")
