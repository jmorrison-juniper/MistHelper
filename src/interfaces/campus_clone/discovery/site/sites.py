"""Discover the sites of one organization with bounded, read-only, page-by-page requests.

The module calls only the Mist SDK read function `listOrgSites`, which sends GET
/api/v1/orgs/{org_id}/sites with the `limit` and `page` query parameters. It never calls a write
function, and it never follows a `next` link that the server supplies. It requests only the page
numbers that the paging headers imply.

The paging headers `X-Page-Total`, `X-Page-Limit`, and `X-Page-Page` must be present and must hold
plain decimal digits. Each page must match the requested page number and page size. Each page must
hold exactly the number of entries that the headers imply. Each entry must carry a site ID and an
organization ID that matches the requested organization. A missing, malformed, inconsistent, or
excess value raises `SiteDiscoveryError`. The module never truncates a result.

A successful result proves only that the listed pages were read with HTTP 200 and that their
headers agreed. It does not prove a consistent snapshot, write authorization, or site-level
permission. The result lists those limits in `not_proven`.
"""

from __future__ import annotations

import logging  # Record each discovery step for operators
import re  # Check identifier and header formats before any value is used
from collections.abc import Mapping  # Read headers and entries without trusting their exact type
from dataclasses import dataclass  # Build immutable discovery records
from typing import Protocol  # Describe the injectable read function

import requests  # Transport error types that the Mist SDK raises when a request fails
from mistapi import APISession  # Session type that the Mist SDK read function accepts
from mistapi.api.v1.orgs import sites as org_sites_api  # Mist SDK module that holds the read-only listOrgSites call

