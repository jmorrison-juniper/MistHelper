"""Audit orchestrator for the address-audit feature (1003-site-address-audit).

``AddressAuditEngine`` is the single menu entry point. It loads the customer CSV,
matches each row to a Mist site (serial golden key, fuzzy fallback), enriches with
SNMP location, resolves/validates the address through the free tiers, classifies
each row into one of eleven states, renders the comparison table, and offers to save
the results to CSV. The audit itself is read-only. Afterwards the operator may
opt in to push corrected addresses back to Mist via ``AddressCorrector``, gated by
a batch confirmation and a per-site ``[y/N]`` before/after review.

The orchestration is split into small private helpers so every method stays
within the Five-Item Rule. The classification helpers (``_classify`` and its
companions) are pure and unit-testable without any live API.
"""

from __future__ import annotations  # PEP 604 union syntax on Python 3.13.

import csv  # A parse error can contain private input details.
import glob  # Discover candidate CSV/TSV files in data/.
import logging  # Action logging before/after every operation (project NON-NEGOTIABLE).
import os  # Path handling and environment access.
import re  # Address normalization / suite extraction in classification.
import sys  # Detect a non-interactive stdout to suppress the progress bar.
from collections.abc import Callable  # Type of the collaborator factory used by _default.
from contextlib import contextmanager  # Scope the console-log suppression to one run.
from dataclasses import dataclass, field  # Give each invocation a separate summary.
from typing import Any, TypeVar  # Loose typing for Mist API records + generic collaborator default.

import mistapi  # Mist API SDK (sole Mist interface. Hard dependency of MistHelper).

from src.foundation.support.utils.input_utils import InputUtils  # EOF-safe operator prompts.
from src.foundation.support.utils.tls_policy import TLSVerificationPolicy  # One control for certificate verification.
from src.mist.resources.site.address_audit.address_corrector import AddressCorrector  # Optional Mist write-back.
from src.mist.resources.site.address_audit.address_resolver import AddressResolver  # Tiered resolver.
from src.mist.resources.site.address_audit.audit_reporter import AddressAuditReporter  # CSV writer.
from src.mist.resources.site.address_audit.business_authority_ingester import (  # Import the moved dependency.
    BusinessAuthorityIngester,
)
from src.mist.resources.site.address_audit.comparison_display import ComparisonTableRenderer  # Table + prompt.
from src.mist.resources.site.address_audit.csv_ingester import CSVAddressIngester  # CSV parser.
from src.mist.resources.site.address_audit.models import (  # Shared dataclasses.
    AddressRow,
    AuditCounters,
    AuditResult,
    MatchedSite,
    ResolveCandidates,
    UIGeocoderConfig,
)
from src.mist.resources.site.address_audit.perf import PhaseTimer  # Per-phase timing to expose slow stages.
from src.mist.resources.site.address_audit.site_matcher import SiteMatchingEngine  # Serial/fuzzy matcher.
from src.mist.resources.site.address_audit.snmp_enricher import SNMPLocationEnricher  # SNMP enrichment.
from src.mist.resources.site.address_audit.suite_patterns import (
    SUITE_PATTERN_CAPTURE as _SUITE_PATTERN,
)  # Shared suite detector (capturing).

try:  # Optional dependency: tqdm renders the per-row progress bar.
    from tqdm import tqdm  # Progress bar for the resolve loop.
except ImportError:  # pragma: no cover -- exercised only when tqdm is absent.
    tqdm = None  # type: ignore[assignment]  # Sentinel; _progress degrades to a plain iterator.

_DATA_DIR = "data"  # Directory scanned for the customer CSV.
_DIRECTIONALS = {  # Street-name directional tokens, normalized to their abbreviation.
    "n": "N",
    "s": "S",
    "e": "E",
    "w": "W",
    "ne": "NE",
    "nw": "NW",
    "se": "SE",
    "sw": "SW",
    "north": "N",
    "south": "S",
    "east": "E",
    "west": "W",
    "northeast": "NE",
    "northwest": "NW",
    "southeast": "SE",
    "southwest": "SW",
}
_INVALID_CHOICE: Any = object()  # WHY: Sentinel from menu parser when raw entry is neither valid index nor 'q'.
_T = TypeVar("_T")  # Generic collaborator type used by the ``_default(injected, factory)`` helper.

logger = logging.getLogger(__name__)  # WHY: module-scoped logger for #886 print/logging migration.


@dataclass(frozen=True, slots=True)
class _AuditContext:
    """Keep the audit inputs and its own counters together, even when the engine runs again."""

    business: str  # Optional business-name prefix injected into geocoding queries (empty when skipped).
    ui_geocode: bool  # Whether Tier-3 (browser/Google) geocoding may attach for this run.
    authoritative_index: dict[str, dict[str, list[Any]]]  # Pre-indexed authoritative CSV lookup (empty when unused).
    counters: AuditCounters = field(default_factory=AuditCounters)  # Never share totals between operators.


