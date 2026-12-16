"""Hold the paging bounds of one EVPN topology list discovery and the check that enforces them."""

from __future__ import annotations

from dataclasses import dataclass

from ..foundation.errors import EvpnDiscoveryError
from ..foundation.limits import MAX_PAGE_SIZE, MAX_PAGES, MAX_TOPOLOGIES


def require_bound(field_name: str, value: object, ceiling: int) -> None:
    """Require an integer from 1 through the ceiling. Booleans are not integers here."""
    if isinstance(value, bool) or not isinstance(value, int):  # bool is an int subclass, so reject it first
        raise EvpnDiscoveryError(f"{field_name} must be an integer")
    if value < 1 or value > ceiling:  # Keep the bound inside the fixed range
        raise EvpnDiscoveryError(f"{field_name} must be from 1 through {ceiling}")


@dataclass(frozen=True)
class EvpnDiscoveryBounds:
    """Explicit limits for one list discovery. Each value must stay inside a fixed ceiling."""

    page_size: int = 100  # Topologies requested per page
    max_pages: int = 10  # Pages that one discovery may read before it rejects the result
    max_topologies: int = 500  # Topologies that one discovery may accept before it rejects the result

    def __post_init__(self) -> None:
        """Reject a bound that is not an integer or that falls outside its ceiling."""
        require_bound("page_size", self.page_size, MAX_PAGE_SIZE)  # Page size needs 1 to the page ceiling
        require_bound("max_pages", self.max_pages, MAX_PAGES)  # Page count needs 1 to the page ceiling
        require_bound("max_topologies", self.max_topologies, MAX_TOPOLOGIES)  # Count needs 1 to the record ceiling
