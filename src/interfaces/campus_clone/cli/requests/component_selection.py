"""Collect requested component categories without claiming clone support."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from src.interfaces.campus_clone.cli.models import SelectionStatus
from src.interfaces.campus_clone.cli.requests.device_selection import DeviceConsole

LOGGER = logging.getLogger(__name__)
MAX_INPUT_LENGTH = 256


@dataclass(frozen=True)
class ComponentSelectionOutcome:
    """Hold requested component categories without authorizing any changes."""

    status: SelectionStatus
    reason: str
    components: tuple[str, ...] = ()


class ComponentSelectionCli:
    """Collect a bounded request for component categories."""

    CATEGORIES: tuple[tuple[str, str], ...] = (
        ("fabric_topology", "Fabric topology"),
        ("device_configuration", "Device configuration"),
        ("switch_templates", "Switch templates"),
        ("gateway_templates", "Gateway templates"),
        ("networks", "Networks"),
        ("routing", "Routing, BGP, and BFD"),
        ("application_policies", "Application policies"),
        ("routing_policies", "Routing policies"),
    )

    def __init__(self, console: DeviceConsole) -> None:
        """Store the console that reads and displays operator choices."""
        self._console = console

    def run(self) -> ComponentSelectionOutcome:
        """Show the available requests and stop safely on an interrupt."""
        try:
            self._console.show("These are requests only. Clone support and dependencies are not verified.")
            for index, (_, label) in enumerate(self.CATEGORIES, start=1):
                self._console.show(f"{index}. {label}")
            for _ in range(5):
                outcome = self._attempt()
                if outcome is not None:
                    return outcome
            self._console.show("Too many invalid component selections. No selection was accepted.")
            return ComponentSelectionOutcome(SelectionStatus.FAILED, "Too many invalid component selections.")
        except (EOFError, KeyboardInterrupt):
            LOGGER.info("Component selection was cancelled")
            return ComponentSelectionOutcome(SelectionStatus.CANCELLED, "Component selection was cancelled.")

    def _attempt(self) -> ComponentSelectionOutcome | None:
        """Read one request without logging the operator input."""
        LOGGER.info("Reading a component selection")
        answer = self._console.ask("Enter component numbers separated by commas, or q to cancel: ")
        LOGGER.debug("Received a component selection")
        if len(answer) <= MAX_INPUT_LENGTH and answer.strip().casefold() in {"q", "quit"}:
            return ComponentSelectionOutcome(SelectionStatus.CANCELLED, "Component selection was cancelled.")
        LOGGER.info("Validating a component selection")
        components = self._parse(answer)
        if components is None:
            LOGGER.error("The component selection was not valid")
            self._console.show("The component selection is not valid.")
            return None
        LOGGER.debug("Validated a selection of %d component categories", len(components))
        labels = dict(self.CATEGORIES)
        for component in components:
            self._console.show(f"Requested component: {labels[component]}")
        return ComponentSelectionOutcome(SelectionStatus.SELECTED, "Component selection recorded.", components)

    @classmethod
    def _parse(cls, answer: str) -> tuple[str, ...] | None:
        """Reject empty, duplicate, nonnumeric, and out-of-range choices."""
        if len(answer) > MAX_INPUT_LENGTH:
            return None
        selected: list[str] = []
        for entry in answer.split(","):
            value = entry.strip()
            if not value.isascii() or not value.isdecimal() or len(value) > 2:
                return None
            number = int(value)
            if not 1 <= number <= len(cls.CATEGORIES):
                return None
            component = cls.CATEGORIES[number - 1][0]
            if component in selected:
                return None
            selected.append(component)
        return tuple(selected)