class _AddressAuditConsoleFilter(logging.Filter):
    """Console filter that drops log records emitted from the address_audit package.

    The address audit talks to the operator through ``print`` (the comparison
    table, the post-table prompts, the write-back confirmations). Every
    ``logging.*`` call it makes is a diagnostic trail destined for
    ``data/script.log``. Attached to the root logger's CONSOLE handlers (and only
    for the duration of a run), this filter keeps that diagnostic noise -- for example the
    Nominatim "no result" warnings -- out of the terminal, where it would corrupt
    the tqdm progress bar. File handlers never receive this filter, so the full log
    trail is preserved.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        """Return False (drop from console) for records whose source is in address_audit."""
        path = (record.pathname or "").replace("\\", "/")  # Normalize separators for a portable check.
        return "/address_audit/" not in path  # Keep every record except this package's own logs.


class AddressAuditEngine:
    """Orchestrate the CSV address audit, render the comparison, and optionally write back."""

    def __init__(
        self,
        ingester: CSVAddressIngester | None = None,
        authority_ingester: BusinessAuthorityIngester | None = None,
        enricher: SNMPLocationEnricher | None = None,
        renderer: ComparisonTableRenderer | None = None,
        reporter: AddressAuditReporter | None = None,
    ) -> None:
        """Store collaborators (injectable for tests. Sensible defaults otherwise)."""
        self._ingester = self._default(ingester, CSVAddressIngester)  # CSV parser (default or injected).
        self._authority_ingester = self._default(authority_ingester, BusinessAuthorityIngester)  # Authority parser.
        self._enricher = self._default(enricher, SNMPLocationEnricher)  # SNMP enrichment (default or injected).
        self._renderer = self._default(renderer, ComparisonTableRenderer)  # Table + prompt (default or injected).
        self._reporter = self._default(reporter, AddressAuditReporter)  # CSV report writer (default or injected).

    @staticmethod
    def _default(injected: _T | None, factory: Callable[[], _T]) -> _T:
        """Return ``injected`` when supplied, else construct a fresh ``factory()`` instance."""
        if injected is not None:  # Test/caller supplied an override -> honour it verbatim.
            return injected  # Preserve the injected collaborator without reconstructing it.
        return factory()  # No override -> build the production default lazily so tests never touch it.

    def run(self, apisession: Any, org_id: str, *, ui_geocode: bool | None = None) -> None:
        """Menu entry point: drive the full audit pipeline end-to-end.

        The Mist site address, the SNMP location variable, and the customer CSV
        are all treated as *hints* -- none is authoritative. The resolver fuses
        them into one best-guess query and prefers an external verifier
        (OpenStreetMap, plus Tier-3 browser geocoding when a debuggable browser
        is reachable) to deduce the true, shippable address. The whole run is
        wrapped so this feature's diagnostic logging goes to ``data/script.log``
        only, never the terminal (keeps the progress bar clean).
        """
        with self._console_logs_to_file_only():  # Address-audit logs -> file only. Console stays clean.
            enabled = self._ui_geocode_enabled(ui_geocode)  # Resolve permission once for the entire audit.
            self._run_pipeline(apisession, org_id, enabled)  # Share the decision with every row.

    def _run_pipeline(self, apisession: Any, org_id: str, ui_geocode: bool) -> None:
        """Run the audit pipeline: select CSV, audit, render, and offer write-back."""
        logger.info("Starting site address audit (tier3_geocode=%s)", ui_geocode)  # Action-log start.
        csv_path = self._select_csv_file()  # Pick the customer CSV from data/.
        if csv_path is None:  # The selector explains a missing file or cancellation.
            return  # Clean early return.
        rows, failures = self._read_primary(csv_path)  # A file read failure must not expose an input path.
        counters = AuditCounters(total_rows=len(rows), parse_failures=failures)  # Distinguish omissions from misses.
        if not rows:  # Every row was malformed/empty-serial.
            InputUtils.show_operator("No valid rows in the address file (%d skipped).", failures)  # Report omissions.
            return  # Nothing further to do.
        business_csv_path = self._select_business_csv_file(csv_path)  # Optional second prompt for authoritative CSV.
        ctx = _AuditContext(  # Pass the input counts to the same run that classifies the rows.
            business=self._resolve_business_name(),  # Business-name prefix (env or prompt).
            ui_geocode=ui_geocode,  # Whether Tier-3 web geocoding may attach for this run.
            authoritative_index=self._load_business_authority_index(business_csv_path),  # Pre-indexed authority.
            counters=counters,  # Keep the totals independent of other audits.
        )
        results = self._audit_rows(apisession, org_id, rows, ctx)  # Core pipeline driven by the bundled context.
        self._renderer.render(results)  # Render the comparison table.
        self._finish(results, apisession, counters)  # Report the totals before any optional correction.
        logger.debug("Completed the address audit for %d rows.", len(results))  # Keep report data private.

    @contextmanager
    def _console_logs_to_file_only(self) -> Any:
        """Suppress this feature's logging on CONSOLE handlers for the duration of a run.

        Attaches an ``_AddressAuditConsoleFilter`` to every console (stream)
        handler on the root logger, then removes it afterwards. The file handler is
        never touched, so ``data/script.log`` still captures everything -- the
        operator sees only the table, prompts, and progress bar on screen, with the
        Nominatim "no result" warnings and other diagnostics confined to the file.
        """
        handlers = self._console_handlers()  # Snapshot of the console handlers currently attached to root.
        log_filter = _AddressAuditConsoleFilter()  # Drops only address_audit records from console.
        for handler in handlers:  # Attach the filter to each console handler.
            handler.addFilter(log_filter)  # Runtime filter registration on this handler.
        try:
            yield  # Run the audit with console diagnostics suppressed.
        finally:
            for handler in handlers:  # Always detach, even when the run raises.
                handler.removeFilter(log_filter)  # Runtime filter removal to leave logging state pristine.

    @staticmethod
    def _console_handlers() -> list[logging.Handler]:
        """Return the console (non-file) ``StreamHandler`` instances on the root logger."""
        root = logging.getLogger()  # Root logger carries both file and console handlers.
        return [handler for handler in root.handlers if AddressAuditEngine._is_console_handler(handler)]  # Keep files.

    @staticmethod
    def _is_console_handler(handler: logging.Handler) -> bool:
        """Return True for a console-bound ``StreamHandler`` (that is not a ``FileHandler``)."""
        if not isinstance(handler, logging.StreamHandler):  # Not a stream handler at all -> never console.
            return False  # Ignore this handler for console-filter purposes.
        return not isinstance(handler, logging.FileHandler)  # StreamHandler AND not-a-FileHandler == console.

    def _audit_rows(
        self, apisession: Any, org_id: str, rows: list[AddressRow], ctx: _AuditContext
    ) -> list[AuditResult]:
        """Load Mist data, match/enrich/resolve every row, and classify the outcomes."""
        inventory_by_serial, sites_by_id, sites_list = self._load_mist_data(apisession, org_id)  # One read.
        matcher = SiteMatchingEngine(inventory_by_serial, sites_by_id, self._fuzzy_threshold())  # In-memory matcher.
        matched = self._match_sites(rows, matcher, sites_list)  # Serial -> fuzzy fallback per row.
        self._enrich_sites(apisession, matched)  # Fill SNMP location on matched sites.
        if not self._has_matched_rows(matched):  # Every row unmatched: no resolver, no browser.
            logger.info("No row matched a site. The audit needs no resolver or browser.")  # Explain the early exit.
            return self._resolve_and_classify(rows, matched, None, ctx)  # Classify every row as UNMATCHED.
        perf = PhaseTimer()  # One timer shared by the resolver + geocoder for this run.
        browser = self._make_ui_geocoder(perf) if ctx.ui_geocode else None  # Acquire only with permission.
        try:  # A partial connection can own a driver and a profile.
            resolver = self._build_resolver(browser, perf)  # Check readiness before selecting the cache.
            results = self._resolve_and_classify(rows, matched, resolver, ctx)  # Share one resolver across all rows.
        finally:
            if browser is not None:  # Release the session on completion, cancellation, and errors.
                browser.close()  # Let the geocoder release only the resources it owns.
        if not perf.is_empty():  # Emit the per-phase timing breakdown so slow stages are visible.
            logger.info("Address audit phase timing (slowest first):\n%s", perf.summary())  # Diagnostic summary.
        return results  # Hand the classified results back to the pipeline.

    def _select_csv_file(self) -> str | None:
        """Find CSV/TSV files in data/. Auto-pick one, prompt when several, else None."""
        candidates = self._address_files()  # Recheck the files when the worker starts.
        if InputUtils.has_named_answers() or len(candidates) > 1:  # A sole remaining file can be a replacement.
            return self._prompt_csv_choice(candidates)  # Honor a queued choice even with one file.
        if not candidates:  # No files at all.
            InputUtils.show_operator("No CSV/TSV files found in data/. Add an address file and retry.")  # Explain exit.
            return None  # Signal "nothing to audit".
        name = os.path.basename(candidates[0])  # Show only the selected file name.
        InputUtils.show_operator("Selected address file: %s", name, private=True)  # Never use the shared log.
        return candidates[0]  # Only a terminal can choose the sole current file automatically.

    @staticmethod
    def _address_files() -> list[str]:
        """Use regular files only, as the portal does when it accepts the run."""
        logger.info("Checking address files.")  # Do not record private names.
        patterns = ("*.csv", "*.tsv")  # Match the file types in the portal.
        paths = (path for pattern in patterns for path in glob.glob(os.path.join(_DATA_DIR, pattern)))  # Local only.
        files = sorted(path for path in paths if os.path.isfile(path))  # Keep CLI numbering stable.
        logger.debug("Found %d address files.", len(files))  # Omit private names.
        return files  # The terminal uses this order for numeric choices.

    @staticmethod
    def _queued_file(context: str, candidates: list[str]) -> str | None:
        """Read a fixed answer once and reject stale names before the audit contacts Mist."""
        logger.info("Checking the submitted file choice for %s.", context)  # The context identifies the control.
        raw = InputUtils.safe_input("", context=context)  # The portal already collected this decision.
        if not raw and context == "address_audit_business_csv_pick":  # Only the second file is optional.
            logger.debug("The operator skipped the business file.")  # No name needs verification.
            return None  # Only the optional authority selection permits a blank answer.
        selected = AddressAuditEngine._csv_file_from_name(raw, candidates)  # Never use a position in a new list.
        if selected is None:  # Do not substitute a different file after submission.
            logger.error("The selected address file is unavailable for %s.", context)  # Do not expose the name.
            raise ValueError("The selected file is no longer available. Refresh the file list and retry.")  # Stop here.
        logger.debug("Verified the file choice for %s.", context)  # Do not log the submitted answer.
        return selected  # Only use a candidate still on disk.

    def _prompt_csv_choice(self, candidates: list[str]) -> str | None:
        """Prompt the operator to choose one CSV from a numbered list. Empty input aborts."""
        if InputUtils.has_named_answers():  # A fixed browser answer cannot change on a retry.
            return self._queued_file("address_audit_csv_pick", candidates)  # Workers cannot retry.
        InputUtils.show_operator("Available CSV files in data/:")  # Explain the numbered list.
        for index, path in enumerate(candidates, start=1):  # Enumerate options 1..N.
            InputUtils.show_operator("  [%s] %s", index, os.path.basename(path), private=True)  # Limit file visibility.
        while True:  # Loop until a valid selection is made or the operator/EOF aborts.
            logger.info("Requesting the primary file choice.")  # Keep the list on the private terminal.
            prompt = "Select file number: "  # The terminal permits a new choice after an invalid entry.
            raw = InputUtils.safe_input(prompt, context="address_audit_csv_pick").strip()  # Also accept a file name.
            logger.debug("Primary choice supplied: %s.", bool(raw))  # A typed file name is private.
            if not raw:  # Blank input and EOF cancel the selection.
                InputUtils.show_operator("No CSV selected. Skipping address audit.")  # Distinguish cancellation.
                return None  # Caller treats None as "nothing to audit".
            selected = self._parse_csv_choice(raw, candidates)  # Resolve a current numeric or exact-name choice.
            if selected is not None:  # Only an existing listed candidate can proceed.
                return selected  # Return the selected path.
            InputUtils.show_operator("Invalid selection. Enter 1-%d.", len(candidates))  # Show the available range.

    @staticmethod
    def _parse_csv_choice(raw: str, candidates: list[str]) -> str | None:
        """Resolve a one-based index or an exact ``file:<name>`` candidate."""
        if raw.isdigit() and 1 <= int(raw) <= len(candidates):  # Keep the existing CLI choice contract.
            return candidates[int(raw) - 1]  # Map the numbered row to its candidate.
        return AddressAuditEngine._csv_file_from_name(raw, candidates)  # Resolve a browser value by exact name.

    @staticmethod
    def _csv_file_from_name(raw: str, candidates: list[str]) -> str | None:
        """Return only the listed candidate whose basename matches the browser value."""
        prefix = "file:"  # Separate file names from numeric CLI indices.
        if not raw.startswith(prefix):  # Reject arbitrary paths and untagged values.
            return None  # The caller reports an invalid choice.
        file_name = raw[len(prefix) :]  # Keep the browser answer to one path component.
        return next(  # Match only a current candidate and never trust a submitted path.
            (path for path in candidates if os.path.basename(path) == file_name),
            None,
        )

    def _select_business_csv_file(self, primary_csv_path: str) -> str | None:
        """Prompt for an optional business-authoritative CSV from data/ (second selector)."""
        candidates = self._address_files()  # Detect removal during primary input processing.
        if not candidates and not InputUtils.has_named_answers():  # A queued choice still needs verification.
            logger.debug("No candidate business-authoritative CSV files found in %s", _DATA_DIR)  # Trace skip.
            return None  # Continue without authority data.
        return self._prompt_business_csv_choice(candidates, primary_csv_path)  # Prompt operator from indexed list.

    def _prompt_business_csv_choice(self, candidates: list[str], primary_csv_path: str) -> str | None:
        """Prompt for a business-authoritative CSV file index, or skip with ``q``."""
        self._print_business_csv_menu(candidates, primary_csv_path)  # Show the numbered choices once.
        return self._read_business_csv_selection(candidates)  # Re-prompt loop until valid answer or explicit skip.

    @staticmethod
    def _print_business_csv_menu(candidates: list[str], primary_csv_path: str) -> None:
        """Print the numbered business-authoritative CSV menu with a primary-file marker."""
        InputUtils.show_operator("\nOptional: select a business address file in data/ or enter q to skip.")  # No names.
        for index, path in enumerate(candidates, start=1):  # Enumerate options 1..N.
            marker = " (primary file)" if path == primary_csv_path else ""  # Guard hint when selecting same file.
            InputUtils.show_operator("  [%s] %s%s", index, os.path.basename(path), marker, private=True)  # Local only.

    def _read_business_csv_selection(self, candidates: list[str]) -> str | None:
        """Loop reading operator input until a valid index or explicit 'q' skip is entered."""
        if InputUtils.has_named_answers():  # A missing authority file is not permission to skip it.
            return self._queued_file("address_audit_business_csv_pick", candidates)  # Preserve an explicit skip.
        while True:  # Re-prompt until valid selection or explicit skip.
            logger.info("Requesting the optional business file.")  # Keep the file list private.
            raw = InputUtils.safe_input(  # Only a terminal can retry a choice.
                "Select business file number (or q to skip): ", context="address_audit_business_csv_pick"
            ).strip()  # Normalize once for downstream comparisons.
            logger.debug("Business file choice supplied: %s.", bool(raw))  # Never log the answer.
            if not raw:  # Treat an empty answer as a skip instead of repeating it forever.
                logger.info(
                    "Business-authoritative CSV selection skipped (empty input)"
                )  # Action-log the implicit skip.
                return None  # Proceed without authority data.
            picked = self._parse_business_csv_choice(raw, candidates)  # Interpret the raw operator entry.
            if picked is not _INVALID_CHOICE:  # Valid choice (path) or explicit skip (None) -> exit the retry loop.
                return picked  # type: ignore[no-any-return]  # Sentinel guarantees str|None here.
            InputUtils.show_operator("Invalid selection. Enter 1-%d or q to skip.", len(candidates))  # Explain retry.

    @staticmethod
    def _parse_business_csv_choice(raw: str, candidates: list[str]) -> Any:
        """Return the picked path, ``None`` for skip, or ``_INVALID_CHOICE`` when unrecognized."""
        if raw.lower() == "q":  # Operator explicitly skips the authority dataset for this run.
            logger.info("Business-authoritative CSV selection skipped by operator")  # Action-log skip.
            return None  # Proceed without authority data.
        picked = AddressAuditEngine._business_csv_from_index(raw, candidates)  # Try to resolve raw as a menu index.
        if picked is None:  # Browser values name the file, not its row number.
            picked = AddressAuditEngine._csv_file_from_name(raw, candidates)  # Match only the listed basename.
        if picked is None:  # Not a valid numeric index -> report as invalid so the loop re-prompts.
            return _INVALID_CHOICE  # Sentinel prompts the outer loop to ask again.
        logger.info("Selected a business address file.")  # Do not repeat the private file name.
        return picked  # Use the selected authority file.

    @staticmethod
    def _business_csv_from_index(raw: str, candidates: list[str]) -> str | None:
        """Return the ``candidates`` entry for a valid 1..N menu index, else ``None``."""
        if not raw.isdigit():  # Non-numeric entry cannot be a menu index.
            return None  # Signal "not a valid index".
        index = int(raw)  # Parse once so the range check has a clean integer.
        if 1 <= index <= len(candidates):  # In-range menu selection -> resolve to the picked path.
            return candidates[index - 1]  # 1-based menu maps to a 0-based list index.
        return None  # Out-of-range -> caller treats as invalid.

    def _read_primary(self, path: str) -> tuple[list[AddressRow], int]:
        """Keep paths and rejected input out of the worker error after file selection."""
        try:
            return self._ingester.load(path)  # Access can change after the directory check.
        except (OSError, UnicodeError, csv.Error) as exc:
            logger.error("Cannot read the primary address file (%s).", type(exc).__name__)  # Hide the path.
            raise ValueError("Cannot read the primary address file. Check the file and retry.") from None  # Hide paths.

    def _load_business_authority_index(
        self,
        business_csv_path: str | None,
    ) -> dict[str, dict[str, list[Any]]]:
        """Allow a terminal to omit an unreadable reference, but respect a fixed portal selection."""
        if not business_csv_path:  # No authority file selected this run.
            return {"by_name": {}, "by_full": {}, "by_no_suite": {}}  # Empty index keeps flow unchanged.
        try:
            rows = self._authority_ingester.load(business_csv_path)  # Parse authoritative rows from selected file.
            return self._authority_ingester.build_index(rows)  # Pre-index for O(1) per-row lookup.
        except (OSError, UnicodeError, csv.Error) as exc:
            if InputUtils.has_named_answers():  # A browser selection is not permission to omit the file.
                logger.error("Cannot read the business address file (%s).", type(exc).__name__)  # Hide private paths.
                message = "Cannot read the business address file. Check the file and retry."  # Safe portal notice.
                raise ValueError(message) from None  # Do not silently omit a submitted file.
            notice = "Cannot read the business file (%s). Continuing without it."  # The terminal file is optional.
            InputUtils.show_operator(notice, type(exc).__name__)  # Do not print the file contents.
            return {"by_name": {}, "by_full": {}, "by_no_suite": {}}  # Degrade to empty authority index.

    @staticmethod
    def _resolve_business_name() -> str:
        """Read BUSINESS_NAME from the environment, or prompt once (skippable)."""
        configured = os.environ.get("BUSINESS_NAME", "").strip()  # Preferred .env source.
        if configured:  # Already configured -> use it silently.
            return configured  # Business name from environment.
        logger.info("Requesting an optional business name.")  # Keep the query private.
        answer = InputUtils.safe_input(  # A blank answer omits the business prefix.
            'Enter business name for geocoding queries (e.g. "Starbucks"), or press Enter to skip: ',
            context="address_audit_business_name",
        ).strip()
        logger.debug("Business name supplied: %s.", bool(answer))  # Do not log the name.
        return answer  # Use only for this run.

    def _load_mist_data(
        self, apisession: Any, org_id: str
    ) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], list[dict[str, Any]]]:
        """Read org inventory + sites once and build serial/site lookup maps."""
        logger.info("Reading the Mist device inventory.")  # Only a complete inventory permits a fuzzy match.
        try:
            inventory = mistapi.api.v1.orgs.inventory.getOrgInventory(apisession, org_id)  # Selected scope only.
            devices = self._get_all(inventory, apisession)  # Validate every page before matching serials.
            logger.debug("Complete inventory: %s.", devices is not None)  # Distinguish empty from unavailable.
            logger.info("Reading the Mist site list.")  # Resolve assignments in the same organization.
            response = mistapi.api.v1.orgs.sites.listOrgSites(apisession, org_id, limit=1000)  # First page only.
            sites = self._get_all(response, apisession)  # Do not index partial site data.
            logger.debug("Complete site list: %s.", sites is not None)  # Omit names and addresses.
        except (OSError, RuntimeError, ValueError) as exc:
            logger.error("Mist list request failed (%s).", type(exc).__name__)  # Omit request details.
            devices = sites = None  # Never mix valid records with incomplete evidence.
        if devices is None or sites is None:  # A failed list is not proof of an unknown serial.
            notice = "Mist could not return both lists. All rows remain unmatched. Retry the audit."  # Recovery step.
            InputUtils.show_operator(notice)  # Show the cause even when diagnostic output is off.
            return {}, {}, []  # A failed read cannot prove that a serial is absent.
        inventory_by_serial = {d.get("serial", ""): d for d in devices if d.get("serial")}  # serial -> device.
        sites_by_id = {s.get("id", ""): s for s in sites if s.get("id")}  # site_id -> site.
        logger.debug("Loaded %d devices, %d sites", len(inventory_by_serial), len(sites_by_id))  # Action-log.
        return inventory_by_serial, sites_by_id, sites  # Hand back maps + raw site list (fuzzy needs it).

    @staticmethod
    def _get_all(response: Any, apisession: Any) -> list[dict[str, Any]] | None:
        """Return complete lists only. An empty inventory and an unavailable inventory have different meanings."""
        records: list[dict[str, Any]] = []  # Hold records until the last page succeeds.
        seen: set[str] = set()  # Refuse a repeated cursor instead of processing a partial list.
        while True:  # The SDK supplies the next page link, not a fixed page count.
            page = AddressAuditEngine._page_records(response)  # Reject an error body before it enters the list.
            if page is None:  # An empty successful page is valid.
                return None  # Discard earlier pages as well.
            records.extend(page)  # Preserve the order across pages.
            cursor = getattr(response, "next", None)  # The last SDK response has no next link.
            if cursor is None:  # Only the last page establishes a complete list.
                logger.debug("Mist returned %d records.", len(records))  # Keep inventory values private.
                return records  # A complete empty list can support a fuzzy match.
            if not isinstance(cursor, str) or not cursor.strip() or cursor in seen:  # Stop a pagination loop.
                logger.warning("Mist returned an invalid or repeated page link.")  # The link can identify the site.
                return None  # Discard earlier pages too.
            seen.add(cursor)  # Detect cycles longer than one page.
            logger.info("Reading the next Mist page.")  # The SDK owns the page link.
            response = mistapi.get_next(mist_session=apisession, response=response)  # Retain the SDK session.
            logger.debug("Mist page request complete. Page count: %d.", len(seen) + 1)  # Include the initial page.

    @staticmethod
    def _page_records(response: Any) -> list[dict[str, Any]] | None:
        """Accept a list or a results envelope only after checking the status of this page."""
        status = getattr(response, "status_code", None)  # A missing response has no trustworthy status.
        if not isinstance(status, int) or not 200 <= status < 300:  # Check status before inspecting records.
            logger.warning("Mist refused a list page or returned no successful status.")  # Omit the response.
            return None  # Invalidate the complete list.
        data = getattr(response, "data", None)  # The SDK can return either supported list shape.
        rows = data.get("results") if isinstance(data, dict) else data  # Unwrap a paginated response.
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):  # Refuse mixed shapes.
            logger.warning("Mist returned an invalid record list.")  # Do not print the invalid record.
            return None  # Filtering the list could hide an assignment.
        return rows  # Preserve an empty success.

    def _match_sites(
        self, rows: list[AddressRow], matcher: SiteMatchingEngine, sites_list: list[dict[str, Any]]
    ) -> list[MatchedSite]:
        """Match each row. Only a serial absent from inventory may fall back to fuzzy."""
        logger.info("Matching %d audit rows to Mist sites", len(rows))  # Action-log start.
        matched = [self._match_row(row, matcher, sites_list) for row in rows]  # One outcome per row, in order.
        logger.debug(
            "Matched %d of %d audit rows", sum(1 for site in matched if site.site_id), len(matched)
        )  # Result count.
        return matched  # Hand back one MatchedSite per row.

    def _match_row(self, row: AddressRow, matcher: SiteMatchingEngine, sites_list: list[dict[str, Any]]) -> MatchedSite:
        """Resolve one row. An empty street or a known unassigned device never reaches fuzzy matching."""
        if not row.address.strip():  # Empty street gives no address evidence to audit.
            logger.debug("No match: empty street.")  # The reason is public, but the serial is private.
            return MatchedSite(match_strategy="unmatched", unmatched_reason="empty_address")  # No lookup, no fuzzy.
        result = matcher.match_serial(row.serial)  # Golden-key serial lookup first.
        if result.unmatched_reason != "serial_not_found":  # A serial hit, or a known device with no site.
            return result  # Keep the serial outcome; fuzzy would replace a known device with a guess.
        return matcher.match_fuzzy(self._csv_text(row), sites_list)  # Fuzzy only for a serial not in inventory.

    @staticmethod
    def _has_matched_rows(matched: list[MatchedSite]) -> bool:
        """Return True when at least one row matched a site and needs resolution."""
        return any(site.match_strategy != "unmatched" for site in matched)  # Unmatched rows need no resolver.

    def _enrich_sites(self, apisession: Any, matched: list[MatchedSite]) -> None:
        """Populate ``snmp_location`` on each matched site (deduped, fail-soft)."""
        logger.info("Checking SNMP locations for matched sites.")  # Read each site at most once per run.
        settings_cache: dict[str, dict[str, Any]] = {}  # site_id -> fetched settings record.
        for site in matched:  # Walk every matched site.
            if not site.site_id:  # Skip unmatched rows.
                continue  # Nothing to enrich.
            record = self._site_settings(apisession, site.site_id, settings_cache)  # Fetch (cached).
            site.snmp_location = self._enricher.enrich(record)  # Best SNMP location (or None).
        logger.debug("Checked settings for %d distinct sites.", len(settings_cache))  # No site IDs.

    def _site_settings(self, apisession: Any, site_id: str, cache: dict[str, dict[str, Any]]) -> dict[str, Any]:
        """Fetch a site's settings (vars + snmp_config), memoized per site_id."""
        if site_id in cache:  # Already fetched this run.
            return cache[site_id]  # Reuse the cached record.
        logger.info("Reading site settings for SNMP location.")  # Do not expose the requested site.
        record: dict[str, Any] = {}  # Missing settings must not discard the matched row.
        try:
            response = mistapi.api.v1.sites.setting.getSiteSetting(apisession, site_id)  # Read only this match.
            data = getattr(response, "data", None)  # Error responses can also contain dictionaries.
            if getattr(response, "status_code", None) == 200 and isinstance(data, dict):  # Require both checks.
                record = data  # The enricher reads this record without adding an identifier.
            else:
                logger.warning("Mist did not return valid site settings. No SNMP location is available.")  # No payload.
        except (OSError, RuntimeError, ValueError) as exc:
            reason = type(exc).__name__  # The exception message can include the site ID.
            logger.error("Cannot read site settings (%s). No SNMP location is available.", reason)  # Safe for a portal.
        logger.debug("Read %d site settings fields.", len(record))  # Exclude private names and values.
        cache[site_id] = record  # Memoize for any repeat site_id.
        return record  # Hand back the settings record.

    def _build_resolver(self, browser: Any, perf: PhaseTimer) -> AddressResolver:
        """Use browser evidence only if the audit can access the search field."""
        if browser is not None and not (browser.connect() and browser.ensure_location_field_ready()):  # Require both.
            InputUtils.show_operator(
                "Browser search unavailable. Use internal data and Nominatim only."
            )  # Explain why.
            browser = None  # Keep partial sessions out of the browser cache.
        return AddressResolver(skip_ssl_verify=self._skip_ssl_verify(), ui_geocoder=browser, perf=perf)  # One per run.

    @staticmethod
    def _geocode_mode(default: str = "auto") -> str:
        """Honor an explicit mode before the default for this invocation."""
        raw = os.environ.get("ADDRESS_AUDIT_GEOCODE", "").strip().lower()  # Normalize the deployment setting.
        if raw in ("off", "0", "no", "false", "none", "disabled"):  # Any disable token.
            return "off"  # Tier 3 turned off.
        if raw in ("attach", "launch", "auto"):  # Explicit, recognized mode.
            return raw  # Honor the operator's choice.
        return default  # A blank or unknown value does not grant permission to an unconfigured CLI.

    @staticmethod
    def _ui_geocode_enabled(ui_geocode: bool | None = None) -> bool:
        """Use automatic selection for interactive calls and explicit CLI requests only, unless configured."""
        default = "off" if ui_geocode is False else "auto"  # Only direct CLI dispatch supplies False.
        return AddressAuditEngine._geocode_mode(default) != "off"  # An explicit prohibition always wins.

    @staticmethod
    def _skip_ssl_verify() -> bool:
        """Return whether to skip TLS verification for the public Nominatim call.

        Defaults to False, because an unverified call exposes the traffic to
        any host on the network path. Set ``MIST_SKIP_SSL_VERIFY=true`` to opt
        out behind a proxy that inspects TLS. A better answer is to mount the
        corporate certificate authority bundle and keep the check on.

        See issue #1914. This helper defaulted to True before that fix.
        """
        return TLSVerificationPolicy.skip_verification()  # One control decides for every caller.

    @staticmethod
    def _make_ui_geocoder(perf: PhaseTimer) -> Any:
        """Create the optional geocoder before the audit acquires browser resources."""
        from src.mist.resources.site.address_audit.ui_geocoder import MistUIGeocoder  # Lazy: optional Playwright.

        return MistUIGeocoder(AddressAuditEngine._ui_config(), perf=perf)  # Share the audit timer and limits.

    @staticmethod
    def _ui_config() -> UIGeocoderConfig:
        """Build a ``UIGeocoderConfig`` from environment overrides (with safe defaults)."""
        config = UIGeocoderConfig()  # Start from the Zscaler-safe defaults.
        config.connect_mode = AddressAuditEngine._geocode_mode()  # off is filtered earlier. Auto/attach/launch here.
        config.dashboard_url = os.environ.get("MIST_DASHBOARD_URL", config.dashboard_url).strip()  # Cloud region.
        config.per_lookup_timeout_s = AddressAuditEngine._env_float(  # Per-lookup timeout override.
            "UI_GEOCODE_TIMEOUT_SECONDS", config.per_lookup_timeout_s
        )
        config.max_lookups = int(AddressAuditEngine._env_float("UI_GEOCODE_MAX_LOOKUPS", config.max_lookups))  # Cap.
        config.min_key_delay_s = (  # The deployment supplies milliseconds, but the browser uses seconds.
            AddressAuditEngine._env_float(  # Lower bound of the typing jitter (ms -> s).
                "UI_GEOCODE_MIN_KEY_DELAY_MS", config.min_key_delay_s * 1000.0
            )
            / 1000.0
        )
        config.max_key_delay_s = (  # Use the same units for both delay limits.
            AddressAuditEngine._env_float(  # Upper bound of the typing jitter (ms -> s).
                "UI_GEOCODE_MAX_KEY_DELAY_MS", config.max_key_delay_s * 1000.0
            )
            / 1000.0
        )
        return config  # Hand back the env-merged config.

    @staticmethod
    def _fuzzy_threshold() -> float:
        """Return the rapidfuzz score cutoff from env (default 85)."""
        return AddressAuditEngine._env_float("FUZZY_MATCH_THRESHOLD", 85.0)  # .env override or default.

    @staticmethod
    def _env_float(name: str, default: float) -> float:
        """Parse a float env var, falling back to ``default`` on absence/parse error."""
        raw = os.environ.get(name, "").strip()  # Read the raw env value.
        if not raw:  # Unset or blank -> use the default.
            return default  # Caller's default.
        try:
            return float(raw)  # Parse the configured numeric value.
        except ValueError:  # Malformed value must not crash the audit.
            logger.warning("Invalid %s=%r; using default %s", name, raw, default)  # Warn and fall back.
            return default  # Safe default.

    def _resolve_and_classify(
        self,
        rows: list[AddressRow],
        matched: list[MatchedSite],
        resolver: AddressResolver | None,
        ctx: _AuditContext,
    ) -> list[AuditResult]:
        """Resolve + classify every row, returning one ``AuditResult`` per CSV row."""
        logger.info("Classifying %d address rows.", len(rows))  # Count even rows without a site.
        results: list[AuditResult] = []  # Accumulator (100% row accountability).
        for row, site in self._progress(list(zip(rows, matched, strict=True)), len(rows)):  # Reject lost rows.
            results.append(self._build_audit_result(row, site, resolver, ctx))  # One classified result per row.
        logger.debug("Classified %d audit rows", len(results))  # Action-log completion.
        self._flag_duplicate_addresses(results)  # Cross-row safety: flag one address shared by 2+ sites.
        self._count_results(results, resolver, ctx.counters)  # Count only the final classifications.
        return results  # Hand back all results.

    @staticmethod
    def _count_results(results: list[AuditResult], resolver: AddressResolver | None, counters: AuditCounters) -> None:
        """Count the final states and service lookups, not individual HTTP attempts."""
        logger.info("Counting final address audit results.")  # Exclude private row values.
        for result in results:  # Each input row contributes to one final state.
            state = result.issue_type  # Duplicate detection can replace an earlier classification.
            counters.by_state[state] = counters.by_state.get(state, 0) + 1  # Retain only states that occurred.
        if resolver is not None:  # An unmatched batch needs no resolver.
            counters.cache_hits = resolver.cache_hits  # Include repeated queries from the same run.
            counters.external_calls = resolver.external_calls  # Include validation and each browser lookup.
        logger.debug("Counted %d rows in %d states.", len(results), len(counters.by_state))  # No private data.

    @staticmethod
    def _flag_duplicate_addresses(results: list[AuditResult]) -> None:
        """Flag any final address shared by two or more distinct sites as DUPLICATE_ADDRESS.

        After correction each site should carry a unique, shippable address. When
        two *different* sites resolve to the *identical* full address (same suite,
        or both lacking one) they are indistinguishable for shipping -- a
        data-integrity problem the operator must resolve, so the row is made
        review-only and excluded from write-back. Sites that share only a base
        street but carry *different* suites are the normal strip-mall case: their
        full addresses differ, so they land in different buckets and are untouched.
        Rows already flagged CONFLICTING_HINTS keep that (more specific) reason.
        """
        buckets = AddressAuditEngine._bucket_by_address(results)  # Group every eligible row by its comparison key.
        for rows in buckets.values():  # Inspect each address bucket for a cross-site collision.
            AddressAuditEngine._apply_duplicate_flag(rows)  # Flag every row in a colliding bucket in one place.

    @staticmethod
    def _bucket_by_address(results: list[AuditResult]) -> dict[str, list[AuditResult]]:
        """Group results by their normalized comparison-key address (skipping ineligible rows)."""
        buckets: dict[str, list[AuditResult]] = {}  # Normalized full address -> rows sharing it.
        for result in results:  # Bucket every row by the address that will identify its site.
            key = AddressAuditEngine._bucket_key(result)  # "" for ineligible rows (leave them out).
            if key:  # Only bucket rows that actually have an address to compare.
                buckets.setdefault(key, []).append(result)  # Group rows by identical normalized address.
        return buckets  # Hand back the bucket map for the collision pass.

    @staticmethod
    def _bucket_key(result: AuditResult) -> str:
        """Return the collision key for a result, or ``''`` when it should be skipped."""
        if result.issue_type in ("UNMATCHED", "CONFLICTING_HINTS"):  # No trusted/unique address to compare.
            return ""  # Signal "leave this row out of the collision pass".
        final = result.suggested_address or AddressAuditEngine._mist_address_str(result)  # Post-audit address.
        return AddressAuditEngine._address_key(final)  # Normalize for an apples-to-apples comparison.

    @staticmethod
    def _apply_duplicate_flag(rows: list[AuditResult]) -> None:
        """Mark every row in ``rows`` as DUPLICATE when the bucket spans 2+ distinct sites."""
        sites = {r.matched_site.site_id for r in rows if r.matched_site.site_id}  # Distinct sites in this bucket.
        if len(sites) < 2:  # One site (or repeats of the same site) -> not a collision.
            return  # Nothing to flag.
        for result in rows:  # Two or more different sites share this exact address -> flag them all.
            AddressAuditEngine._mark_duplicate(result, len(sites))  # Rewrite the row in-place as review-only.

    @staticmethod
    def _mark_duplicate(result: AuditResult, site_count: int) -> None:
        """Rewrite a single result in-place as ``DUPLICATE_ADDRESS`` (review-only, no push)."""
        logger.info("Duplicate address across %d sites. Review required.", site_count)  # Log only the count.
        result.issue_type = "DUPLICATE_ADDRESS"  # Review-only: excluded from the correctable/push set.
        result.suggested_address = ""  # Never recommend pushing a non-unique address.
        result.source = "-"  # No trustworthy single source for a colliding address.

    @staticmethod
    def _mist_address_str(result: AuditResult) -> str:
        """Return the row's current Mist address as one comparable string (or '')."""
        addr = result.matched_site.mist_address  # Mist address payload (full string lives under 'address').
        return (addr.get("address") or "") if isinstance(addr, dict) else ""  # Street string or empty.

    @staticmethod
    def _address_key(text: str) -> str:
        """Normalize a full address into a collision key (country-stripped, lowercased, alnum-collapsed)."""
        no_country = re.sub(r",?\s*(?:USA|United States)\s*$", "", text, flags=re.IGNORECASE)  # Drop trailing country.
        alnum = re.sub(r"[^a-z0-9]+", " ", no_country.lower())  # Collapse punctuation/case to single spaces.
        return " ".join(alnum.split())  # Collapse whitespace -> a stable comparison key.

    def _build_audit_result(
        self,
        row: AddressRow,
        site: MatchedSite,
        resolver: Any,
        ctx: _AuditContext,
    ) -> AuditResult:
        """Resolve one row's address and wrap it in a classified ``AuditResult``."""
        if site.match_strategy == "unmatched":  # No site -> no resolution attempted.
            return AuditResult(address_row=row, matched_site=site, issue_type="UNMATCHED", source="-")  # No lookup.
        candidates = self._build_candidates(row, site, ctx)  # Bundle mist+csv+authority+snmp for the resolver.
        if resolver.has_conflicting_hints(candidates):  # Hints disagree on the building with no majority.
            return self._conflicting_hints_result(row, site)  # Review-only: refuse to auto-pick among divergent hints.
        resolver_result = resolver.resolve(candidates)  # Run the tier cascade (fail-soft).
        return self._compose_audit_result(row, site, resolver_result, candidates)  # Classify + wrap the outcome.

    def _build_candidates(self, row: AddressRow, site: MatchedSite, ctx: _AuditContext) -> ResolveCandidates:
        """Assemble the resolver-input candidates (mist, csv, authority, snmp) for one row."""
        authoritative_addr = self._authority_ingester.match(row, site, ctx.authoritative_index)  # Optional auth hint.
        return ResolveCandidates(  # Bundle the inputs for the resolver.
            mist_address=site.mist_address,  # Current Mist address.
            csv_address=self._csv_to_dict(row),  # Customer CSV address.
            authoritative_address=authoritative_addr,  # Business-authoritative address when uniquely matched.
            snmp_location=site.snmp_location,  # SNMP reference (may be None).
            business_name=ctx.business,  # Optional query prefix.
            ui_geocode=ctx.ui_geocode,  # Whether Tier 3 is permitted.
        )

    @staticmethod
    def _conflicting_hints_result(row: AddressRow, site: MatchedSite) -> AuditResult:
        """Build the review-only ``CONFLICTING_HINTS`` result when the resolver refuses to pick."""
        logger.info("Conflicting address hints. Review required.")  # A site name can include an address.
        return AuditResult(  # Review-only: the tool refuses to auto-pick among divergent stores.
            address_row=row,  # Original CSV row.
            matched_site=site,  # Keep the three hint columns visible for manual review.
            issue_type="CONFLICTING_HINTS",  # Never enters the correctable/push set.
            source="-",  # No single trustworthy source to credit.
            suggested_address="",  # Decline to recommend. Operator compares Mist/CSV/SNMP by hand.
        )

    def _compose_audit_result(
        self,
        row: AddressRow,
        site: MatchedSite,
        resolver_result: Any,
        candidates: ResolveCandidates,
    ) -> AuditResult:
        """Classify a resolved row and wrap the outcome as an ``AuditResult``."""
        issue = self._classify(  # Classify with all available hints, including optional authority data.
            site.mist_address,  # Mist address.
            self._csv_to_dict(row),  # Customer CSV address.
            site.snmp_location,  # SNMP location.
            resolver_result,  # Resolver outcome.
            candidates.authoritative_address,  # Optional authoritative business hint.
        )
        return AuditResult(  # Compose the per-row result.
            address_row=row,  # Original CSV row.
            matched_site=site,  # Match outcome.
            resolver_result=resolver_result,  # Resolver output.
            issue_type=issue,  # Classification state.
            suggested_address=resolver_result.canonical_address or "",  # Suggestion (full).
            source=self._source_label(resolver_result),  # Display source label.
        )

    def _classify(
        self,
        mist_addr: dict[str, Any],
        csv_addr: dict[str, Any],
        snmp_loc: str | None,
        resolver_result: Any,
        authoritative_addr: dict[str, Any] | None = None,
    ) -> str:
        """Return one of the resolved classification states for a row.

        Excludes the out-of-band UNMATCHED / CONFLICTING_HINTS /
        DUPLICATE_ADDRESS states, which are handled upstream.
        """
        if not self._has_external_result(resolver_result):  # No external result -> use internal signals only.
            return self._classify_internal(mist_addr, csv_addr, snmp_loc, authoritative_addr or {})  # Internal path.
        return self._classify_external(mist_addr, resolver_result)  # External hit -> compare against Mist.

    @staticmethod
    def _has_external_result(resolver_result: Any) -> bool:
        """Return True when the resolver produced a usable canonical address."""
        if resolver_result is None:  # Whole result missing -> nothing external to classify against.
            return False  # Force the internal-only classification path.
        return resolver_result.canonical_address is not None  # A None canonical also means no external result.

    def _classify_external(self, mist_addr: dict[str, Any], resolver_result: Any) -> str:
        """Classify a row when the resolver produced an external canonical address."""
        if resolver_result.ambiguous:  # Multiple plausible candidates (mall scenario).
            return "AMBIGUOUS"  # Needs manual disambiguation.
        mist_street = mist_addr.get("address", "")  # Mist street line is the stable anchor.
        canonical = resolver_result.canonical_address  # Suggested/validated address (may be prefixed/partial).
        if not self._same_street(mist_street, canonical):  # Street number/name does not line up.
            return "WRONG_STREET"  # Beyond a suite-level difference.
        if self._missing_house_number(mist_street, canonical):  # Mist street lacks the house number we found.
            return "MISSING_NUMBER"  # Incomplete Mist address -> surface, do not call it a match.
        if self._addresses_agree(mist_street, canonical):  # Same street AND same suite.
            return "ADDRESS_MATCH"  # No change needed.
        return self._classify_suite(mist_street, canonical)  # Same street: compare suites.

    @staticmethod
    def _missing_house_number(mist_street: str, candidate: str) -> bool:
        """Return True when Mist's street lacks a house number that the candidate supplies.

        Both inputs are full formatted address strings ("STREET, CITY, ST ZIP"),
        so we inspect only the leading street segment (before the first comma) and
        require a *leading* digit there. This avoids mistaking a trailing ZIP for a
        house number -- for example Mist ``S Federal Hwy, Fort Pierce, FL 34982`` has no
        house number even though the ZIP contains digits.
        """
        mist_lead = re.match(r"\s*\d", mist_street.split(",", 1)[0])  # Leading digit of the Mist street.
        cand_lead = re.match(r"\s*\d", candidate.split(",", 1)[0])  # Leading digit of the candidate street.
        return bool(cand_lead) and not bool(mist_lead)  # Missing only when the candidate has one and Mist does not.

    def _classify_internal(
        self,
        mist_addr: dict[str, Any],
        csv_addr: dict[str, Any],
        snmp_loc: str | None,
        authoritative_addr: dict[str, Any] | None = None,
    ) -> str:
        """Classify on internal CSV/SNMP signals alone when no external result exists."""
        mist_street = mist_addr.get("address", "")  # Mist street anchor.
        candidate = self._internal_candidate(csv_addr, snmp_loc, authoritative_addr)  # Authority > SNMP > CSV order.
        if not candidate:  # No internal signal produced any candidate address.
            return "NO_RESULT"  # Internal inconclusive and nothing external resolved.
        if self._has_suite_discrepancy(mist_street, candidate):  # Internal adds a missing suite.
            return "MISSING_SUITE"  # The common strip-mall case, caught without any external call.
        return "NO_RESULT"  # Internal signal exists but adds no suite -> still inconclusive.

    @staticmethod
    def _internal_candidate(
        csv_addr: dict[str, Any],
        snmp_loc: str | None,
        authoritative_addr: dict[str, Any] | None,
    ) -> str:
        """Pick the best internal candidate street (authority > SNMP > CSV), or ``''``."""
        authority_street = (authoritative_addr or {}).get("address", "")  # Business-authoritative hint (may be blank).
        if authority_street:  # Authority wins whenever it produced an address.
            return str(authority_street)  # Coerce so mypy sees a concrete str even when the dict is Any-typed.
        if snmp_loc:  # SNMP location fallback (may still be blank/None).
            return snmp_loc  # SNMP variable already normalized to a plain string upstream.
        return str(csv_addr.get("address", ""))  # Final fallback: the primary CSV row's street.

    def _classify_suite(self, mist_street: str, canonical: str) -> str:
        """Classify a same-street pair by comparing suite/unit specificity."""
        mist_suite = self._suite(mist_street)  # Mist's suite token (or "").
        cand_suite = self._suite(canonical)  # Candidate's suite token (or "").
        if cand_suite and not mist_suite:  # Candidate adds a suite Mist lacks.
            return "MISSING_SUITE"  # The common strip-mall case.
        if mist_suite and not cand_suite:  # Mist already carries a suite the candidate lacks.
            return "MIST_BETTER"  # Mist is the more specific source.
        return "CSV_BETTER"  # Both specify but differ -> candidate is the suggested correction.

    def _addresses_agree(self, mist_street: str, canonical: str) -> bool:
        """Return True when both refer to the same street AND carry the same suite."""
        same_suite = self._suite(mist_street) == self._suite(canonical)  # Compare suite tokens.
        return self._same_street(mist_street, canonical) and same_suite  # Agree only when both match.

    def _same_street(self, mist_street: str, candidate: str) -> bool:
        """Return True when the candidate covers the Mist house number and a street word.

        Robust to SNMP/geocoder strings that add a store-number prefix or drop the
        city/ZIP: anchors on the Mist house number plus at least one street-name word.
        A conflicting leading directional (Mist 'E Jefferson' vs web 'West Jefferson')
        is treated as a different street so a wrong-side address never reads as a match.
        """
        if self._house_number_mismatch(mist_street, candidate):  # Different building number -> different street.
            return False  # No further checks needed.
        if self._directionals_disagree(mist_street, candidate):  # Opposite side of the street.
            return False  # Wrong-side address must never read as a match.
        overlap = self._name_words(mist_street) & self._name_words(candidate)  # Shared street words.
        return bool(overlap)  # Same street when at least one street-name word matches.

    @staticmethod
    def _house_number_mismatch(mist_street: str, candidate: str) -> bool:
        """Return True when the Mist house number is present but absent from the candidate."""
        mist_number = AddressAuditEngine._house_number(mist_street)  # Mist street's leading house number.
        if not mist_number:  # No Mist house number to anchor on -> nothing to disagree about.
            return False  # Cannot be a mismatch when there is nothing to compare.
        return mist_number not in AddressAuditEngine._all_numbers(candidate)  # True when candidate lacks that number.

    @staticmethod
    def _directionals_disagree(mist_street: str, candidate: str) -> bool:
        """Return True when both streets carry leading directionals and they conflict (E vs W)."""
        mist_dir = AddressAuditEngine._leading_directional(mist_street)  # Directional right after Mist's number.
        cand_dir = AddressAuditEngine._leading_directional(candidate)  # Same for the candidate (city dirs ignored).
        if not (mist_dir and cand_dir):  # At least one side has no directional -> cannot disagree meaningfully.
            return False  # Absence is not conflict.
        return mist_dir != cand_dir  # Both present -> conflict when they differ.

    @staticmethod
    def _leading_directional(street: str) -> str:
        """Return the directional immediately after the house number, normalized, or ''.

        Only the leading directional (for example the ``E`` in ``1606 E Jefferson``) is
        considered, so a directional inside a later city name (``West Palm Beach``)
        never triggers a false street mismatch.
        """
        tokens = re.sub(r"[^A-Za-z0-9 ]", " ", street).split()  # Punctuation-free tokens.
        if not tokens:  # Empty street line.
            return ""  # No directional.
        index = 1 if tokens[0].isdigit() else 0  # Skip a leading house number.
        if index >= len(tokens):  # Nothing past the house number.
            return ""  # No directional.
        return _DIRECTIONALS.get(tokens[index].lower(), "")  # Normalized directional or ''.

    def _has_suite_discrepancy(self, base: str, candidate: str) -> bool:
        """Return True when ``candidate`` carries a suite the ``base`` address lacks."""
        return bool(self._suite(candidate)) and not self._suite(base)  # Candidate-only suite.

    def _name_words(self, text: str) -> set[str]:
        """Return the comparable street-name tokens (suite-stripped).

        Includes alphabetic words (``jefferson``) AND ordinal/alphanumeric street
        names (``107th``, ``a1a``) so a numeric-named street still matches when
        Google spells out ``NW``/``Avenue``. The pure-digit house number is
        excluded so two different streets at the same number never match on it.
        """
        without_suite = re.sub(_SUITE_PATTERN, " ", text.lower())  # Drop the suite token.
        normalized = self._normalize(without_suite)  # Lowercase, de-punctuate, collapse.
        return {token for token in normalized.split() if self._is_name_token(token)}  # Keep only name-shaped tokens.

    @staticmethod
    def _is_name_token(token: str) -> bool:
        """Return True for a street-name token: alphabetic word OR alnum ordinal (``107th``)."""
        if token.isalpha() and len(token) >= 2:  # Street-name words (military, jefferson).
            return True  # Keep the plain alphabetic word.
        return AddressAuditEngine._is_alnum_ordinal(token)  # Fall through to the ordinal/alnum detector.

    @staticmethod
    def _is_alnum_ordinal(token: str) -> bool:
        """Return True when ``token`` mixes letters and digits (``107th``, ``a1a``)."""
        has_digit = any(ch.isdigit() for ch in token)  # At least one numeric character present.
        has_alpha = any(ch.isalpha() for ch in token)  # At least one alphabetic character present.
        return has_digit and has_alpha  # Both signals -> a numeric-named street token.

    @staticmethod
    def _house_number(text: str) -> str:
        """Return the first numeric token (the house number) of a street line, or ''."""
        for token in re.sub(r"[^0-9 ]", " ", text).split():  # Walk numeric tokens left-to-right.
            return token  # The first number is the house number.
        return ""  # No numeric token present.

    @staticmethod
    def _all_numbers(text: str) -> set[str]:
        """Return every numeric token in a string (house number, store number, ZIP...)."""
        return set(re.sub(r"[^0-9 ]", " ", text).split())  # All digit runs as strings.

    @staticmethod
    def _suite(text: str) -> str:
        """Extract a normalized suite/unit identifier from an address, or ''."""
        match = re.search(_SUITE_PATTERN, text.lower())  # Find the first suite token.
        if not match:  # No suite token present.
            return ""  # Signal absence.
        return (match.group(1) or match.group(2) or "").strip()  # Unit id from whichever alt matched.

    @staticmethod
    def _normalize(text: str) -> str:
        """Lowercase, drop punctuation, and collapse whitespace for comparison."""
        cleaned = re.sub(r"[^a-z0-9 ]", " ", text.lower())  # Remove punctuation.
        return " ".join(cleaned.split())  # Collapse whitespace.

    @staticmethod
    def _source_label(resolver_result: Any) -> str:
        """Map a resolver source code to a human-readable Source-column label."""
        labels = {  # Source-code -> display label.
            "internal": "Internal",  # Tier 1 internal comparison.
            "nominatim": "Nominatim",  # Tier 2 OSM validation.
            "mist_ui": "Google (Mist UI)",  # Tier 3: Google Places autocomplete via the Mist portal address box.
            "cache": "Cache",  # Served from the SQLite cache.
        }
        if resolver_result is None or resolver_result.canonical_address is None:  # No suggestion.
            return "-"  # Placeholder when nothing was resolved.
        base = labels.get(resolver_result.source, "-")  # Tier label for the resolved source.
        if resolver_result.source == "internal" and getattr(resolver_result, "street_validated", False):  # Both tiers.
            return "Internal+OSM"  # Internal suite, street externally confirmed by OpenStreetMap.
        return base  # Mapped label or placeholder.

    def _finish(self, results: list[AuditResult], apisession: Any, counters: AuditCounters) -> None:
        """Save the report (operator's choice), then optionally write corrections back to Mist."""
        action = self._renderer.prompt_post_table(counters)  # The public summary needs no private rows.
        if action != "save":  # Operator quit without saving.
            InputUtils.show_operator("No file saved. Exiting address audit.")  # Confirm a read-only exit.
            return  # No write-back when nothing was saved.
        path = self._reporter.save(results)  # Write the timestamped comparison CSV.
        InputUtils.show_operator("Saved to %s", path)  # Identify the generated report.
        self._offer_write_back(results, apisession)  # Offer to push corrections to Mist.

    def _offer_write_back(self, results: list[AuditResult], apisession: Any) -> None:
        """Gate, then run, the optional per-site address write-back to Mist."""
        corrector = self._make_corrector(apisession)  # Build the write-back collaborator.
        targets = corrector.correctable(results)  # Rows with a pushable correction.
        if not targets:  # Nothing to correct.
            logger.debug("No correctable rows; skipping write-back offer")  # Trace the no-op.
            return  # Audit ends here.
        logger.info("Offering a separate correction review.")  # Saving an audit is not approval.
        prompt = f"\nPush corrected addresses back to Mist for up to {len(targets)} site(s)? [y/N]: "  # Scope only.
        choice = InputUtils.safe_input(prompt, context="address_audit_writeback_gate").strip().lower()  # Default no.
        logger.debug("Correction review requested: %s.", choice in ("y", "yes"))  # Omit the answer text.
        if choice not in ("y", "yes"):  # Operator declined the whole batch.
            InputUtils.show_operator("Skipped write-back. No Mist changes made.")  # Confirm no writes.
            return  # Audit ends here.
        try:
            outcomes = corrector.review_and_apply(results)  # Require a visible review before each decision.
        except EOFError:  # A redirected terminal cannot display private corrections.
            InputUtils.show_operator(
                "Address corrections stopped. Use an interactive terminal for review."
            )  # No retry.
            return  # Keep the comparison report and stop before any further action.
        self._maybe_save_corrections(outcomes)  # Offer the before/after report.

    def _maybe_save_corrections(self, outcomes: list[Any]) -> None:
        """Offer to save a before/after report of the reviewed sites."""
        if not outcomes:  # No sites were reviewed.
            return  # Nothing to report.
        logger.info("Requesting permission to save the correction report.")  # This CSV contains both addresses.
        prompt = "\nSave a before/after correction report to data/? [y/N]: "  # Treat an empty answer as refusal.
        choice = InputUtils.safe_input(prompt, context="address_audit_writeback_report").strip().lower()  # Opt-in.
        logger.debug("Correction report requested: %s.", choice in ("y", "yes"))  # Record only the decision.
        if choice not in ("y", "yes"):  # Operator declined the report.
            InputUtils.show_operator("No correction report saved.")  # Confirm the skip.
            return  # Done.
        path = self._reporter.save_corrections(outcomes)  # Write the before/after CSV.
        InputUtils.show_operator("Saved correction report to %s", path)  # Identify the second report.

    @staticmethod
    def _make_corrector(apisession: Any) -> AddressCorrector:
        """Construct the write-back collaborator (separated for test injection)."""
        return AddressCorrector(apisession)  # Real Mist-backed corrector.

    def _progress(self, items: list[Any], total: int) -> Any:
        """Wrap an iterable in a tqdm progress bar when interactive and available."""
        if tqdm is None or not sys.stdout.isatty():  # No tqdm or non-interactive stdout.
            return items  # Plain iteration (no bar).
        return tqdm(items, total=total, desc="Geocoding sites", unit="site")  # Progress bar.

    @staticmethod
    def _csv_to_dict(row: AddressRow) -> dict[str, Any]:
        """Convert a CSV ``AddressRow`` into the resolver's address-dict shape."""
        return {  # Normalized address dict.
            "address": row.address,  # Street.
            "city": row.city,  # City.
            "state": row.state,  # State.
            "zip": row.zip_code,  # ZIP.
        }

    @staticmethod
    def _csv_text(row: AddressRow) -> str:
        """Join a CSV row's address parts into a single fuzzy-match query string."""
        parts = [row.address, row.city, row.state]  # Address components for fuzzy matching.
        return " ".join(part for part in parts if part).strip()  # Skip blanks. Trim.

    @staticmethod
    def _format_address(address: dict[str, Any]) -> str:
        """Join an address dict into a single comparable line."""
        parts = [  # Ordered components.
            address.get("address", ""),  # Street.
            address.get("city", ""),  # City.
            address.get("state", ""),  # State.
            str(address.get("zip", "")),  # ZIP.
        ]
        return " ".join(part for part in parts if part).strip()  # Skip blanks. Trim.
