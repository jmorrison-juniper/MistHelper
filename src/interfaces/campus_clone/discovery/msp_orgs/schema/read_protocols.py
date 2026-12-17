"""Protocols for the SDK read function and for the response validator."""

from typing import Protocol  # Describe the injectable read and validation steps

from src.interfaces.campus_clone.discovery.msp_orgs.schema.records import MspOrgRecord


class MspOrgListFunction(Protocol):
    """Read function with the same arguments as the Mist SDK listMspOrgs call."""

    def __call__(self, mist_session: object, msp_id: str) -> object:
        """Return the raw SDK response for one MSP organization list request."""


class MspResponseValidation(Protocol):
    """Validator that turns one raw SDK response into organization records."""

    def validate(self, response: object, msp_id: str) -> tuple[MspOrgRecord, ...]:
        """Return the records. Raise MspOrgDiscoveryError for any missing or malformed evidence."""
