"""Immutable records for the campus clone selection step. The records hold IDs and names, never secrets."""

from __future__ import annotations

from dataclasses import dataclass, field  # Build immutable records and hide the session from output
from enum import Enum  # Name each final status of one selection run

UNAVAILABLE_NOTICE: tuple[str, ...] = (
    "Cloning is not available in this increment.",  # The clone step is not built yet
    "The full clone plan is not available in this increment.",  # The plan step is not built yet
    "Scope selection alone does not select devices.",  # A separate device selection is necessary
    "Scope selection alone does not select components.",  # A separate component selection is necessary
    "Component choices do not establish clone support or resolve dependencies.",
    "Confirmation is not available in this increment.",  # No confirmation step exists yet
    "Writes are not available in this increment.",  # No write path exists in this package
    "This selection does not authorize any write.",  # Operators must not read a selection as write approval
)  # Features that this increment reports as unavailable
UNVERIFIED_NOTICE: tuple[str, ...] = (
    "Operator identity is unverified. The caller supplied it.",  # Nothing checks this name against a directory
    "Mist session authentication is unverified. This package checks only that a session object exists.",
)  # Lines that state which caller-supplied inputs are not checked
UNVERIFIED_CLAIMS: tuple[str, ...] = ("operator identity", "Mist session authentication")  # Same claims, as labels
NOT_PROVEN_LIMITS: tuple[str, ...] = (
    "inventory completeness",
    "MSP organization membership",
    "write authorization",
    "source and destination permission",
)  # Claims that a selection from read-only lists cannot prove


class SelectionStatus(Enum):
    """Final status of one selection run."""

    SELECTED = "selected"  # The operator chose four distinct scopes
    CANCELLED = "cancelled"  # The operator stopped, or the input ended, before a choice set completed
    FAILED = "failed"  # Validation or a read failed, so no selection was made


@dataclass(frozen=True)
class OperatorContext:
    """Caller-supplied context for one operator. This package does not verify the identity or the session."""

    operator_identity: str  # Name the caller supplied for the operator, unverified, shown in the summary
    mist_session: object = field(repr=False)  # Session object the caller supplied, hidden from repr and logs


@dataclass(frozen=True)
class ScopeChoice:
    """One MSP, organization, or site that the operator can select, with its ID and name."""

    scope_id: str  # Mist UUID of the scope
    name: str  # Display name of the scope, required and printable


@dataclass(frozen=True)
class CloneSelection:
    """Four distinct scopes that the operator selected for a future clone step."""

    msp: ScopeChoice  # MSP that owns both organizations
    source_org: ScopeChoice  # Production organization to read from later
    source_site: ScopeChoice  # Production site inside the source organization
    destination_org: ScopeChoice  # Lab organization to write to later
    destination_site: ScopeChoice  # Lab site inside the destination organization


@dataclass(frozen=True)
class SelectionOutcome:
    """Result of one selection run. Its write flag is always False."""

    status: SelectionStatus  # Final status of the run
    reason: str  # Operator-safe sentence that explains the status
    selection: CloneSelection | None = None  # Chosen scopes, present only when the status is SELECTED
    selected_devices: tuple[str, ...] = ()  # Candidate IDs selected after the scope checks
    selected_components: tuple[str, ...] = ()  # Requested categories do not establish clone support
    unavailable: tuple[str, ...] = UNAVAILABLE_NOTICE  # Features that this increment does not provide
    unverified: tuple[str, ...] = UNVERIFIED_CLAIMS  # Caller-supplied inputs that this increment does not verify
    not_proven: tuple[str, ...] = NOT_PROVEN_LIMITS  # Claims that the caller must not treat as proven

    @property
    def write_authorized(self) -> bool:
        """Return False for every outcome. This increment never authorizes a write."""
        return False  # Fixed value, because no write path exists in this package
