"""Body shape checks for one MSP organization list response."""

from src.interfaces.campus_clone.discovery.msp_orgs.schema.errors import MspOrgDiscoveryError


class PageShapeRules:
    """Check that each page has a JSON array body."""

    @staticmethod
    def require_entry_list(data: object) -> list[object]:
        """Return the body when it is a JSON array. An empty array is a valid, empty organization list."""
        if not isinstance(data, list):  # The OrgsArray schema defines a JSON array
            raise MspOrgDiscoveryError("response body must be a list of organizations")
        if len(data) > 1000:  # Bound record parsing before the paging headers are checked.
            raise MspOrgDiscoveryError("response paging body exceeds the supported page size")
        return data
