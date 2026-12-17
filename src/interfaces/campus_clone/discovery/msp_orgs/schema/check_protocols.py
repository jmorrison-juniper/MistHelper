"""Protocols for each check that the validator and the reader call."""

from collections.abc import Mapping  # Describe one organization entry without a concrete type
from typing import Protocol  # Describe each injectable check without naming its class

from src.interfaces.campus_clone.discovery.msp_orgs.schema.records import MspOrgRecord


class FieldCheck(Protocol):
    """Check one identifier or text field from the request or the response."""

    def require_uuid(self, field_name: str, value: object) -> str:
        """Return the value when it is a UUID string. Raise MspOrgDiscoveryError otherwise."""

    def require_text(self, field_name: str, value: object) -> str:
        """Return the value when it is nonblank printable text. Raise MspOrgDiscoveryError otherwise."""


class ResponseStatusCheck(Protocol):
    """Check the HTTP status of one SDK response."""

    def require_success_status(self, response: object) -> None:
        """Require HTTP 200. Raise MspOrgDiscoveryError for any other status."""


class PageShapeCheck(Protocol):
    """Check that one response is a single page with a list body."""

    def require_single_page(self, response: object) -> None:
        """Reject a response that names a next page. Raise MspOrgDiscoveryError otherwise."""

    def require_entry_list(self, data: object) -> list[object]:
        """Return the body when it is a JSON array. Raise MspOrgDiscoveryError otherwise."""


class EntryCheck(Protocol):
    """Check the object, the owner, and the group list of one organization entry."""

    def require_object(self, entry: object, position: int) -> Mapping[object, object]:
        """Return the entry when it is one JSON object. Raise MspOrgDiscoveryError otherwise."""

    def check_msp_owner(self, entry: Mapping[object, object], msp_id: str, position: int) -> bool:
        """Return True when the owner matches, False when it is missing. Raise on a different owner."""

    def read_orggroup_ids(self, entry: Mapping[object, object], position: int) -> tuple[str, ...] | None:
        """Return the group IDs, or None when the response omits them. Raise on a malformed list."""


class UniqueIdCheck(Protocol):
    """Check that no organization ID repeats within one response."""

    def require_unique_ids(self, records: tuple[MspOrgRecord, ...]) -> None:
        """Raise MspOrgDiscoveryError when an organization ID repeats."""
