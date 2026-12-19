"""Select candidate devices from a read-only source inventory for a clone request."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from src.interfaces.campus_clone.cli.models import SelectionStatus
from src.interfaces.campus_clone.domain.device_selection import Device, DeviceRequest, DeviceSelectionError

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

    def _select(self, site_id: str, devices: tuple[Device, ...]) -> DeviceSelectionOutcome:
        """Bound the operator attempts before returning a final result."""
        if not devices:
            self._console.show("No source devices were found. No selection was accepted.")
            return DeviceSelectionOutcome(SelectionStatus.FAILED, "No source devices were found.")
        self._console.show("The device list is not a proven consistent snapshot.")
        for index, device in enumerate(devices, start=1):
            self._console.show(f"{index}. {device.identifier} ({device.device_type})")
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
            self._console.show(f"Selected: {device.identifier} ({device.device_type})")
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
