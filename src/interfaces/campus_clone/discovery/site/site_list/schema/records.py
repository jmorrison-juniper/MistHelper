"""Validated shapes of one site page, one site record, and one complete site list result."""

from dataclasses import dataclass

NOT_PROVEN_LIMITS: tuple[str, ...] = (
    "consistent snapshot",
    "write authorization",
    "site-level permission",
)  # Claims that a list of candidate sites cannot prove


@dataclass(frozen=True)
class PageMetadata:
    """Paging values that one response reported in its headers."""

    total: int  # Total number of sites that Mist reported for the organization
    limit: int  # Page size that Mist applied to this response
    page: int  # Page number that Mist returned for this response


@dataclass(frozen=True)
class SiteRecord:
    """One site that the response listed, with its identifiers and optional name."""

    site_id: str  # Unique identifier of the site
    org_id: str  # Organization identifier that the site entry reported, equal to the requested organization
    name: str | None  # Display name of the site, or None when the response omitted it


@dataclass(frozen=True)
class PageResult:
    """One validated page with its paging metadata."""

    metadata: PageMetadata  # Paging values from this page's headers
    records: tuple[SiteRecord, ...]  # Sites from this page in response order


@dataclass(frozen=True)
class SiteDiscoveryResult:
    """Candidate sites from validated pages, plus the claims that the pages cannot prove."""

    org_id: str  # Organization that the request used
    total: int  # Total site count that every page agreed on
    page_count: int  # Number of pages that were read
    sites: tuple[SiteRecord, ...]  # Sites in page order, with each site ID unique
    not_proven: tuple[str, ...] = NOT_PROVEN_LIMITS  # Limits that the caller must not treat as proven
