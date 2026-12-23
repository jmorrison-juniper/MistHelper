"""Protocols for the SDK read function and for the response validator."""

from typing import Protocol  # Describe the injectable read and validation steps

from src.interfaces.campus_clone.discovery.msp_orgs.schema.records import MspOrgRecord, MspPagingState


class MspOrgListFunction(Protocol):
    """Read function with the same arguments as the Mist SDK listMspOrgs call."""

    def __call__(self, mist_session: object, msp_id: str) -> object:
        """Return the raw SDK response for one MSP organization list request."""


class MspOrgNextFunction(Protocol):
    """Read the next page from a response whose continuation link passed validation."""

    def __call__(self, mist_session: object, response: object) -> object:
        """Return the next SDK response."""


class PagingCheck(Protocol):
    """Validate page headers and the next target before a continuation request."""

    def check(self, response: object, row_count: int, state: MspPagingState) -> bool:
        """Return whether another page is required, or raise when the evidence is invalid."""


class MspResponseValidation(Protocol):
    """Validator that turns one raw SDK response into organization records."""

    def validate(self, response: object, msp_id: str) -> tuple[MspOrgRecord, ...]:
        """Return the records. Raise MspOrgDiscoveryError for any missing or malformed evidence."""

    def validate_all(self, records: tuple[MspOrgRecord, ...]) -> None:
        """Reject identifiers that repeat across pages."""
