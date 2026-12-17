"""Resolve and validate the organization selection for one license history export."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)  # Module logger for selection decisions.

SUPPORTED_FORMATS: tuple[str, ...] = ("json", "yaml", "csv")  # Formats the writers can render.


class LicenseHistoryError(Exception):
    """Carry an operator-safe message and the HTTP status for a rejected request."""

    def __init__(self, message: str, status: int) -> None:
        """Keep the generic message and its status without exception text."""
        super().__init__(message)  # Store the message on the base exception.
        self.message = message  # Expose the operator text to the CLI and the portal.
        self.status = status  # Carry the HTTP status the portal returns.


@dataclass(frozen=True, slots=True)
class ResolvedSelection:
    """Hold the organizations that the export may read, in discovery order."""

    mode: str  # "all" when the operator gave no selection, otherwise "selected".
    organizations: list[dict[str, str]]  # Choices that the collector may read.
    requested_count: int  # Number of organizations that the request named or implied.


class OrganizationSelector:
    """Validate a selection before discovery and against discovery after it."""

    @staticmethod
    def validate_request(requested_ids: Any) -> None:
        """Reject a malformed selection before any Mist request starts."""
        logger.info("Validating the organization selection shape before discovery.")  # Log before the check.
        if requested_ids is None:  # No selection means every discovered organization.
            logger.debug("No organization selection was given, so every organization is selected.")
            return
        if not isinstance(requested_ids, list):  # The selection must be a list when present.
            raise LicenseHistoryError("Organization IDs must be a list.", 400)
        if not requested_ids:  # An explicit empty list must never widen to all organizations.
            raise LicenseHistoryError("Select at least one organization.", 400)
        if any(not isinstance(org_id, str) or not org_id.strip() for org_id in requested_ids):  # Reject bad IDs.
            raise LicenseHistoryError("Organization IDs must be non-empty strings.", 400)
        if len(set(requested_ids)) != len(requested_ids):  # Duplicates would hide a count error.
            raise LicenseHistoryError("The organization list contains duplicate IDs.", 400)
        logger.debug("The organization selection has %d IDs.", len(requested_ids))  # Log the valid count.

    @staticmethod
    def resolve(discovered: list[dict[str, str]], requested_ids: Any) -> ResolvedSelection:
        """Return the organizations that the export may read after discovery."""
        logger.info("Resolving the selection against %d discovered organizations.", len(discovered))  # Log before.
        if not discovered:  # Nothing is accessible, so no export can start.
            raise LicenseHistoryError("No accessible organization was found for this session.", 404)
        if requested_ids is None:  # Default selection: every discovered organization.
            logger.debug("Resolved the default selection to %d organizations.", len(discovered))
            return ResolvedSelection("all", list(discovered), len(discovered))
        allowed_ids = {choice["org_id"] for choice in discovered}  # Only discovery grants access.
        if any(org_id not in allowed_ids for org_id in requested_ids):  # Refuse any unknown organization.
            raise LicenseHistoryError("The session cannot access one selected organization.", 403)
        wanted = set(requested_ids)  # Fast membership test for the discovery order below.
        selected = [choice for choice in discovered if choice["org_id"] in wanted]  # Keep discovery order.
        logger.debug("Resolved the explicit selection to %d organizations.", len(selected))
        return ResolvedSelection("selected", selected, len(requested_ids))

    @staticmethod
    def resolve_formats(requested_formats: Any) -> list[str]:
        """Return the requested output formats, or every format when none is given."""
        logger.info("Resolving the requested output formats.")  # Log before the format check.
        if requested_formats is None:  # Default: write all three formats from one snapshot.
            return list(SUPPORTED_FORMATS)
        if not isinstance(requested_formats, list) or not requested_formats:  # An empty list is refused.
            raise LicenseHistoryError("Select at least one output format.", 400)
        unknown = [name for name in requested_formats if name not in SUPPORTED_FORMATS]  # Find bad names.
        if unknown:  # Refuse names outside the three supported formats.
            raise LicenseHistoryError("Output formats must be json, yaml, or csv.", 400)
        ordered = list(dict.fromkeys(requested_formats))  # Remove repeats while keeping the order.
        logger.debug("Resolved %d output formats.", len(ordered))  # Log the final count.
        return ordered
