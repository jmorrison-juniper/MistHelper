"""Immutable records that one MSP organization discovery returns."""

from dataclasses import dataclass  # Build immutable discovery records

NOT_PROVEN_LIMITS: tuple[str, ...] = (
    "pagination completeness",
    "consistent snapshot",
    "write authorization",
    "source and destination membership",
)  # Claims that one list response cannot prove


@dataclass(frozen=True)
class MspOrgRecord:
    """One organization that the response listed, with its metadata as the response reported it."""

    org_id: str  # Unique identifier of the organization
    name: str  # Display name of the organization
    msp_id_reported: bool  # True only when the response named an MSP owner and the owner matched the request
    orggroup_ids: tuple[str, ...] | None  # Group IDs from the response, or None when the response omitted them


@dataclass(frozen=True)
class MspOrgDiscoveryResult:
    """Organizations from one validated response, plus the claims that the response cannot prove."""

    msp_id: str  # MSP ID that the request used
    orgs: tuple[MspOrgRecord, ...]  # Organizations in response order, possibly empty
    not_proven: tuple[str, ...] = NOT_PROVEN_LIMITS  # Limits that the caller must not treat as proven
