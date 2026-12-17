"""MSPLicenseExporter -- MSP license export for the ``listMspLicenses`` endpoint.

Added for spec 752 / issue #1260. The class wraps the Mist API
``listMspLicenses`` (``GET /api/v1/msps/{msp_id}/licenses``) so an operator can
read the licenses an MSP holds through the standard MistHelper menu and the
DataExporter pipeline (CSV, SQLite, or ArangoDB).

Why:
    The endpoint was absent from the menu. An operator who manages an MSP had to
    write custom code to read the MSP license entitlement and the usage counters.

Shape of the response:
    The endpoint returns one aggregate object, not a list of records. The object
    holds four counter maps (``entitled``, ``fully_loaded``, ``summary``, and
    ``usages``), one ``licenses`` array of subscription records, and one
    ``amendments`` array of subscription changes.

Why two files:
    The exporter writes a summary file and a detail file. This follows the
    pattern that ``LicenseExportUtils`` established for the org async-claim
    export. One wide row would hold one column for each subscription field, so
    the column count would change every time the MSP buys or retires a
    subscription. Two files keep both schemas stable, and both files upsert
    cleanly on a repeat run.

    - The summary file holds one row for each MSP, keyed by ``msp_id``.
    - The detail file holds one row for each subscription and for each
      amendment, keyed by the record ``id``. A ``record_type`` column separates
      the two kinds, because both kinds carry the same field names.
"""

from __future__ import annotations  # WHY: enable PEP 604 unions on the project toolchain.

import logging  # WHY: structured trace for export lifecycle events.
from typing import Any  # WHY: raw license rows are duck-typed dicts from mistapi.

import mistapi  # WHY: direct SDK access for listMspLicenses.

from src.foundation.models.data.data_processing_utils import (
    DataProcessingUtils,
)  # WHY: canonical flatten and escape helpers keep CSV output consistent with peers.
from src.foundation.runtime.config.source_dependency_resolver import (
    SourceDependencyResolver,  # WHY: resolve source dependencies without importing the root module.
)
from src.foundation.support.utils.input_utils import InputUtils  # WHY: the shared, EOF-safe MSP identifier prompt.

logger = logging.getLogger(__name__)  # Name the logger for this module so a reader can filter by source.

# The two response keys that hold record arrays rather than counters. The
# summary row drops them, and the detail rows read them.
_RECORD_KEYS: tuple[tuple[str, str], ...] = (
    ("licenses", "license"),  # Subscription records the MSP owns.
    ("amendments", "amendment"),  # Recorded changes to those subscriptions.
)


