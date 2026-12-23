"""Verify read-only CLI device choices and cancellation."""

import pytest

from src.interfaces.campus_clone.cli.models import SelectionStatus
from src.interfaces.campus_clone.cli.requests.device_selection import DeviceSelectionCli
from src.interfaces.campus_clone.domain.device_selection import Device, DeviceSelector

DEVICES = (
    Device("switch-1", "switch", "site-1"),
    Device("switch-2", "switch", "site-1"),
    Device("gateway-1", "gateway", "site-1"),
)


class Console:
    """Provide scripted input and capture the operator output."""

    def __init__(self, answers: list[str]) -> None:
        """Store the input sequence and an empty output record."""
        self.answers = iter(answers)
        self.lines: list[str] = []

    def ask(self, prompt: str) -> str:
        """Return one scripted answer or end the input."""
        return next(self.answers, None) or self._end_input()

    def show(self, text: str) -> None:
        """Record one operator message."""
        self.lines.append(text)

    @staticmethod
    def _end_input() -> str:
        """Model a disconnected terminal."""
        raise EOFError


def test_device_and_type_selection_resolves_union() -> None:
    """A type and an individual device select their union in inventory order."""
    console = Console(["3,type:switch"])
    result = DeviceSelectionCli(console, DeviceSelector().resolve).run("site-1", DEVICES)
    assert result.status is SelectionStatus.SELECTED
    assert result.device_ids == ("switch-1", "switch-2", "gateway-1")
    assert sum(line.startswith("Selected: ") for line in console.lines) == 3
    assert any("not a proven consistent snapshot" in line for line in console.lines)


@pytest.mark.parametrize("answers", [["q"], []])
def test_cancel_and_end_of_input_stop_selection(answers: list[str]) -> None:
    """A cancellation or disconnected terminal never selects a device."""
    result = DeviceSelectionCli(Console(answers), DeviceSelector().resolve).run("site-1", DEVICES)
    assert result.status is SelectionStatus.CANCELLED
    assert result.device_ids == ()


def test_invalid_choices_stop_after_five_attempts() -> None:
    """Invalid or excessive numeric choices cannot produce a selection."""
    console = Console(["0", "999999999", "type:missing", "1,1", "x"])
    result = DeviceSelectionCli(console, DeviceSelector().resolve).run("site-1", DEVICES)
    assert result.status is SelectionStatus.FAILED
    assert result.device_ids == ()
    assert sum("not valid" in line for line in console.lines) == 5
    assert console.lines[-1] == "Too many invalid device selections. No selection was accepted."


@pytest.mark.parametrize("interrupt_on", [1, 5])
def test_interrupt_during_output_cancels_selection(interrupt_on: int) -> None:
    """An interruption during candidate or selected-device output cancels the selection."""

    class InterruptedConsole(Console):
        """Interrupt one output operation without storing the interrupted text."""

        def show(self, text: str) -> None:
            """Raise an interrupt at the requested output operation."""
            if len(self.lines) + 1 == interrupt_on:
                raise KeyboardInterrupt
            super().show(text)

    console = InterruptedConsole(["1"])
    result = DeviceSelectionCli(console, DeviceSelector().resolve).run("site-1", DEVICES)
    assert result.status is SelectionStatus.CANCELLED
    assert result.device_ids == ()


def test_empty_inventory_cannot_be_selected() -> None:
    """An empty source inventory cannot produce a successful selection."""
    result = DeviceSelectionCli(Console([]), DeviceSelector().resolve).run("site-1", ())
    assert result.status is SelectionStatus.FAILED
    assert result.device_ids == ()
