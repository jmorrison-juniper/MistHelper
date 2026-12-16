"""Interactive, read-only selector for the MSP, source, and destination scopes of a campus fabric clone.

The selector reads MSP rows that the caller supplies. It reads organizations and sites only through
the injected read-only providers. It asks the operator to choose an MSP, a source organization and
site, and a destination organization and site. It requires each source and destination choice to
differ. It never calls a write function, and its outcome never authorizes a write.

The operator identity and the Mist session come from the caller. This package does not verify
either one. It checks only that the identity is printable text and that a session object exists.
Every output marks both as unverified.

Cloning, the full plan, device and component selection, confirmation, and writes are not available.
The outcome lists those limits in `unavailable`.
"""

from __future__ import annotations

import logging  # Record each selection step for operators, without secrets or configuration values
from collections.abc import Callable, Sequence  # Describe injected providers and menu rows
from dataclasses import dataclass  # Build the immutable provider bundle
from typing import Protocol, TypeVar  # Describe the console contract and the validated result type

from src.interfaces.campus_clone.cli.models import (
    NOT_PROVEN_LIMITS,
    UNAVAILABLE_NOTICE,
    UNVERIFIED_NOTICE,
    CloneSelection,
    OperatorContext,
    ScopeChoice,
    SelectionOutcome,
    SelectionStatus,
)  # Records and status values that the selector returns
from src.interfaces.campus_clone.cli.validation import ChoiceValidator, SelectionValidationError  # Input checks

LOGGER = logging.getLogger(__name__)  # Module logger for selection progress
MAX_INPUT_ATTEMPTS = 5  # Invalid entries that one menu accepts before the selection fails closed
CANCEL_WORDS = frozenset({"q", "quit"})  # Entries that stop the selection without a choice
READ_FAILURES = (OSError, ValueError, RuntimeError)  # Provider errors that become a safe FAILED outcome
T = TypeVar("T")  # Result type of one validated action


class SelectionConsole(Protocol):
    """Text input and output for the operator. Tests inject a scripted console."""

    def ask(self, prompt: str) -> str:
        """Return one line that the operator typed after the prompt."""

    def show(self, text: str) -> None:
        """Print one line of text to the operator."""


class StandardConsole:
    """Console that uses the standard input and output of the terminal."""

    def ask(self, prompt: str) -> str:
        """Read one line from the terminal. End of file raises EOFError to the caller."""
        return input(prompt)  # Read one operator line

    def show(self, text: str) -> None:
        """Print one line to the terminal."""
        print(text)  # Write one operator line


@dataclass(frozen=True)
class DiscoveryProviders:
    """Read-only functions that the composition boundary injects. Each call makes one list request.

    The functions must return row mappings with `id` and `name` (and `org_id` for sites). Discovery
    result objects are not rows, so the composition boundary must convert them first.
    """

    list_msp_orgs: Callable[[object, str], object]  # Called as (mist_session, msp_id) and returns organization rows
    list_org_sites: Callable[[object, str], object]  # Called as (mist_session, org_id) and returns site rows


class _StopSelection(Exception):
    """Internal signal that ends the selection with one status and one operator-safe reason."""

    def __init__(self, status: SelectionStatus, reason: str) -> None:
        """Store the final status and the reason that the operator sees."""
        super().__init__(reason)  # Keep the reason as the exception message
        self.status = status  # Final status for the outcome
        self.reason = reason  # Operator-safe sentence for the outcome


