"""Verify component requests do not authorize a clone."""

import logging

import pytest

from src.interfaces.campus_clone.cli.models import SelectionStatus
from src.interfaces.campus_clone.cli.requests.component_selection import ComponentSelectionCli


class Console:
    """Provide scripted input and record operator messages."""

    def __init__(self, answers: list[str]) -> None:
        """Store the input sequence and an empty output record."""
        self.answers = iter(answers)
        self.lines: list[str] = []

    def ask(self, prompt: str) -> str:
        """Return one scripted answer or end the input."""
        try:
            return next(self.answers)
        except StopIteration:
            raise EOFError from None

    def show(self, text: str) -> None:
        """Record one operator message."""
        self.lines.append(text)


def test_selects_requested_components_without_claiming_support() -> None:
    """Retain the selected categories and disclose the preview limit."""
    console = Console(["1,5,6"])
    result = ComponentSelectionCli(console).run()
    assert result.status is SelectionStatus.SELECTED
    assert result.components == ("fabric_topology", "networks", "routing")
    assert any("Clone support and dependencies are not verified" in line for line in console.lines)
    assert [line for line in console.lines if line.startswith("Requested component: ")] == [
        "Requested component: Fabric topology",
        "Requested component: Networks",
        "Requested component: Routing, BGP, and BFD",
    ]


@pytest.mark.parametrize("answers", [["q"], []])
def test_cancel_and_end_of_input_discard_components(answers: list[str]) -> None:
    """A cancellation or disconnected terminal cannot select components."""
    result = ComponentSelectionCli(Console(answers)).run()
    assert result.status is SelectionStatus.CANCELLED
    assert result.components == ()


def test_invalid_choices_stop_after_five_attempts() -> None:
    """Invalid or repeated choices cannot produce a selection."""
    console = Console(["", "0", "999", "1,1", "x"])
    result = ComponentSelectionCli(console).run()
    assert result.status is SelectionStatus.FAILED
    assert result.components == ()
    assert sum("not valid" in line for line in console.lines) == 5


def test_valid_choice_after_invalid_choice_is_accepted() -> None:
    """An invalid choice does not prevent a later valid request."""
    console = Console(["9", "2,8"])
    result = ComponentSelectionCli(console).run()
    assert result.components == ("device_configuration", "routing_policies")
    assert result.status is SelectionStatus.SELECTED


@pytest.mark.parametrize("answer", ["1" * 257, "\u0661"])
def test_oversized_and_non_ascii_input_is_rejected(answer: str) -> None:
    """Reject input that cannot be a bounded ASCII component choice."""
    result = ComponentSelectionCli(Console([answer, "q"])).run()
    assert result.status is SelectionStatus.CANCELLED
    assert result.components == ()


def test_invalid_input_is_not_logged(caplog: pytest.LogCaptureFixture) -> None:
    """Keep a rejected input value out of operator logs."""
    caplog.set_level(logging.DEBUG)
    result = ComponentSelectionCli(Console(["SECRET-MARKER", "q"])).run()
    assert result.status is SelectionStatus.CANCELLED
    assert "SECRET-MARKER" not in caplog.text
    assert "The component selection was not valid" in caplog.text


def test_interrupt_during_output_cancels_selection() -> None:
    """An interruption during output discards the selection."""

    class InterruptedConsole(Console):
        """Interrupt output before the operator can finish."""

        def show(self, text: str) -> None:
            """Raise an interrupt instead of completing the output."""
            raise KeyboardInterrupt

    result = ComponentSelectionCli(InterruptedConsole(["1"])).run()
    assert result.status is SelectionStatus.CANCELLED
    assert result.components == ()
