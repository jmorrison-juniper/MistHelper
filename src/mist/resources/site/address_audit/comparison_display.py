"""Comparison-table rendering for the address-audit feature (1003-site-address-audit).

Renders the audited rows as a 7-column terminal table (current Mist address on
the left, the suggested correction on the right) and, afterwards, prompts the
operator to either save the full results to CSV or quit. The terminal view
truncates the two widest columns for readability. The saved CSV keeps full
values (handled by ``AddressAuditReporter``).
"""

from __future__ import annotations  # PEP 604 union syntax on Python 3.13.

import logging  # Action logging before/after every operation (project NON-NEGOTIABLE).

from prettytable import PrettyTable  # Terminal table formatting (project dependency).

from src.foundation.support.utils.input_utils import InputUtils  # EOF-safe operator prompts.
from src.mist.resources.site.address_audit.models import (
    AuditCounters,
    AuditResult,
)  # Separate totals from private rows.

logger = logging.getLogger(__name__)  # Name the logger for this module so a reader can filter by source.

_COLUMN_NAMES = [  # The seven table columns, in display order.
    "Site Name",  # Mist site name (or - when unmatched).
    "Current Mist Address",  # Address currently on the Mist site record.
    "CSV Address",  # Address supplied by the customer CSV.
    "SNMP Location",  # SNMP-derived location reference (truncated in terminal).
    "Suggested Address",  # Resolver's best correction (truncated in terminal).
    "Source",  # Which tier produced the suggestion.
    "Issue Type",  # One of the eleven classification states.
]
_TRUNCATE_WIDTH = 40  # Max terminal width for the two widest columns.


class ComparisonTableRenderer:
    """Build the comparison table and run the post-table save/quit prompt."""

    def render(self, results: list[AuditResult]) -> str:
        """Build, print, and return the comparison table for ``results``."""
        logger.info("Rendering comparison table for %d row(s)", len(results))  # Action-log start.
        table = PrettyTable()  # Fresh table instance.
        table.field_names = _COLUMN_NAMES  # Apply the seven column headers.
        table.align = "l"  # Left-align all cells for readability.
        for result in results:  # Add one terminal row per audited CSV row.
            table.add_row(self._build_row(result))  # Append the (truncated) row cells.
        rendered = table.get_string()  # Materialize the table as a string.
        InputUtils.show_operator(rendered, private=True)  # Addresses belong only on the operator terminal.
        logger.debug("Comparison table rendered (%d rows)", len(results))  # Action-log completion.
        return rendered  # Return for tests/callers.

    def _build_row(self, result: AuditResult) -> list[str]:
        """Assemble one terminal row, truncating the two widest columns."""
        site = result.matched_site  # Match outcome for this row.
        labels = self._row_labels(result)  # Site/Mist/CSV columns with '-' placeholders.
        snmp_text = self._truncate(site.snmp_location or "(none)")  # SNMP location (truncated).
        suggested = self._truncate(result.suggested_address or "-")  # Suggestion (truncated).
        return [  # Seven cells matching _COLUMN_NAMES order.
            labels[0],  # Site name column.
            labels[1],  # Current Mist address column.
            labels[2],  # CSV address column.
            snmp_text,  # Truncated SNMP location.
            suggested,  # Truncated suggestion.
            result.source,  # Source label.
            result.issue_type,  # Classification state.
        ]

    def _row_labels(self, result: AuditResult) -> tuple[str, str, str]:
        """Return (site, mist, csv) label strings with '-' fallback for blanks."""
        # WHY: extracting the three placeholder short-circuits keeps _build_row's CC at 3.
        site = result.matched_site  # Match outcome for this row.
        mist_text = self._format_address(site.mist_address)  # Current Mist address as text.
        csv_text = self._format_csv_address(result.address_row)  # CSV address as text.
        return (  # Keep the column positions stable when a value is absent.
            site.site_name or "-",  # Site name or placeholder.
            mist_text or "-",  # Mist address or placeholder.
            csv_text or "-",  # CSV address or placeholder.
        )

    def prompt_post_table(self, counters: AuditCounters) -> str:
        """Print a one-line summary, then loop until the operator picks save/quit."""
        logger.info("Prompting operator for post-table action")  # Action-log start.
        InputUtils.show_operator(self._summary_line(counters))  # The portal can display these totals.
        InputUtils.show_operator("\n[1] Save comparison as CSV to data/ for review")  # Keep the save option visible.
        InputUtils.show_operator("[q] Quit without saving")  # Allow a read-only exit.
        while True:  # Re-prompt until a valid choice is entered.
            choice = InputUtils.safe_input("Choice: ", context="address_audit_post_table").strip().lower()  # Accept Q.
            if not choice:  # EOF, interruption, and an empty portal queue must stop safely.
                logger.debug("No post-table choice supplied; defaulting to quit")  # Trace the safe decline.
                return "quit"  # Keep later file and Mist write gates unreachable.
            if choice == "1":  # Operator chose to save.
                logger.debug("Operator selected save")  # Trace the choice.
                return "save"  # Engine will invoke the reporter.
            if choice == "q":  # Operator chose to quit.
                logger.debug("Operator selected quit")  # Trace the choice.
                return "quit"  # Engine exits without saving.
            InputUtils.show_operator("Invalid choice. Enter 1 to save or q to quit.")  # Explain the next prompt.

    @staticmethod
    def _summary_line(counters: AuditCounters) -> str:
        """Show the final row counts and resolver activity without exposing addresses."""
        states = sorted(counters.by_state.items())  # Keep the order stable across input files.
        breakdown = ", ".join(f"{count} {state}" for state, count in states)  # Show only observed states.
        return (  # The portal can display counts but not the comparison.
            f"\nAudit complete. Rows: {counters.total_rows}, skipped: {counters.parse_failures}, "
            f"cache hits: {counters.cache_hits}, external lookups: {counters.external_calls}. {breakdown}"
        )

    @staticmethod
    def _truncate(text: str) -> str:
        """Truncate a cell to the terminal width with an ellipsis when needed."""
        if len(text) <= _TRUNCATE_WIDTH:  # Already short enough.
            return text  # Return unchanged.
        return text[: _TRUNCATE_WIDTH - 3] + "..."  # Trim and mark truncation.

    @staticmethod
    def _format_address(address: dict) -> str:
        """Join a Mist address dict into a single line."""
        parts = [  # Ordered address components.
            address.get("address", ""),  # Street.
            address.get("city", ""),  # City.
            address.get("state", ""),  # State code.
            str(address.get("zip", "")),  # ZIP.
        ]
        return " ".join(part for part in parts if part).strip()  # Skip blanks. Trim.

    @staticmethod
    def _format_csv_address(row) -> str:
        """Join a CSV ``AddressRow`` into a single line."""
        parts = [row.address, row.city, row.state, row.zip_code]  # CSV address components.
        return " ".join(part for part in parts if part).strip()  # Skip blanks. Trim.
