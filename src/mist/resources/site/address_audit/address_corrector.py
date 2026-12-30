"""Optional site-address write-back for the address-audit feature (1003-site-address-audit).

``AddressCorrector`` is the WRITE surface of menu 195. After the read-only audit
saves its comparison report, the operator may opt in to push corrected addresses
back to their Mist sites. Every push is gated twice: a single opt-in for the whole
batch, then a per-site ``[y/N]`` confirmation showing the BEFORE (current Mist
address) and AFTER (suggested correction) side by side. Nothing is written without
that per-site yes.

Write mechanics (safe, minimal): a Mist site stores its address as a single
formatted string in the ``address`` field (for example ``"940 James Bowie Dr, New Boston,
TX 75570, USA"``) alongside ``latlng``, ``country_code``, ``timezone``, and the
various template IDs. To change only the address without disturbing anything else,
we fetch the full current site record, replace ``address``, and PUT the whole
record back. Every Mist call is fail-soft: a permission error (read-only token) or
any API failure is recorded as a failed outcome and never aborts the loop.
"""

from __future__ import annotations  # PEP 604 union syntax on Python 3.13.

import logging  # Action logging before/after every operation (project NON-NEGOTIABLE).
from typing import Any  # Loose typing for the Mist API session/records.

import mistapi  # Mist API SDK (sole Mist interface. Hard dependency of MistHelper).

from src.foundation.support.utils.input_utils import InputUtils  # EOF-safe operator prompts.
from src.mist.resources.site.address_audit.models import AuditResult, CorrectionOutcome  # Shared dataclasses.

# Issue states whose suggested address represents a correction worth pushing.
_CORRECTABLE = frozenset(  # Exclude duplicates and conflicts from the correction review.
    {"MISSING_SUITE", "MISSING_NUMBER", "WRONG_STREET", "CSV_BETTER", "AMBIGUOUS"}
)
_YES = ("y", "yes")  # Accepted affirmative responses (case-insensitive).

logger = logging.getLogger(__name__)  # Name the logger for this module so a reader can filter by source.


