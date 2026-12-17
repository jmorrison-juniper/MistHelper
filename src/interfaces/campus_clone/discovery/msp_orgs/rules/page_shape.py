"""Page shape checks for one MSP organization list response."""

from src.interfaces.campus_clone.discovery.msp_orgs.schema.errors import MspOrgDiscoveryError


class PageShapeRules:
    """Check that one response is a single page with a JSON array body."""

    @staticmethod
    def require_single_page(response: object) -> None:
        """Reject a response that names a next page, because this primitive reads one page only."""
        next_link = getattr(response, "next", None)  # Read the next-page marker that the SDK may set
        if next_link:  # Any next page means this one response is incomplete
            raise MspOrgDiscoveryError("response names a next page, and this discovery reads one page only")

    @staticmethod
    def require_entry_list(data: object) -> list[object]:
        """Return the body when it is a JSON array. An empty array is a valid, empty organization list."""
        if not isinstance(data, list):  # The OrgsArray schema defines a JSON array
            raise MspOrgDiscoveryError("response body must be a list of organizations")
        return data
