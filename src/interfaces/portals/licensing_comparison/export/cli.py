"""Run the interactive organization selector for the license history export."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from src.foundation.support.utils.input_utils import InputUtils
from src.interfaces.portals.licensing_comparison.api import ApiOutcome, ServiceContext
from src.interfaces.portals.licensing_comparison.export.history.selection import LicenseHistoryError
from src.interfaces.portals.licensing_comparison.export.history.service import LicenseHistoryService

logger = logging.getLogger(__name__)  # Module logger for selector progress.

DATA_DIRECTORY = Path("data")  # Same runtime folder that the shared DataExporter writes to.
_MAX_ANSWER_ATTEMPTS = 3  # Bounded retries for an invalid deselect answer, so the menu never loops forever.


class DeselectionParser:
    """Read the numbers that the operator typed to deselect organizations."""

    @staticmethod
    def parse(answer: str, organization_count: int) -> set[int] | None:
        """Return zero-based indexes to remove, or None when the answer is not valid."""
        text = answer.strip()  # Ignore surrounding spaces.
        if not text:  # An empty answer deselects nothing, so every organization stays selected.
            return set()
        indexes: set[int] = set()  # Zero-based positions that the operator removed.
        for token in text.replace(",", " ").split():  # Accept spaces or commas between numbers.
            if not token.isdigit():  # Only whole numbers are valid.
                return None
            position = int(token)  # The number shown to the operator, starting at one.
            if not 1 <= position <= organization_count or position - 1 in indexes:  # Range and repeat checks.
                return None
            indexes.add(position - 1)  # Store the zero-based index.
        return indexes


class LicenseHistoryConsole:
    """Ask the operator to choose organizations and formats, then run the shared export."""

    @classmethod
    def run(cls, api_session: Any, org_id: str | None, usage_cache: dict[str, Any]) -> None:
        """Run the selector from discovery to the printed file names."""
        logger.info("Opening the organization license history selector.")  # Before discovery.
        service = LicenseHistoryService(ServiceContext(api_session, org_id, None, usage_cache))  # Shared session.
        discovered, errors = service.discover_organizations()  # Discovery is the only source of choices.
        cls._print_discovery(discovered, errors)  # Show what the session can read.
        if not discovered:  # Nothing to choose, so the selector stops.
            logger.info("! No organization is accessible to this session. No export was started.")
            return
        remaining = cls._choose_remaining(discovered)  # Deselect step with a preview.
        if remaining is None or not cls._confirm(len(remaining)):  # Stop on cancel, EOF, or interrupt.
            return
        cls._export(service, remaining)  # Run the shared export for the previewed organizations.

    @staticmethod
    def _print_discovery(choices: list[dict[str, str]], errors: list[ApiOutcome]) -> None:
        """List each accessible organization with a number for deselection."""
        logger.info("Accessible organizations (%d):", len(choices))  # Count first.
        for position, choice in enumerate(choices, start=1):  # Numbers start at one.
            logger.info("  %d. %s (%s, %s)", position, choice["name"], choice["org_id"], choice["source"])
        for error in errors:  # Show discovery failures without response data.
            logger.warning("! Discovery problem for %s: %s", error.operation, error.error)

    @classmethod
    def _choose_remaining(cls, choices: list[dict[str, str]]) -> list[dict[str, str]] | None:
        """Ask for deselections, preview the result, and return the organizations that remain."""
        for _attempt in range(_MAX_ANSWER_ATTEMPTS):  # Give the operator a bounded number of tries.
            answer = InputUtils.safe_input(
                "Enter the numbers to deselect, or press Enter to keep all: ",
                default_value="",
                allow_empty=True,
                context="license_history.deselect",
            )  # Empty, EOF, and Ctrl+C all keep every organization.
            indexes = DeselectionParser.parse(answer, len(choices))  # Validate the typed numbers.
            if indexes is not None:  # A valid answer goes to the preview.
                return cls._preview(choices, indexes)
            logger.warning("! Enter numbers from 1 to %d, each one only once.", len(choices))
        logger.warning("! Too many invalid answers. No export was started.")
        return None

    @staticmethod
    def _preview(choices: list[dict[str, str]], indexes: set[int]) -> list[dict[str, str]] | None:
        """Show the organizations that remain, and refuse an empty result."""
        remaining = [choice for position, choice in enumerate(choices) if position not in indexes]  # Keep the rest.
        if not remaining:  # An empty selection would turn into all organizations, so it is refused.
            logger.warning("! At least one organization must remain selected. No export was started.")
            return None
        logger.info("Selected %d of %d organizations:", len(remaining), len(choices))  # Preview count.
        for choice in remaining:  # Show each remaining name before any read.
            logger.info("  - %s (%s)", choice["name"], choice["org_id"])
        return remaining

    @staticmethod
    def _confirm(selected_count: int) -> bool:
        """Require the typed word YES before any license read starts."""
        answer = InputUtils.safe_input(
            f"Type YES to read license history for {selected_count} organizations, or press Enter to cancel: ",
            default_value="",
            allow_empty=True,
            context="license_history.confirm",
        )  # EOF, Ctrl+C, and an empty answer all cancel.
        if answer.strip().upper() != "YES":  # Any other answer is a cancel.
            logger.info("! Export cancelled. No license data was read.")
            return False
        return True

    @staticmethod
    def _choose_formats() -> list[str] | None:
        """Ask for output formats, where an empty answer selects all three."""
        answer = InputUtils.safe_input(
            "Enter formats (json,yaml,csv), or press Enter for all three: ",
            default_value="",
            allow_empty=True,
            context="license_history.formats",
        )  # Empty means every supported format.
        if not answer.strip():  # Default: all three formats from one snapshot.
            return None
        return [name.strip().lower() for name in answer.split(",") if name.strip()]  # Normalized names.

    @classmethod
    def _export(
        cls,
        service: LicenseHistoryService,
        remaining: list[dict[str, str]],
    ) -> None:
        """Run the export and print one line for each written file."""
        formats = cls._choose_formats()  # Ask after the confirmation so the operator sees the plan first.
        selected_ids = [
            choice["org_id"] for choice in remaining
        ]  # Always the previewed IDs, never a re-discovered set.
        logger.info("Reading license history and writing the export files.")  # Before the reads.
        try:
            result = service.export(selected_ids, formats, DATA_DIRECTORY)  # Shared export, one snapshot.
        except LicenseHistoryError as error:  # A refusal or a write failure becomes one clear message.
            logger.error("License history export stopped with HTTP %d: %s", error.status, error.message)
            logger.info("! %s", error.message)
            return
        except OSError as error:  # A file write problem keeps the menu alive.
            logger.error("License history file write failed with %s.", type(error).__name__)
            logger.info("! The export files could not be written to the data directory.")
            return
        for entry in result.files:  # One line for each file, with its size.
            logger.info("! Wrote %s (%d bytes) to data/", entry["filename"], entry["bytes"])
        logger.debug("License history export finished for %d organizations.", result.organization_count)
