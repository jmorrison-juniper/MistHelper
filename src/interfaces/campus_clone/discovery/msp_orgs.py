"""Discover the organizations that one MSP account manages with one read-only request.

The module calls only the Mist SDK read function `listMspOrgs`, which sends GET
/api/v1/msps/{msp_id}/orgs. It never calls a write function. It validates the MSP ID, the HTTP
status, the response body, each organization ID, and each organization name. It reports missing
metadata as missing and never fills it with a guessed value.

A successful result proves only that one response, with HTTP 200 and no next-page marker, listed
these organizations. It does not prove pagination completeness, a consistent snapshot, write
authorization, or source and destination membership. The result lists those limits in
`not_proven`.
"""

from __future__ import annotations

import logging  # Record each discovery step for operators
import re  # Check identifier formats before an identifier reaches a URL path
from collections.abc import Mapping  # Read response entries without trusting their exact type
from dataclasses import dataclass  # Build immutable discovery records
from typing import Protocol  # Describe the injectable read function

import requests  # Transport error types that the Mist SDK raises when a request fails
from mistapi.api.v1.msps import orgs as msp_orgs_api  # Mist SDK module that holds the read-only listMspOrgs call

LOGGER = logging.getLogger(__name__)  # Module logger for discovery progress
HTTP_OK = 200  # The only HTTP status that carries a valid organization list
UUID_PATTERN = re.compile(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")  # Mist ID format: 8-4-4-4-12 hex
NOT_PROVEN_LIMITS: tuple[str, ...] = (
    "pagination completeness",
    "consistent snapshot",
    "write authorization",
    "source and destination membership",
)  # Claims that one list response cannot prove


class MspOrgDiscoveryError(ValueError):
    """Report the first invalid input, failed request, or malformed response."""


class MspOrgListFunction(Protocol):
    """Read function with the same arguments as the Mist SDK listMspOrgs call."""

    def __call__(self, mist_session: object, msp_id: str) -> object:
        """Return the raw SDK response for one MSP organization list request."""


class FieldRules:
    """Check one field from the request or the response. Each check raises MspOrgDiscoveryError."""

    @staticmethod
    def require_uuid(field_name: str, value: object) -> str:
        """Return the value when it is a UUID string. Field names are safe to show to operators."""
        if not isinstance(value, str):  # Reject every value that is not text
            raise MspOrgDiscoveryError(f"{field_name} must be a string")
        if UUID_PATTERN.fullmatch(value) is None:  # Reject text that is not a UUID
            raise MspOrgDiscoveryError(f"{field_name} must be a UUID")
        return value

    @staticmethod
    def require_text(field_name: str, value: object) -> str:
        """Return the value when it is a nonblank string of printable characters."""
        if not isinstance(value, str):  # Reject every value that is not text
            raise MspOrgDiscoveryError(f"{field_name} must be a string")
        if not value.strip() or not value.isprintable():  # Reject blank text and control characters
            raise MspOrgDiscoveryError(f"{field_name} must be nonblank printable text")
        return value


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


class MspOrgResponseValidator:
    """Validate one SDK response and convert each organization entry into a record."""

    def validate(self, response: object, msp_id: str) -> tuple[MspOrgRecord, ...]:
        """Return the organization records. Raise MspOrgDiscoveryError for any missing or malformed evidence."""
        LOGGER.info("Validating the MSP organization list response")  # Log before the checks run
        self._require_success_status(response)  # Reject every status other than HTTP 200
        self._require_single_page(response)  # Reject a response that names a next page
        entries = self._require_entry_list(getattr(response, "data", None))  # Reject a body that is not a list
        records = self._parse_entries(entries, msp_id)  # Convert each entry into a checked record
        self._require_unique_ids(records)  # Reject a repeated organization ID
        LOGGER.debug("Validated %d organization entries", len(records))  # Log the count of accepted entries
        return records

    @staticmethod
    def _require_success_status(response: object) -> None:
        """Require HTTP 200. A missing or non-integer status is never treated as success."""
        status = getattr(response, "status_code", None)  # Read the HTTP status that the SDK recorded
        if isinstance(status, bool) or not isinstance(status, int):  # Reject a missing or non-integer status
            raise MspOrgDiscoveryError("response has no integer HTTP status code")
        if status == HTTP_OK:  # Only status 200 carries the organization list
            return
        if 400 <= status < 500:  # Client errors mean the request or its rights failed
            raise MspOrgDiscoveryError(f"Mist returned client error HTTP {status}")
        if status >= 500:  # Server errors mean the service failed
            raise MspOrgDiscoveryError(f"Mist returned server error HTTP {status}")
        raise MspOrgDiscoveryError(f"Mist returned unexpected HTTP status {status}")

    @staticmethod
    def _require_single_page(response: object) -> None:
        """Reject a response that names a next page, because this primitive reads one page only."""
        next_link = getattr(response, "next", None)  # Read the next-page marker that the SDK may set
        if next_link:  # Any next page means this one response is incomplete
            raise MspOrgDiscoveryError("response names a next page, and this discovery reads one page only")

    @staticmethod
    def _require_entry_list(data: object) -> list[object]:
        """Return the body when it is a JSON array. An empty array is a valid, empty organization list."""
        if not isinstance(data, list):  # The OrgsArray schema defines a JSON array
            raise MspOrgDiscoveryError("response body must be a list of organizations")
        return data

    def _parse_entries(self, entries: list[object], msp_id: str) -> tuple[MspOrgRecord, ...]:
        """Convert every entry in order. Stop at the first malformed entry."""
        records: list[MspOrgRecord] = []  # Collect the accepted records in response order
        for position, entry in enumerate(entries, start=1):  # Number entries from one for operator messages
            records.append(self._parse_entry(entry, msp_id, position))  # Validate and convert one entry
        return tuple(records)

    def _parse_entry(self, entry: object, msp_id: str, position: int) -> MspOrgRecord:
        """Validate one organization object and return its record."""
        if not isinstance(entry, Mapping):  # Each entry must be one JSON object
            raise MspOrgDiscoveryError(f"organization entry {position} must be an object")
        org_id = FieldRules.require_uuid(f"organization entry {position} id", entry.get("id"))  # Identify the org
        name = FieldRules.require_text(f"organization entry {position} name", entry.get("name"))  # Name is required
        reported = self._check_msp_owner(entry, msp_id, position)  # Fail closed on a different MSP owner
        groups = self._read_orggroup_ids(entry, position)  # Keep group metadata only when reported
        return MspOrgRecord(org_id=org_id, name=name, msp_id_reported=reported, orggroup_ids=groups)

    @staticmethod
    def _check_msp_owner(entry: Mapping[object, object], msp_id: str, position: int) -> bool:
        """Return True when the owner matches, False when the owner is missing, and raise on a mismatch."""
        owner = entry.get("msp_id")  # Read the owner that the entry reports, if any
        if owner is None:  # Missing owner metadata is recorded as missing, not guessed
            return False
        owner_id = FieldRules.require_uuid(f"organization entry {position} msp_id", owner)  # Owner must be a UUID
        if owner_id.lower() != msp_id.lower():  # A different owner means the org is not managed by this MSP
            raise MspOrgDiscoveryError(f"organization entry {position} names a different MSP owner")
        return True

    @staticmethod
    def _read_orggroup_ids(entry: Mapping[object, object], position: int) -> tuple[str, ...] | None:
        """Return the group IDs, or None when the response omits them. Never return a guessed empty list."""
        groups = entry.get("orggroup_ids")  # Read the group list when the response reports it
        if groups is None:  # Missing group metadata stays None
            return None
        if not isinstance(groups, list):  # Group IDs must arrive as a JSON array
            raise MspOrgDiscoveryError(f"organization entry {position} orggroup_ids must be a list")
        return tuple(
            FieldRules.require_uuid(f"organization entry {position} orggroup id", group) for group in groups
        )  # Validate each group ID

    @staticmethod
    def _require_unique_ids(records: tuple[MspOrgRecord, ...]) -> None:
        """Reject a repeated organization ID. Compare IDs without case, because UUID case is not significant."""
        seen: set[str] = set()  # Track each normalized ID that appeared so far
        for position, record in enumerate(records, start=1):  # Check entries in response order
            key = record.org_id.lower()  # Normalize the ID before the comparison
            if key in seen:  # A repeated ID means the response is inconsistent
                raise MspOrgDiscoveryError(f"organization entry {position} repeats an earlier organization ID")
            seen.add(key)  # Remember this ID for later entries


class MspOrgDiscovery:
    """Run one read-only MSP organization list request and validate its response."""

    def __init__(self, list_function: MspOrgListFunction = msp_orgs_api.listMspOrgs) -> None:
        """Store the read function. Tests inject a fake, and production code uses the SDK read call."""
        self._list_function = list_function  # Read-only function that performs the single request
        self._validator = MspOrgResponseValidator()  # Validator for status, shape, and identifiers

    def discover(self, mist_session: object, msp_id: str) -> MspOrgDiscoveryResult:
        """Return the organizations for one MSP. Raise MspOrgDiscoveryError for any failure."""
        checked_msp_id = FieldRules.require_uuid("msp_id", msp_id)  # Reject a bad MSP ID before any request
        LOGGER.info("Requesting organizations for MSP %s with one read-only call", checked_msp_id)  # Log before
        response = self._call_list_function(mist_session, checked_msp_id)  # Make the single read request
        records = self._validator.validate(response, checked_msp_id)  # Validate the response before any use
        LOGGER.debug("Discovered %d organization records for MSP %s", len(records), checked_msp_id)  # Log result
        return MspOrgDiscoveryResult(msp_id=checked_msp_id, orgs=records)

    def _call_list_function(self, mist_session: object, msp_id: str) -> object:
        """Call the read function once. Convert only transport failures into a safe error."""
        try:
            response = self._list_function(mist_session, msp_id)  # Send one GET request through the read function
        except (requests.RequestException, OSError) as error:  # Catch only transport failures, not every error
            failure_type = type(error).__name__  # Keep the type name for operators and drop the message text
        else:
            LOGGER.debug("listMspOrgs returned a response object")  # Log that a response object arrived
            return response
        LOGGER.error("listMspOrgs transport failure with error type %s", failure_type)  # Log type only
        # Raise outside the handler without a cause, so the SDK exception text never reaches a traceback.
        raise MspOrgDiscoveryError("organization list request failed before a response") from None
