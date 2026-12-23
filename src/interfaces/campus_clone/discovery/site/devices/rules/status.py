"""HTTP status checks for one SDK response. Only HTTP 200 carries a valid device page."""

from src.interfaces.campus_clone.discovery.site.devices.schema.errors import SiteDeviceInventoryError

HTTP_OK = 200  # The only HTTP status that carries a valid device page
HTTP_AUTH_FAILURES = frozenset({401, 403})  # Statuses that mean the token lacks the right to list devices


class ResponseStatusRules:
    """Require HTTP 200 and name each failure class for operators."""

    @staticmethod
    def require_success(response: object) -> None:
        """Require HTTP 200. A missing or non-integer status is never treated as success."""
        status = getattr(response, "status_code", None)  # Read the HTTP status that the SDK recorded
        if isinstance(status, bool) or not isinstance(status, int):  # Reject a missing or non-integer status
            raise SiteDeviceInventoryError("response has no integer HTTP status code")
        if status == HTTP_OK:  # Only status 200 carries the device list
            return
        if status in HTTP_AUTH_FAILURES:  # Name authorization failures so operators check the token rights
            raise SiteDeviceInventoryError(
                f"Mist denied the device list with HTTP {status}, so authorization is missing"
            )
        if 400 <= status < 500:  # Other client errors mean that the request failed
            raise SiteDeviceInventoryError(f"Mist returned client error HTTP {status}")
        if status >= 500:  # Server errors mean that the service failed
            raise SiteDeviceInventoryError(f"Mist returned server error HTTP {status}")
        raise SiteDeviceInventoryError(f"Mist returned unexpected HTTP status {status}")