class AddressCorrector:
    """Review and push corrected site addresses back to Mist (per-site confirmed)."""

    def __init__(self, apisession: Any) -> None:
        """Store the authenticated Mist API session used for read + write calls."""
        self._api = apisession  # Mist session (its token's role governs write success).

    def correctable(self, results: list[AuditResult]) -> list[AuditResult]:
        """Return the rows whose suggestion is a real, pushable correction."""
        targets: list[AuditResult] = []  # Accumulate correctable rows.
        for result in results:  # Walk every audited row.
            if self._is_correctable(result):  # Has a site, a suggestion, and a correctable state.
                targets.append(result)  # Keep it for review.
        logger.debug("Identified %d correctable row(s) of %d", len(targets), len(results))  # Trace count.
        return targets  # One AuditResult per pushable correction.

    @staticmethod
    def _is_correctable(result: AuditResult) -> bool:
        """Return True when a row has a site, a suggestion, and a correctable state that differs."""
        suggestion = (result.suggested_address or "").strip()  # Suggested correction (may be empty).
        current = (result.matched_site.mist_address.get("address") or "").strip()  # Current Mist address.
        if not result.matched_site.site_id or not suggestion:  # Need a target site and a suggestion.
            return False  # Not pushable.
        if result.issue_type not in _CORRECTABLE:  # State does not call for a correction.
            return False  # Skip matches / Mist-better / no-result.
        return suggestion.lower() != current.lower()  # Only when the suggestion actually differs.

    def review_and_apply(self, results: list[AuditResult]) -> list[CorrectionOutcome]:
        """Per-site BEFORE/AFTER + ``[y/N]``. Push the accepted ones. Return all outcomes."""
        targets = self.correctable(results)  # Rows eligible for write-back.
        if not targets:  # Nothing to push.
            InputUtils.show_operator("No addresses need a correction.")  # Explain why no prompt follows.
            return []  # Empty outcome list.
        logger.info("Reviewing %d correctable address(es) for write-back", len(targets))  # Action-log start.
        self._print_intro(len(targets))  # Warn that this writes to Mist.
        outcomes = [self._review_one(result) for result in targets]  # Review/push each row.
        self._print_summary(outcomes)  # Show pushed/skipped/failed tally.
        logger.debug("Reviewed %d correction decisions.", len(outcomes))  # Omit the site list.
        return outcomes  # Outcomes drive the optional before/after report.

    def _review_one(self, result: AuditResult) -> CorrectionOutcome:
        """Show one site's BEFORE/AFTER, prompt, and push when the operator accepts."""
        site = result.matched_site  # Match outcome (site id + current address).
        before = (site.mist_address.get("address") or "").strip()  # Current Mist address string.
        after = result.suggested_address.strip()  # Corrected address to write.
        self._show(site.site_name or "-", before, after)  # Side-by-side display.
        logger.info("Requesting a decision for the displayed correction.")  # Never repeat the private review.
        prompt = "Push this corrected address to Mist? [y/N]: "  # The default must leave the site unchanged.
        choice = InputUtils.safe_input(prompt, context="address_writeback")  # Ask after the visible review.
        approved = choice.strip().lower() in _YES  # Reject a blank or unrecognized answer.
        logger.debug("Operator approved the correction: %s.", approved)  # Omit the answer and site identifier.
        if not approved:  # Retain the private fields only in the operator report.
            return CorrectionOutcome(site.site_name or "-", site.site_id or "", before, after, "skipped")  # No update.
        return self._push(site.site_name or "-", site.site_id or "", before, after)  # Accepted -> push.

    def _push(self, name: str, site_id: str, before: str, after: str) -> CorrectionOutcome:
        """Write the corrected address to one Mist site. Never raises."""
        logger.info("Checking an approved address correction.")  # Keep the review out of diagnostics.
        try:
            ok = self._update_site_address(site_id, before, after)  # Bind the update to the private review.
        except Exception as exc:  # one failed write must not abort the batch.
            reason = self._failure_reason(exc)  # An SDK exception can contain private request data.
            logger.error("Address correction failed with %s.", reason)  # Record only the safe description.
            InputUtils.show_operator("  FAILED: %s", reason)  # Use the same description on the terminal.
            return CorrectionOutcome(name, site_id, before, after, "failed", reason)  # Protect the CSV error field.
        if ok is None:  # Distinguish a failed precondition from a rejected update.
            notice = "  FAILED: Cannot verify the reviewed site and address. Repeat the audit."  # Require a new review.
            InputUtils.show_operator(notice)  # A failed read is not a rejected write.
            return CorrectionOutcome(name, site_id, before, after, "failed", "site review not verified")  # No attempt.
        if ok:  # Mist accepted the update.
            InputUtils.show_operator("  PUSHED.")  # Confirm this site before the next review.
            return CorrectionOutcome(name, site_id, before, after, "pushed")  # Record only accepted requests.
        notice = "  FAILED: Mist rejected the update (check token permissions)."  # Preserve the diagnostic contract.
        logger.warning(notice)  # Record the rejection without the site address.
        InputUtils.show_operator(notice, private=True)  # Show the rejection on the review terminal.
        return CorrectionOutcome(name, site_id, before, after, "failed", "update rejected")  # Omit the response.

    @staticmethod
    def _failure_reason(exc: Exception) -> str:
        """Identify an HTTP error without parsing or storing the exception message."""
        response = getattr(exc, "response", None)  # A transport error can have no response.
        status = getattr(response, "status_code", None)  # Error responses may evaluate to false.
        if isinstance(status, int) and 400 <= status <= 599:  # Accept only structured error codes.
            return f"HTTP {int(status)}"  # Keep client and server failures distinct.
        return type(exc).__name__  # Never use the request URL or body as a failure reason.

    def _update_site_address(self, site_id: str, before: str, address: str) -> bool | None:
        """Return None without submission if the fresh site does not match the approved review."""
        logger.info("Reading the current site before the address update.")  # Approval applies to one snapshot.
        current = mistapi.api.v1.sites.sites.getSiteInfo(self._api, site_id)  # Full current site record.
        status = getattr(current, "status_code", None)  # A missing status cannot verify a site.
        logger.debug("Site read returned HTTP 200: %s.", status == 200)  # Do not log the site record.
        site = getattr(current, "data", None)  # A refused read can still contain plausible data.
        if status != 200 or not isinstance(site, dict) or not site_id or site.get("id") != site_id:  # Check scope.
            logger.warning("The site read did not verify the reviewed site. No update sent.")  # Explain refusal.
            return None  # Distinguish no attempt from an update rejection.
        actual = site.get("address")  # Review values omit surrounding spaces.
        if not isinstance(actual, str) or actual.strip() != before:  # Reject stale approvals.
            logger.warning("The current address does not match the review. No update sent.")  # Omit both values.
            return None  # The operator must review the new address.
        logger.info("Sending the verified address correction.")  # Only a current approval permits this request.
        payload = site | {"address": address}  # Preserve unrelated fields without changing the SDK record.
        updated = mistapi.api.v1.sites.sites.updateSiteInfo(self._api, site_id, payload)  # Use the verified site.
        success = updated.status_code in (200, 201)  # 2xx => Mist accepted the change.
        logger.debug("Mist accepted the address update: %s.", success)  # Never log the response body.
        return success  # True only on a 2xx response.

    @staticmethod
    def _print_intro(count: int) -> None:
        """Print a clear banner before any Mist write occurs."""
        InputUtils.show_operator("\nAddress corrections: %d site(s) to review.", count)  # Give the operator scope.
        InputUtils.show_operator("Warning: Each yes changes a Mist site. The default answer is No.\n")  # Warn first.

    @staticmethod
    def _show(name: str, before: str, after: str) -> None:
        """Display one site's current vs corrected address side by side."""
        review = "Site: %s\n  BEFORE: %s\n  AFTER:  %s"  # Display the complete comparison before approval.
        if not InputUtils.show_operator(review, name, before or "(empty)", after, private=True):  # Require visibility.
            logger.error("A site correction requires an interactive terminal.")  # Do not accept a blind decision.
            raise EOFError("The address review needs an interactive terminal.")  # Use the portal refusal path.

    @staticmethod
    def _print_summary(outcomes: list[CorrectionOutcome]) -> None:
        """Print a pushed/skipped/failed tally after the review loop."""
        pushed = sum(1 for o in outcomes if o.action == "pushed")  # Successful writes.
        skipped = sum(1 for o in outcomes if o.action == "skipped")  # Operator declines.
        failed = sum(1 for o in outcomes if o.action == "failed")  # API failures.
        InputUtils.show_operator(  # Display totals without the site values.
            "\nWrite-back complete: %d pushed, %d skipped, %d failed.", pushed, skipped, failed
        )
