"""Validate the operator context, read-only provider data, and typed menu numbers.

Every check fails closed. A missing identity, an empty list, a malformed ID, a duplicate ID, or a
site that names another organization raises `SelectionValidationError`. A check never fills a
missing value with a guess.
"""

from __future__ import annotations

import logging  # Record each validation step without logging the values themselves
import re  # Check identifier and menu-number formats before a value is used
from collections.abc import Mapping, Sequence  # Read provider rows without trusting their exact type

from src.interfaces.campus_clone.cli.models import ScopeChoice

LOGGER = logging.getLogger(__name__)  # Module logger for validation steps
UUID_PATTERN = re.compile(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")  # Mist ID format: 8-4-4-4-12 hex
MENU_NUMBER_PATTERN = re.compile(r"[0-9]{1,6}")  # Operator menu numbers are plain digits, at most six
MAX_CHOICES = 200  # Largest list that one menu can show, so the operator list stays bounded


class SelectionValidationError(ValueError):
    """Report the first invalid context, provider row, or operator entry."""


class ChoiceValidator:
    """Check each input that the selection step reads. Each check raises SelectionValidationError."""

    @staticmethod
    def require_identity(identity: object) -> str:
        """Return the operator identity when it is nonblank printable text. This checks the format, not the person."""
        if not isinstance(identity, str) or not identity.strip():  # Reject a missing or blank identity
            raise SelectionValidationError("operator identity is missing")
        if not identity.isprintable():  # Reject control characters in the identity
            raise SelectionValidationError("operator identity holds characters that cannot be shown")
        return identity

    @staticmethod
    def require_session(mist_session: object) -> object:
        """Return the session object when one was supplied. This checks presence only, not authentication."""
        if mist_session is None:  # A missing session means the caller supplied no session object
            raise SelectionValidationError("Mist session is missing")
        return mist_session

    @staticmethod
    def require_uuid(field_name: str, value: object) -> str:
        """Return the value when it is a UUID string. Field names are safe to show to operators."""
        if not isinstance(value, str):  # Reject every value that is not text
            raise SelectionValidationError(f"{field_name} must be a string")
        if UUID_PATTERN.fullmatch(value) is None:  # Reject text that is not a UUID
            raise SelectionValidationError(f"{field_name} must be a UUID")
        return value

    @staticmethod
    def require_name(field_name: str, value: object) -> str:
        """Return the name when it is nonblank printable text. A missing name is never guessed."""
        if not isinstance(value, str) or not value.strip():  # Reject a missing or blank name
            raise SelectionValidationError(f"{field_name} must be a nonblank string")
        if not value.isprintable():  # Reject control characters that would corrupt the display
            raise SelectionValidationError(f"{field_name} holds characters that cannot be shown")
        return value

    def msp_choices(self, entries: object) -> tuple[ScopeChoice, ...]:
        """Return the MSP choices from one bounded list of MSP rows."""
        return self._to_choices(self._rows(entries, "MSP list"), "MSP list")

    def org_choices(self, entries: object) -> tuple[ScopeChoice, ...]:
        """Return the organization choices from one bounded list of organization rows."""
        return self._to_choices(self._rows(entries, "organization list"), "organization list")

    def site_choices(self, entries: object, org_id: str) -> tuple[ScopeChoice, ...]:
        """Return the site choices. Each site row must name the organization that was requested."""
        rows = self._rows(entries, "site list")  # Read the bounded list of site rows
        for position, row in enumerate(rows, start=1):  # Check each site's organization by position
            self._require_parent(row, org_id, position)  # Fail closed on a site from another organization
        return self._to_choices(rows, "site list")

    def menu_index(self, text: str, choice_count: int) -> int:
        """Return the zero-based index for one menu number. Raise when the entry is not a listed number."""
        stripped = text.strip()  # Ignore surrounding spaces that a keyboard can add
        if MENU_NUMBER_PATTERN.fullmatch(stripped) is None:  # Reject blanks, signs, letters, and decimals
            raise SelectionValidationError("enter the number of one item from the list")
        number = int(stripped)  # Safe to convert, because the pattern allows only plain digits
        if number < 1 or number > choice_count:  # Keep the number inside the listed range
            raise SelectionValidationError(f"enter a number from 1 through {choice_count}")
        return number - 1  # Convert the one-based menu number to a list index

    @staticmethod
    def require_distinct(label: str, first: ScopeChoice, second: ScopeChoice) -> None:
        """Raise when two choices of one kind hold the same ID, because source and destination must differ."""
        if first.scope_id.lower() == second.scope_id.lower():  # UUID case is not significant
            raise SelectionValidationError(f"choose a different {label}, because it is already selected")

    def _rows(self, entries: object, label: str) -> list[Mapping[str, object]]:
        """Return the rows when the list is nonempty, bounded, and made of JSON objects."""
        if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes)):  # Require a real list
            raise SelectionValidationError(f"{label} must be a list")
        if not entries:  # An empty list cannot support a selection, so it fails closed
            raise SelectionValidationError(f"{label} is empty, so no item can be selected")
        if len(entries) > MAX_CHOICES:  # Keep the menu inside the fixed bound
            raise SelectionValidationError(f"{label} holds more than {MAX_CHOICES} items")
        return [self._require_mapping(row, label, position) for position, row in enumerate(entries, start=1)]

    @staticmethod
    def _require_mapping(row: object, label: str, position: int) -> Mapping[str, object]:
        """Return the row when it is one JSON object."""
        if not isinstance(row, Mapping):  # Each row must be one object with named fields
            raise SelectionValidationError(f"{label} entry {position} must be an object")
        return row

    @staticmethod
    def _require_parent(row: Mapping[str, object], org_id: str, position: int) -> None:
        """Raise when a site row does not name the requested organization."""
        parent = row.get("org_id")  # Read the organization that the site row reports
        if not isinstance(parent, str) or parent.lower() != org_id.lower():  # Missing or other org fails closed
            raise SelectionValidationError(f"site entry {position} does not belong to the selected organization")

    def _to_choices(self, rows: list[Mapping[str, object]], label: str) -> tuple[ScopeChoice, ...]:
        """Convert the rows into choices and reject a repeated ID."""
        choices: list[ScopeChoice] = []  # Collect the valid choices in list order
        seen: set[str] = set()  # Track normalized IDs to detect duplicates
        for position, row in enumerate(rows, start=1):  # Check each row by its position
            choice = self._to_choice(row, label, position)  # Validate one row
            key = choice.scope_id.lower()  # Normalize the ID before comparing
            if key in seen:  # A repeated ID makes the list ambiguous
                raise SelectionValidationError(f"{label} entry {position} repeats an earlier ID")
            seen.add(key)  # Remember the normalized ID
            choices.append(choice)  # Keep the valid choice
        LOGGER.debug("Validated %d entries in the %s", len(choices), label)  # Log the accepted count
        return tuple(choices)

    def _to_choice(self, row: Mapping[str, object], label: str, position: int) -> ScopeChoice:
        """Convert one row into a choice after its ID and name pass validation."""
        scope_id = self.require_uuid(f"{label} entry {position} id", row.get("id"))  # Identify the scope
        name = self.require_name(f"{label} entry {position} name", row.get("name"))  # Show a real name
        return ScopeChoice(scope_id=scope_id, name=name)  # Build the immutable choice
