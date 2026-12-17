"""Run one read-only identity request and pass its response to the validator."""

from __future__ import annotations

import logging  # Record each discovery step for operators

import requests  # Transport error types that the Mist SDK raises when a request fails

from src.interfaces.campus_clone.discovery.identity.schema.check_protocols import IdentityResponseCheck
from src.interfaces.campus_clone.discovery.identity.schema.errors import IdentityDiscoveryError
from src.interfaces.campus_clone.discovery.identity.schema.read_protocols import SelfReader
from src.interfaces.campus_clone.discovery.identity.schema.records import IdentityResult

LOGGER = logging.getLogger(__name__)  # Module logger for discovery progress


class IdentityDiscovery:
    """Validate one read-only SDK identity response."""

    def __init__(self, reader: SelfReader, parser: IdentityResponseCheck) -> None:
        """Store the read function and the response validator that the discovery uses."""
        self._reader = reader  # Read-only function that performs the single GET request
        self._parser = parser  # Validator for the status, the administrator ID, and the privileges

    def discover(self, session: object) -> IdentityResult:
        """Read the identity and fail when required evidence is absent."""
        if session is None:  # Stop before any request when no session exists
            raise IdentityDiscoveryError("Mist session is missing")
        LOGGER.info("Reading the Mist identity with one read-only request")  # Log before the GET request
        response = self._read(session)  # Perform the single read-only request
        result = self._parser.parse(response)  # Validate the response and build the identity result
        LOGGER.debug("Validated an identity response with %d MSP grants", len(result.grants))  # Log the grant count
        return result

    def _read(self, session: object) -> object:
        """Hide transport details because they can contain credentials."""
        try:
            response = self._reader(session)  # Call the injected read function once
        except (requests.RequestException, OSError) as error:
            error_type = type(error).__name__  # Keep only the class name, never the message
        else:
            LOGGER.debug("The Mist identity request returned a response")  # Log a response without its contents
            return response
        LOGGER.error("The Mist identity request failed with %s", error_type)  # Log the failure class only
        raise IdentityDiscoveryError("Mist identity request failed before a response") from None  # Drop the context