class MSPLicenseExporter:
    """MSP license exporter for the ``listMspLicenses`` operationId.

    Why:
        Provides the only MistHelper entry point for the MSP license endpoint.
        Static exporters have no per-instance state. The nested source class
        owns cached MSP selection and the SDK call.
    """

    class _MSPLicenseSource:
        """Select an MSP and fetch its license data without adding module symbols."""

        @staticmethod
        def _fetch(msp_id: str) -> dict[str, Any]:
            """Call ``listMspLicenses`` for one MSP and return its aggregate payload."""
            mh = SourceDependencyResolver  # WHY: resolve source dependencies without importing the root module.
            logger.info("Calling listMspLicenses for msp_id=%s", msp_id)  # Log before the SDK request.
            response = mistapi.api.v1.msps.licenses.listMspLicenses(mh.apisession, msp_id)  # Use the SDK method.
            payload = getattr(response, "data", None)  # Read the body from the SDK response.
            logger.debug("listMspLicenses returned payload_type=%s", type(payload).__name__)  # Log the result type.
            if not isinstance(payload, dict):  # Reject a body that cannot hold license fields.
                logger.debug("listMspLicenses returned no dict body")  # Explain the empty result.
                return {}  # Let the caller report that the MSP has no license data.
            return payload  # Give the validated body to the row builders.

        @staticmethod
        def select_msp_id() -> str | None:
            """Select a cached MSP or ask for an ID when no grant is available."""
            logger.info("Reading the MSP grants cached for license export")  # Log before reading session state.
            grants = MSPLicenseExporter._MSPLicenseSource._unique_msp_grants(  # Normalize cached grant data.
                SourceDependencyResolver.msp_privileges  # Use only grants from the active session.
            )
            logger.debug("Found %d unique MSP grants", len(grants))  # Log the grant count.
            if not grants:  # Sessions without grants keep the existing manual prompt.
                logger.info("No cached MSP grants are available; prompting for an MSP ID")  # Explain the fallback.
                manual_msp_id = InputUtils.prompt_msp_id()  # Preserve token and portal input paths.
                logger.debug("Manual MSP ID prompt completed; value_present=%s", bool(manual_msp_id))  # Log status.
                return manual_msp_id  # Pass the validated prompt result to the exporter.
            if len(grants) == 1:  # A single accessible MSP needs no numbered prompt.
                selected = grants[0]  # Read the only grant once.
                msp_id = selected["msp_id"]  # Keep the validated ID for the API call.
                msp_name = MSPLicenseExporter._MSPLicenseSource._display_value(  # Prepare a safe display label.
                    selected.get("msp_name") or selected.get("name"), f"MSP-{msp_id[:8]}"  # Use the grant name.
                )
                logger.info("Using MSP %s because it is the only available MSP", msp_name)  # Tell the operator.
                logger.debug("Selected the only cached MSP grant")  # Log the selection result.
                return msp_id  # Send the only grant to the export flow.
            return MSPLicenseExporter._MSPLicenseSource._prompt_for_msp(grants)  # Show several MSP choices.

        @staticmethod
        def _unique_msp_grants(msp_privileges: Any) -> list[dict[str, Any]]:
            """Return valid MSP grants once each, in their original order."""
            logger.info("Validating cached MSP grants")  # Log before transforming the external grant data.
            if not isinstance(msp_privileges, list):  # Reject a malformed cache before iteration.
                logger.warning("Cached MSP grants are not a list")  # Explain why the manual path will run.
                return []  # Use the manual ID prompt when the cache is invalid.
            unique_grants: dict[str, dict[str, Any]] = {}  # Preserve first occurrence and source order.
            for privilege in msp_privileges:  # Inspect each grant from the active session.
                msp_id = privilege.get("msp_id") if isinstance(privilege, dict) else None  # Read a possible key.
                if not isinstance(msp_id, str) or not msp_id.strip():  # Reject a missing or blank identifier.
                    logger.warning("Skipping an MSP grant without a valid ID")  # Do not show an invalid choice.
                    continue  # Keep other grants available.
                normalized_id = msp_id.strip()  # Remove input whitespace before deduplication.
                normalized_grant = dict(privilege)  # Copy the grant before normalizing its key.
                normalized_grant["msp_id"] = normalized_id  # Store the validated key used by the SDK.
                unique_grants.setdefault(normalized_id, normalized_grant)  # Keep only the first grant for each MSP.
            logger.debug("Prepared %d unique MSP grants", len(unique_grants))  # Log the transformation result.
            return list(unique_grants.values())  # Return stable choices for the selector.

        @staticmethod
        def _display_value(value: Any, fallback: str) -> str:
            """Return a single-line ASCII value for an MSP menu row."""
            logger.info("Preparing an MSP value for display")  # Log before transforming API text.
            raw_value = value.strip() if isinstance(value, str) else ""  # Accept only string labels.
            display_source = raw_value or fallback  # Use a safe fallback when the field is absent.
            ascii_value = display_source.encode("ascii", "backslashreplace").decode("ascii")  # Keep output ASCII.
            display_value = " ".join(ascii_value.split())  # Remove line breaks and control whitespace.
            result = display_value or fallback  # Keep the row label non-empty after sanitization.
            logger.debug("Prepared an MSP display value; fallback_used=%s", not bool(raw_value))  # Log safe status.
            return result  # Give the caller a safe label.

        @staticmethod
        def _prompt_for_msp(grants: list[dict[str, Any]]) -> str | None:
            """Display unique MSPs and return one selected ID or None."""
            logger.info("Displaying %d MSP choices", len(grants))  # Log before writing the menu rows.
            choices: dict[str, str] = {}  # Map each number and exact portal ID to one validated grant ID.
            logger.warning("Available MSPs:")  # Show a clear title above the numbered options.
            for index, grant in enumerate(grants, start=1):  # Display each unique grant once.
                msp_id = grant["msp_id"]  # Use the validated ID to build a fallback name.
                choices[str(index)] = msp_id  # Keep the numbered CLI choice.
                choices.setdefault(msp_id, msp_id)  # Keep the exact ID sent by the portal.
                msp_name = MSPLicenseExporter._MSPLicenseSource._display_value(  # Sanitize the name for output.
                    grant.get("msp_name") or grant.get("name"), f"MSP-{msp_id[:8]}"
                )
                role = MSPLicenseExporter._MSPLicenseSource._display_value(grant.get("role"), "unknown")  # Safe.
                logger.warning("  %d. %s (role: %s)", index, msp_name, role)  # Show one operator choice.
            logger.debug("Displayed %d MSP choices", len(grants))  # Log the completed menu output.
            try:
                selection = InputUtils.safe_input(  # Keep CLI and portal answers on the shared input path.
                    "Select MSP by number, or q to cancel: ",  # Let the operator choose or cancel.
                    allow_empty=True,  # Blank input returns to the menu.
                    context="input_utils.msp_id",  # Match the existing web portal input context.
                ).strip()
            except (EOFError, SystemExit):  # Treat a disconnected prompt as cancellation.
                logger.info("! MSP selection cancelled.")  # Tell the operator why the export stopped.
                return None  # Do not call Mist without a choice.
            if not selection or selection.lower() in {"q", "quit"}:  # Blank input and q both cancel.
                logger.info("! MSP selection cancelled.")  # Return to the menu without an export request.
                return None  # Stop before the API call.
            selected_msp_id = choices.get(selection)  # Resolve a number or exact portal ID.
            if selected_msp_id is None:  # Reject every value outside the displayed choices.
                logger.warning("! Invalid MSP selection. Returning to the menu.")  # Explain the safe abort.
                return None  # Do not send an unvalidated value to Mist.
            logger.debug("Resolved a displayed MSP choice")  # Log the successful selection without the ID.
            return selected_msp_id  # Give the validated grant ID to the exporter.

    @staticmethod
    def _build_summary_row(msp_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Build the one counter row for an MSP, dropping the record arrays.

        Why:
            The counter maps answer the question an operator asks first: how many
            licenses of each type does this MSP hold, and how many are in use.

        Args:
            msp_id: The MSP identifier, which becomes the primary key.
            payload: The aggregate body ``listMspLicenses`` returned.

        Returns:
            One flattened row that always carries ``msp_id``.
        """
        record_keys = {key for key, _ in _RECORD_KEYS}  # The array keys the detail file owns.
        counters = {key: value for key, value in payload.items() if key not in record_keys}  # Keep the maps only.
        logger.debug("Built the MSP summary from %d counter keys", len(counters))  # Post-build trace.
        flattened = DataProcessingUtils.flatten_nested_fields([counters])  # Expand each counter map into columns.
        row: dict[str, Any] = {"msp_id": msp_id}  # Lead with the primary key so the CSV reads left to right.
        row.update(flattened[0] if flattened else {})  # Merge the counters behind the identifier.
        return row

    @staticmethod
    def _build_detail_rows(msp_id: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
        """Build one row for each subscription and for each amendment.

        Why:
            Both arrays carry the same field names and a stable ``id``, so one
            file with a ``record_type`` column holds both without a name clash.

        Args:
            msp_id: The MSP identifier, added to every row for attribution.
            payload: The aggregate body ``listMspLicenses`` returned.

        Returns:
            The detail rows, in subscription order and then amendment order.
        """
        rows: list[dict[str, Any]] = []  # Accumulate the rows of both arrays.
        for key, record_type in _RECORD_KEYS:  # Walk the subscription array, then the amendment array.
            records = payload.get(key) or []  # A missing key and a null value both mean no record.
            if not isinstance(records, list):  # A malformed body must not stop the export.
                logger.warning("listMspLicenses returned a non-list %s field; skipping it", key)  # Name the gap.
                continue
            for record in records:  # Each record becomes one row.
                if not isinstance(record, dict):  # Skip a malformed entry rather than write a broken row.
                    logger.warning("Skipping a non-dict entry in the %s field", key)  # Name the skipped entry.
                    continue
                rows.append({"msp_id": msp_id, "record_type": record_type, **record})  # Tag, then copy the record.
        logger.debug("Built %d MSP license detail rows", len(rows))  # Post-build count trace.
        return DataProcessingUtils.flatten_nested_fields(rows)  # Flatten any nested field before the write.

    @staticmethod
    def _persist(rows: list[dict[str, Any]], filename: str, api_function_name: str, noun: str) -> None:
        """Escape and persist one set of rows, or report that there are none.

        Why:
            An MSP with no license record is legitimate, so the exporter reports
            the empty result plainly instead of failing.

        Args:
            rows: The flattened rows to write. May be empty.
            filename: The output filename, used as the CSV name or the table name.
            api_function_name: The key that selects the primary-key strategy.
            noun: The word shown to the operator, for example ``license summary``.
        """
        mh = SourceDependencyResolver  # WHY: resolve source dependencies without importing the root module.
        if not rows:  # No rows, so inform the operator and return.
            logger.info("! No MSP %s data found", noun)  # ASCII-only user notice.
            return
        sanitized_data = DataProcessingUtils.escape_multiline(rows)  # Make multiline values CSV-safe.
        mh.DataExporter.write_with_format_selection(  # Persist through the CSV, SQLite, or Arango selector.
            sanitized_data, filename, api_function_name=api_function_name
        )
        logger.debug("%s persisted %d rows to %s", api_function_name, len(rows), filename)  # Post-call count.
        logger.info("! %d MSP %s records exported to %s", len(rows), noun, filename)  # User notice with count.

    @staticmethod
    def _run_organization_history() -> None:
        """Run the organization license history console with the active CLI session.

        Why:
            The selector and the export live in the shared licensing history
            service, so the CLI, SSH, and the portal produce the same files.
        """
        # Import here so the module's top-level names stay unchanged.
        from src.interfaces.portals.licensing_comparison.export.cli import (
            LicenseHistoryConsole,  # WHY: the organization history selector shared with the portal and SSH.
        )
        from src.mist.access.api import api_usage_cache  # WHY: the shared quota cache that the rate limiter reads.

        mh = SourceDependencyResolver  # WHY: resolve the active session and org without importing the root module.
        logger.info("Starting the organization license history console.")  # Log before the console starts.
        LicenseHistoryConsole.run(mh.apisession, mh.org_id, api_usage_cache.api_usage_cache)  # Shared selector.
        logger.debug("The organization license history console returned.")  # Log after the console returns.

    @staticmethod
    def licenses() -> None:
        """Export the license summary and the license details for an MSP (menu 238).

        Why:
            Interactive menu entry point. The method owns the prompt, the API
            call, and the two writes, and it keeps every failure inside the menu.
        """
        logger.info("MSP Licenses:")  # Menu header echoed to the operator.
        mode = InputUtils.safe_input(
            "Enter 1 for the MSP license export (default), or 2 for organization license history: ",
            default_value="1",
            allow_empty=True,
            context="msp_license.mode",
        ).strip()  # EOF returns the default. Blank input and Ctrl+C keep the MSP export.
        if mode == "2":  # Organization history works for zero, one, and several MSP grants.
            MSPLicenseExporter._run_organization_history()  # Hand off to the shared selector and export.
            return
        if mode not in ("", "1"):  # Any other answer is refused before a Mist call.
            logger.warning("! Enter 1 or 2. No license export was started.")  # Name the valid answers.
            return
        msp_id = MSPLicenseExporter._MSPLicenseSource.select_msp_id()  # Select an MSP or keep the manual fallback.
        if msp_id is None:  # The picker or prompt already logged the cancellation.
            return
        try:
            payload = MSPLicenseExporter._MSPLicenseSource._fetch(msp_id)  # Read the aggregate body once.
            summary_rows = [MSPLicenseExporter._build_summary_row(msp_id, payload)] if payload else []  # One row.
            detail_rows = MSPLicenseExporter._build_detail_rows(msp_id, payload)  # One row for each record.
            stem = f"MSPLicenses_{msp_id.replace(' ', '_')}"  # Per-MSP filename stem shared by both files.
            MSPLicenseExporter._persist(summary_rows, f"{stem}_summary.csv", "listMspLicenses", "license summary")
            MSPLicenseExporter._persist(detail_rows, f"{stem}_details.csv", "listMspLicensesDetails", "license detail")
        except Exception as e:  # surface any SDK or network error, keep the menu alive.
            logging.error("Error fetching the licenses for MSP %s: %s", msp_id, e)  # Failure context.
            logging.info("! Error fetching MSP license data: %s", e)  # ASCII-only user notice.
