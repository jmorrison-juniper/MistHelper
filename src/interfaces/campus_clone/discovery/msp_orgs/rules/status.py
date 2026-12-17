"""HTTP status check for one MSP organization list response."""

from src.interfaces.campus_clone.discovery.msp_orgs.schema.errors import MspOrgDiscoveryError

HTTP_OK = 200  # The only HTTP status that carries a valid organization list


class ResponseStatusRules:
    """Check the HTTP status of one SDK response. Only status 200 counts as success."""

    @staticmethod
    def require_success_status(response: object) -> None:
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
