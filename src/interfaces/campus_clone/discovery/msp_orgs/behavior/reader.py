"""Run one read-only MSP organization list request and validate its response."""

import logging  # Record each discovery step for operators

import requests  # Transport error types that the Mist SDK raises when a request fails

from src.interfaces.campus_clone.discovery.msp_orgs.schema.check_protocols import FieldCheck
from src.interfaces.campus_clone.discovery.msp_orgs.schema.errors import MspOrgDiscoveryError
from src.interfaces.campus_clone.discovery.msp_orgs.schema.read_protocols import (
    MspOrgListFunction,
    MspResponseValidation,
)
from src.interfaces.campus_clone.discovery.msp_orgs.schema.records import MspOrgDiscoveryResult

LOGGER = logging.getLogger(__name__)  # Module logger for discovery progress


class MspOrgDiscovery:
    """Run one read-only MSP organization list request and validate its response."""

    def __init__(self, list_function: MspOrgListFunction, validator: MspResponseValidation, fields: FieldCheck) -> None:
        """Store the read function, the response validator, and the MSP ID check that the discovery uses."""
        self._list_function = list_function  # Read-only function that performs the single request
        self._validator = validator  # Validator for status, shape, and identifiers
        self._fields = fields  # Check for the MSP ID before any request

    def discover(self, mist_session: object, msp_id: str) -> MspOrgDiscoveryResult:
        """Return the organizations for one MSP. Raise MspOrgDiscoveryError for any failure."""
        checked_msp_id = self._fields.require_uuid("msp_id", msp_id)  # Reject a bad MSP ID before any request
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