LOGGER = logging.getLogger(__name__)  # Module logger for discovery progress
HTTP_OK = 200  # The only HTTP status that carries a valid site page
HTTP_AUTH_FAILURES = frozenset({401, 403})  # Statuses that mean the token lacks the right to list sites
UUID_PATTERN = re.compile(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")  # Mist ID format: 8-4-4-4-12 hex
DIGITS_PATTERN = re.compile(r"[0-9]{1,9}")  # Paging headers hold plain decimal digits and nothing else
MAX_PAGE_SIZE = 1000  # Largest page size that Mist accepts for one request
MAX_PAGES = 100  # Hard ceiling on the number of pages that one discovery may read
MAX_RECORDS = 10000  # Hard ceiling on the number of sites that one discovery may accept
NOT_PROVEN_LIMITS: tuple[str, ...] = (
    "consistent snapshot",
    "write authorization",
    "site-level permission",
)  # Claims that a list of candidate sites cannot prove


class SiteDiscoveryError(ValueError):
    """Report the first invalid input, failed request, or inconsistent response."""


class SiteListFunction(Protocol):
    """Read function with the same arguments as the Mist SDK listOrgSites call."""

    def __call__(
        self,
        mist_session: APISession,
        org_id: str,
        limit: int | None = None,
        page: int | None = None,
    ) -> object:
        """Return the raw SDK response for one page of the organization site list."""


class FieldRules:
    """Check one value from the request or the response. Each check raises SiteDiscoveryError."""

    @staticmethod
    def require_uuid(field_name: str, value: object) -> str:
        """Return the value when it is a UUID string. Field names are safe to show to operators."""
        if not isinstance(value, str):  # Reject every value that is not text, including a missing value
            raise SiteDiscoveryError(f"{field_name} must be a string")
        if UUID_PATTERN.fullmatch(value) is None:  # Reject text that is not a UUID
            raise SiteDiscoveryError(f"{field_name} must be a UUID")
        return value

    @staticmethod
    def optional_text(field_name: str, value: object) -> str | None:
        """Return None for a missing name, or the name when it is printable text."""
        if value is None:  # A site name is optional, so a missing name stays None
            return None
        if not isinstance(value, str) or not value.isprintable():  # Reject a name that is not printable text
            raise SiteDiscoveryError(f"{field_name} must be printable text when present")
        return value


@dataclass(frozen=True)
class DiscoveryBounds:
    """Explicit limits for one discovery. Each value must stay inside a fixed ceiling."""

    page_size: int = 100  # Records requested per page
    max_pages: int = 20  # Pages that one discovery may read before it rejects the result
    max_records: int = 2000  # Sites that one discovery may accept before it rejects the result

    def __post_init__(self) -> None:
        """Reject a bound that is not an integer or that falls outside its ceiling."""
        self._require_range("page_size", self.page_size, MAX_PAGE_SIZE)  # Page size needs 1 to the page ceiling
        self._require_range("max_pages", self.max_pages, MAX_PAGES)  # Page count needs 1 to the page ceiling
        self._require_range("max_records", self.max_records, MAX_RECORDS)  # Record count needs 1 to the record ceiling

    @staticmethod
    def _require_range(field_name: str, value: object, ceiling: int) -> None:
        """Require an integer from 1 through the ceiling. Booleans are not integers here."""
        if isinstance(value, bool) or not isinstance(value, int):  # bool is an int subclass, so reject it first
            raise SiteDiscoveryError(f"{field_name} must be an integer")
        if value < 1 or value > ceiling:  # Keep the value inside the fixed range
            raise SiteDiscoveryError(f"{field_name} must be from 1 through {ceiling}")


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


def expected_records_on_page(total: int, page_size: int, page_number: int) -> int:
    """Return the entry count that one page must hold for the reported total."""
    first_index = (page_number - 1) * page_size  # Zero-based index of the first site on this page
    return max(0, min(page_size, total - first_index))  # Full pages hold page_size, the last page holds the rest


def page_count_for_total(total: int, page_size: int) -> int:
    """Return the number of pages that the total needs. An empty organization still has one page."""
    needed_pages = (total + page_size - 1) // page_size  # Ceiling division for the page count
    return max(1, needed_pages)  # Page 1 always exists, so the first request always has a target


class HeaderRules:
    """Read the three paging headers. Each header must be present and hold plain decimal digits."""

    PAGE_TOTAL = "X-Page-Total"  # Header that names the total number of sites
    PAGE_LIMIT = "X-Page-Limit"  # Header that names the page size that Mist applied
    PAGE_NUMBER = "X-Page-Page"  # Header that names the page that Mist returned

    @staticmethod
    def read_metadata(response: object) -> PageMetadata:
        """Return the paging values. Raise SiteDiscoveryError when a header is absent or malformed."""
        headers = getattr(response, "headers", None)  # Read the headers that the SDK recorded
        if not isinstance(headers, Mapping):  # Without headers, the paging evidence is missing
            raise SiteDiscoveryError("response has no paging headers")
        total = HeaderRules._read_number(headers, HeaderRules.PAGE_TOTAL)  # Read the total site count
        limit = HeaderRules._read_number(headers, HeaderRules.PAGE_LIMIT)  # Read the page size that Mist applied
        page = HeaderRules._read_number(headers, HeaderRules.PAGE_NUMBER)  # Read the page number that Mist returned
        return PageMetadata(total=total, limit=limit, page=page)  # Return the checked paging values

    @staticmethod
    def _read_number(headers: Mapping[str, str], header_name: str) -> int:
        """Return one header as an integer. Reject an absent header and any text that is not digits."""
        value = headers.get(header_name)  # Read the raw header text, or None when the header is absent
        if value is None:  # An absent header means that the paging evidence is incomplete
            raise SiteDiscoveryError(f"paging header {header_name} is absent")
        if not isinstance(value, str) or DIGITS_PATTERN.fullmatch(value) is None:  # Reject signs, spaces, and text
            raise SiteDiscoveryError(f"paging header {header_name} is malformed")
        return int(value)  # Convert the checked digits to an integer


class SiteResponseValidator:
    """Validate one SDK page response and convert each site entry into a record."""

    def validate_page(self, response: object, org_id: str, page_number: int, page_size: int) -> PageResult:
        """Return the validated page. Raise SiteDiscoveryError for any missing or inconsistent evidence."""
        LOGGER.info("Validating site page %d of organization %s", page_number, org_id)  # Log before the checks run
        self._require_success_status(response)  # Reject every status other than HTTP 200
        metadata = HeaderRules.read_metadata(response)  # Read the paging headers, failing closed when missing
        self._require_requested_paging(metadata, page_number, page_size)  # Reject a page or size that differs
        entries = self._require_entry_list(getattr(response, "data", None))  # Reject a body that is not a list
        self._require_entry_count(metadata, page_number, page_size, len(entries))  # Reject a short or long page
        records = tuple(
            self._parse_entry(entry, org_id, position) for position, entry in enumerate(entries, start=1)
        )  # Convert each entry in order, stopping at the first malformed one
        LOGGER.debug("Validated %d site entries on page %d", len(records), page_number)  # Log the accepted count
        return PageResult(metadata=metadata, records=records)

    @staticmethod
    def _require_success_status(response: object) -> None:
        """Require HTTP 200. A missing or non-integer status is never treated as success."""
        status = getattr(response, "status_code", None)  # Read the HTTP status that the SDK recorded
        if isinstance(status, bool) or not isinstance(status, int):  # Reject a missing or non-integer status
            raise SiteDiscoveryError("response has no integer HTTP status code")
        if status == HTTP_OK:  # Only status 200 carries the site list
            return
        if status in HTTP_AUTH_FAILURES:  # Name authorization failures so operators check the token rights
            raise SiteDiscoveryError(f"Mist denied the site list with HTTP {status}, so authorization is missing")
        if 400 <= status < 500:  # Other client errors mean that the request failed
            raise SiteDiscoveryError(f"Mist returned client error HTTP {status}")
        if status >= 500:  # Server errors mean that the service failed
            raise SiteDiscoveryError(f"Mist returned server error HTTP {status}")
        raise SiteDiscoveryError(f"Mist returned unexpected HTTP status {status}")

    @staticmethod
    def _require_requested_paging(metadata: PageMetadata, page_number: int, page_size: int) -> None:
        """Require the page and the page size that the request asked for."""
        if metadata.page != page_number:  # Mist must return the page that the request named
            raise SiteDiscoveryError(f"paging header names page {metadata.page} but page {page_number} was requested")
        if metadata.limit != page_size:  # Mist must apply the page size that the request named
            raise SiteDiscoveryError(f"paging header names page size {metadata.limit} but {page_size} was requested")

    @staticmethod
    def _require_entry_list(data: object) -> list[object]:
        """Return the body when it is a JSON array. An empty array is valid only when the headers agree."""
        if not isinstance(data, list):  # The site list schema defines a JSON array
            raise SiteDiscoveryError("response body must be a list of sites")
        return data

    @staticmethod
    def _require_entry_count(metadata: PageMetadata, page_number: int, page_size: int, count: int) -> None:
        """Require the exact entry count that the total and the page position imply."""
        expected = expected_records_on_page(metadata.total, page_size, page_number)  # Count implied by the headers
        if count != expected:  # A short page is incomplete, and a long page is inconsistent
            raise SiteDiscoveryError(
                f"page {page_number} holds {count} site entries but the paging headers imply {expected}"
            )

    def _parse_entry(self, entry: object, org_id: str, position: int) -> SiteRecord:
        """Validate one site object and return its record."""
        if not isinstance(entry, Mapping):  # Each entry must be one JSON object
            raise SiteDiscoveryError(f"site entry {position} must be an object")
        site_id = FieldRules.require_uuid(f"site entry {position} id", entry.get("id"))  # Identify the site
        entry_org_id = FieldRules.require_uuid(f"site entry {position} org_id", entry.get("org_id"))  # Require the org
        if entry_org_id.lower() != org_id.lower():  # A different organization means the entry is not ours
            raise SiteDiscoveryError(f"site entry {position} names a different organization")
        name = FieldRules.optional_text(f"site entry {position} name", entry.get("name"))  # Keep the name when given
        return SiteRecord(site_id=site_id, org_id=entry_org_id, name=name)


class SiteDiscovery:
    """Run bounded, read-only site list requests for one organization and validate every page."""

    def __init__(self, list_function: SiteListFunction = org_sites_api.listOrgSites) -> None:
        """Store the read function. Tests inject a fake, and production code uses the SDK read call."""
        self._list_function = list_function  # Read-only function that performs one page request
        self._validator = SiteResponseValidator()  # Validator for status, paging headers, and entries

    def discover(
        self,
        mist_session: APISession,
        org_id: str,
        bounds: DiscoveryBounds = DiscoveryBounds(),
    ) -> SiteDiscoveryResult:
        """Return validated site candidates without asserting a complete snapshot."""
        checked_org_id = FieldRules.require_uuid("org_id", org_id)  # Reject a bad organization ID before any request
        LOGGER.info("Discovering sites for organization %s with page size %d", checked_org_id, bounds.page_size)
        first_page = self._fetch_page(mist_session, checked_org_id, 1, bounds.page_size)  # Read page 1 first
        page_count = self._require_within_bounds(first_page.metadata, bounds)  # Reject excess before more requests
        records = list(first_page.records)  # Collect the sites in page order, starting with page 1
        for page_number in range(2, page_count + 1):  # Read each remaining page that the total implies
            page = self._fetch_page(mist_session, checked_org_id, page_number, bounds.page_size)
            self._require_stable_total(first_page.metadata, page.metadata, page_number)  # Detect count drift
            records.extend(page.records)  # Keep the sites from this page in order
        self._require_unique_ids(records)  # Reject a site ID that appears on more than one page or entry
        self._require_final_count(records, first_page.metadata.total)  # Confirm the sum matches the total
        LOGGER.debug("Discovered %d sites across %d pages", len(records), page_count)  # Log the final count
        return SiteDiscoveryResult(
            org_id=checked_org_id,
            total=first_page.metadata.total,
            page_count=page_count,
            sites=tuple(records),
        )

    def _fetch_page(self, mist_session: APISession, org_id: str, page_number: int, page_size: int) -> PageResult:
        """Request one page and validate it before the caller uses any value from it."""
        LOGGER.info("Requesting site page %d for organization %s", page_number, org_id)  # Log before the request
        response = self._call_list_function(mist_session, org_id, page_number, page_size)  # Send one read request
        page = self._validator.validate_page(response, org_id, page_number, page_size)  # Check before use
        LOGGER.debug("Site page %d validated with %d entries", page_number, len(page.records))  # Log the result
        return page

    def _call_list_function(
        self,
        mist_session: APISession,
        org_id: str,
        page_number: int,
        page_size: int,
    ) -> object:
        """Call the read function once. Convert only transport failures into a safe error."""
        try:
            response = self._list_function(mist_session, org_id, limit=page_size, page=page_number)  # One GET call
        except (requests.RequestException, OSError) as error:  # Catch only transport failures, not every error
            failure_type = type(error).__name__  # Keep the type name for operators and drop the message text
            LOGGER.error("listOrgSites transport failure on page %d with error type %s", page_number, failure_type)
            # Raise without a cause, so SDK exception text never reaches a traceback.
            raise SiteDiscoveryError("site list request failed before a response") from None
        LOGGER.debug("listOrgSites returned a response object for page %d", page_number)  # Log the arrival
        return response

    @staticmethod
    def _require_within_bounds(metadata: PageMetadata, bounds: DiscoveryBounds) -> int:
        """Return the page count when the total fits the bounds. Reject excess instead of truncating."""
        if metadata.total > bounds.max_records:  # Too many sites means that the result would be incomplete
            raise SiteDiscoveryError(
                f"organization reports {metadata.total} sites, above the limit of {bounds.max_records}"
            )
        page_count = page_count_for_total(metadata.total, bounds.page_size)  # Pages needed for this total
        if page_count > bounds.max_pages:  # Too many pages means that the result would be incomplete
            raise SiteDiscoveryError(f"organization needs {page_count} pages, above the limit of {bounds.max_pages}")
        return page_count

    @staticmethod
    def _require_stable_total(first: PageMetadata, current: PageMetadata, page_number: int) -> None:
        """Reject a total that changes between pages, because the count drifted during paging."""
        if current.total != first.total:  # A changed total means that the organization changed mid-read
            raise SiteDiscoveryError(
                f"page {page_number} reports {current.total} sites but page 1 reported {first.total}"
            )

    @staticmethod
    def _require_unique_ids(records: list[SiteRecord]) -> None:
        """Reject a repeated site ID. Compare IDs without case, because UUID case is not significant."""
        seen: set[str] = set()  # Track each normalized site ID that appeared so far
        for position, record in enumerate(records, start=1):  # Check the sites in page order
            key = record.site_id.lower()  # Normalize the ID before the comparison
            if key in seen:  # A repeated ID means that two entries claim the same site
                raise SiteDiscoveryError(f"site entry {position} repeats an earlier site ID")
            seen.add(key)  # Remember this ID for the entries that follow

    @staticmethod
    def _require_final_count(records: list[SiteRecord], total: int) -> None:
        """Require the number of collected sites to equal the total that every page reported."""
        if len(records) != total:  # A mismatch means that the paged sum does not equal the reported total
            raise SiteDiscoveryError(f"collected {len(records)} sites but the paging total is {total}")
