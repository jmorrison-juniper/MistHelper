"""Read and validate the pages of one MSP organization list."""

import logging  # Record each discovery step for operators

import requests  # Transport error types that the Mist SDK raises when a request fails

from src.interfaces.campus_clone.discovery.msp_orgs.schema.check_protocols import FieldCheck
from src.interfaces.campus_clone.discovery.msp_orgs.schema.errors import MspOrgDiscoveryError
from src.interfaces.campus_clone.discovery.msp_orgs.schema.read_protocols import (
    MspOrgListFunction,
    MspOrgNextFunction,
    MspResponseValidation,
    PagingCheck,
)
from src.interfaces.campus_clone.discovery.msp_orgs.schema.records import (
    MspOrgDiscoveryResult,
    MspOrgRecord,
    MspPagingState,
)

LOGGER = logging.getLogger(__name__)  # Module logger for discovery progress


class MspOrgDiscovery:
    """Read and validate one MSP organization list without returning partial results."""

    def __init__(
        self,
        list_function: MspOrgListFunction,
        next_function: MspOrgNextFunction,
        validator: MspResponseValidation,
        fields: FieldCheck,
        paging: PagingCheck,
    ) -> None:
        """Store the injected readers and validation checks for one discovery."""
        self._list_function = list_function  # Read-only function that performs the first request
        self._next_function = next_function  # SDK continuation for a validated next link
        self._validator = validator  # Validator for status, shape, and identifiers
        self._fields = fields  # Check for the MSP ID before any request
        self._paging = paging  # Check paging evidence before another request

    def discover(self, mist_session: object, msp_id: str) -> MspOrgDiscoveryResult:
        """Return the organizations for one MSP. Raise MspOrgDiscoveryError for any failure."""
        checked_msp_id = self._fields.require_uuid("msp_id", msp_id)  # Reject a bad MSP ID before any request
        LOGGER.info("Requesting organizations for MSP %s", checked_msp_id)  # Log before the first read
        response = self._call_list_function(mist_session, checked_msp_id)  # Make the first read request
        records = self._read_pages(mist_session, checked_msp_id, response)  # Discard partial results on failure
        LOGGER.debug("Discovered %d organization records for MSP %s", len(records), checked_msp_id)  # Log result
        return MspOrgDiscoveryResult(msp_id=checked_msp_id, orgs=records)

    def _read_pages(self, session: object, msp_id: str, response: object) -> tuple[MspOrgRecord, ...]:
        """Collect all validated pages, then reject identifiers repeated across pages."""
        state = MspPagingState(msp_id)  # Keep request state local to this discovery.
        records: list[MspOrgRecord] = []  # Do not publish rows until the entire walk passes.
        while True:
            page = self._validator.validate(response, msp_id)  # Validate status and every record.
            records.extend(page)  # Keep page order for the eventual result.
            if not self._paging.check(response, len(page), state):  # Refuse inconsistent paging evidence.
                result = tuple(records)  # Freeze the complete result before the uniqueness check.
                self._validator.validate_all(result)  # Reject IDs that repeat on separate pages.
                return result
            response = self._call_next_function(session, response)  # Follow only the checked continuation.

    def _call_next_function(self, session: object, response: object) -> object:
        """Read one checked continuation and discard transport exception text."""
        LOGGER.info("Requesting the next MSP organization page")  # Record the continuation before the request.
        try:
            result = self._next_function(session, response)  # The paging check already validated the link.
        except (requests.RequestException, OSError) as error:
            failure_type = type(error).__name__  # Preserve only the exception type.
        else:
            LOGGER.debug("Received the next MSP organization page")  # Record receipt without response data.
            return result
        LOGGER.error("MSP organization continuation failed with error type %s", failure_type)  # Avoid URL disclosure.
        raise MspOrgDiscoveryError("organization continuation request failed before a response") from None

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
