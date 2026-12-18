"""Discovery records and the state of one MSP organization page walk."""

from dataclasses import dataclass, field  # Keep response records and bounded paging state

NOT_PROVEN_LIMITS: tuple[str, ...] = (
    "pagination completeness",
    "consistent snapshot",
    "write authorization",
    "source and destination membership",
)  # Claims that the list responses cannot prove


@dataclass(frozen=True)
class MspOrgRecord:
    """One organization that the response listed, with its metadata as the response reported it."""

    org_id: str  # Unique identifier of the organization
    name: str  # Display name of the organization
    msp_id_reported: bool  # True only when the response named an MSP owner and the owner matched the request
    orggroup_ids: tuple[str, ...] | None  # Group IDs from the response, or None when the response omitted them


@dataclass(frozen=True)
class MspOrgDiscoveryResult:
    """Organizations from validated pages, plus the claims that the responses cannot prove."""

    msp_id: str  # MSP ID that the request used
    orgs: tuple[MspOrgRecord, ...]  # Organizations in response order, possibly empty
    not_proven: tuple[str, ...] = NOT_PROVEN_LIMITS  # Limits that the caller must not treat as proven


@dataclass
class MspPagingState:
    """Track one page walk without retaining a session or an SDK response."""

    msp_id: str  # Restrict each continuation to the selected MSP
    page_number: int = 1  # Require the first page and each subsequent page in order
    frame: tuple[int, int] | None = None  # Keep the first page's limit and total
    count: int = 0  # Count validated records across all pages
    seen_targets: set[str] = field(default_factory=set, repr=False)  # Reject a repeated continuation