class CloneSelectionCli:
    """Run the read-only selection of four distinct scopes and return one outcome."""

    def __init__(
        self,
        context: OperatorContext,
        msp_rows: object,
        providers: DiscoveryProviders,
        console: SelectionConsole | None = None,
    ) -> None:
        """Store the inputs. Tests inject a scripted console, and the terminal console is the default."""
        self._context = context  # Authenticated operator context that holds the session
        self._msp_rows = msp_rows  # Bounded MSP rows that the caller supplied
        self._providers = providers  # Read-only providers for organizations and sites
        self._console: SelectionConsole = console if console is not None else StandardConsole()  # Operator I/O
        self._validator = ChoiceValidator()  # Checker for every input and provider row

    def run(self) -> SelectionOutcome:
        """Return the outcome of one selection. Never raise for operator or provider problems."""
        LOGGER.info("Starting the read-only campus clone selection")  # Log before the selection starts
        try:
            selection = self._select()  # Run the interactive steps
            self._show_summary(selection)  # Show the chosen names and IDs before the result
        except _StopSelection as stop:  # Any stop path becomes an outcome, never an exception
            LOGGER.info("Selection ended with status %s", stop.status.value)  # Log the final status
            return SelectionOutcome(status=stop.status, reason=stop.reason)
        except KeyboardInterrupt:  # Ctrl+C while the output is shown must also end safely
            LOGGER.info("Selection ended with status %s", SelectionStatus.CANCELLED.value)  # Log the final status
            return SelectionOutcome(status=SelectionStatus.CANCELLED, reason="The selection was interrupted.")
        LOGGER.debug("Selection recorded four distinct scopes with no write performed")  # Log the result
        reason = "Selection recorded. No write was performed."  # Operator-safe result sentence
        return SelectionOutcome(status=SelectionStatus.SELECTED, reason=reason, selection=selection)

    def _select(self) -> CloneSelection:
        """Run the menus in order and return the four distinct choices."""
        self._check_context()  # Fail closed before any read when the identity or session is missing
        msp_choices = self._validate(lambda: self._validator.msp_choices(self._msp_rows))  # Check the MSP rows
        self._show_notice()  # Tell the operator what this increment does not provide
        msp = self._pick("Choose the MSP.", msp_choices, "MSP")  # Operator picks one MSP
        org_rows = self._read(
            "organizations",
            lambda: self._providers.list_msp_orgs(self._context.mist_session, msp.scope_id),
        )  # One read-only request for the organizations of the chosen MSP
        org_choices = self._validate(lambda: self._validator.org_choices(org_rows))  # Check the organization rows
        source_org = self._pick("Choose the SOURCE organization. It is read only.", org_choices, "organization")
        source_site = self._pick_site("SOURCE", source_org, None)  # Source site inside the source organization
        destination_org = self._pick(
            "Choose the DESTINATION organization. It is never overwritten.",
            org_choices,
            "organization",
            excluded=source_org,
        )  # Destination organization must differ from the source organization
        destination_site = self._pick_site("DESTINATION", destination_org, source_site)  # Must differ from source site
        return CloneSelection(
            msp=msp,
            source_org=source_org,
            source_site=source_site,
            destination_org=destination_org,
            destination_site=destination_site,
        )  # Four distinct scopes, ready for the operator summary

    def _check_context(self) -> None:
        """Raise FAILED when the identity or the session object is missing or invalid. Neither is verified."""
        self._validate(lambda: self._validator.require_identity(self._context.operator_identity))  # Identity first
        self._validate(lambda: self._validator.require_session(self._context.mist_session))  # Session second

    def _pick_site(self, side: str, org: ScopeChoice, excluded: ScopeChoice | None) -> ScopeChoice:
        """Read the sites of one organization with one request, then let the operator pick one."""
        site_rows = self._read(
            f"{side.lower()} sites",
            lambda: self._providers.list_org_sites(self._context.mist_session, org.scope_id),
        )  # One read-only request for the sites of the chosen organization
        site_choices = self._validate(lambda: self._validator.site_choices(site_rows, org.scope_id))  # Check rows
        return self._pick(f"Choose the {side} site.", site_choices, "site", excluded=excluded)

    def _pick(
        self,
        title: str,
        choices: Sequence[ScopeChoice],
        kind: str,
        excluded: ScopeChoice | None = None,
    ) -> ScopeChoice:
        """Show the list and accept one valid, non-excluded entry. Fail after too many invalid entries."""
        self._show_menu(title, choices)  # Show each name with its ID
        for _ in range(MAX_INPUT_ATTEMPTS):  # Allow a bounded number of corrections
            answer = self._ask(f"Enter a number from 1 through {len(choices)}, or q to cancel: ")  # Read one line
            choice = self._accept(answer, choices, kind, excluded)  # Check the entry
            if choice is not None:  # The entry passed every check
                return choice
        raise _StopSelection(SelectionStatus.FAILED, "Too many invalid entries. No selection was made.")

    def _accept(
        self,
        answer: str,
        choices: Sequence[ScopeChoice],
        kind: str,
        excluded: ScopeChoice | None,
    ) -> ScopeChoice | None:
        """Return the chosen entry, or None after the operator sees why the entry was not accepted."""
        try:
            choice = choices[self._validator.menu_index(answer, len(choices))]  # Convert the number to a choice
            if excluded is not None:  # Source and destination must not repeat
                self._validator.require_distinct(kind, excluded, choice)  # Reject the same ID
        except SelectionValidationError as error:  # Show the reason and let the operator try again
            self._console.show(f"Not accepted: {error}")  # Operator-safe message without values
            return None  # Signal the caller to ask again
        return choice  # The entry passed every check

    def _ask(self, prompt: str) -> str:
        """Read one line. End of input or an interrupt stops the selection as CANCELLED."""
        try:
            answer = self._console.ask(prompt)  # Read one operator line
        except EOFError as error:  # Input ended, so no selection can be completed
            raise _StopSelection(SelectionStatus.CANCELLED, "Input ended. No selection was made.") from error
        except KeyboardInterrupt as error:  # Operator pressed Ctrl+C, so stop safely
            interrupted = "The selection was interrupted. Nothing was selected."  # Operator-safe stop reason
            raise _StopSelection(SelectionStatus.CANCELLED, interrupted) from error
        if answer.strip().lower() in CANCEL_WORDS:  # Operator asked to stop
            raise _StopSelection(SelectionStatus.CANCELLED, "The operator cancelled the selection.")
        return answer  # Pass the raw line to the menu check

    def _read(self, label: str, action: Callable[[], object]) -> object:
        """Run one read-only provider call. A provider error becomes a FAILED stop without its message."""
        LOGGER.info("Reading %s with one read-only request", label)  # Log before the provider call
        try:
            rows = action()  # Call the injected read function once
        except READ_FAILURES as error:  # Convert the failure without copying its message
            LOGGER.error("Reading %s failed with %s", label, type(error).__name__)  # Log the error type only
            reason = f"The {label} could not be read. No selection was made."  # Operator-safe stop reason
            raise _StopSelection(SelectionStatus.FAILED, reason) from None  # Drop the provider error from the chain
        LOGGER.debug("Read returned a response for %s", label)  # Log after the provider call
        return rows  # Hand the raw rows to the validator

    def _validate(self, action: Callable[[], T]) -> T:
        """Run one validator call. A validation error becomes a FAILED stop with the validator's safe message."""
        try:
            return action()  # Return the validated value
        except SelectionValidationError as error:  # Fail closed on any invalid input
            LOGGER.error("Validation failed: %s", error)  # Log the operator-safe message
            raise _StopSelection(SelectionStatus.FAILED, str(error)) from error

    def _show_menu(self, title: str, choices: Sequence[ScopeChoice]) -> None:
        """Print the title and one line for each choice with its name and ID."""
        self._console.show(title)  # Title says what the operator chooses
        for number, choice in enumerate(choices, start=1):  # Number each entry from one
            self._console.show(f"  {number}. {choice.name}  [{choice.scope_id}]")  # Name first, then ID

    def _show_notice(self) -> None:
        """Print what this increment does not provide, what it does not verify, and what it does not prove."""
        self._console.show("Read-only selection. No source or destination data changes.")  # State the safety fact first
        for line in UNAVAILABLE_NOTICE:  # Print each unavailable feature
            self._console.show(line)  # One line per limit
        for line in UNVERIFIED_NOTICE:  # Print each caller-supplied input that nothing verifies
            self._console.show(line)  # One line per unverified input
        self._console.show(f"Not proven: {', '.join(NOT_PROVEN_LIMITS)}.")  # Name the claims that are not proven

    def _show_summary(self, selection: CloneSelection) -> None:
        """Print the four chosen scopes with names and IDs."""
        label = "Operator identity (unverified, supplied by the caller)"  # Label that marks the identity as unverified
        self._console.show(f"{label}: {self._context.operator_identity}")  # Show the caller-supplied name
        rows = (
            ("MSP", selection.msp),
            ("SOURCE organization", selection.source_org),
            ("SOURCE site", selection.source_site),
            ("DESTINATION organization", selection.destination_org),
            ("DESTINATION site", selection.destination_site),
        )  # Ordered labels for the four chosen scopes plus the MSP
        for label, choice in rows:  # Print each chosen scope
            self._console.show(f"{label}: {choice.name}  [{choice.scope_id}]")  # Name and ID for the operator
        self._console.show("No write was performed. Cloning is not available in this increment.")  # Final limit
