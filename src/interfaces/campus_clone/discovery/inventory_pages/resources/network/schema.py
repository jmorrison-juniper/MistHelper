"""Define the input and output contracts for the read-only organization network inventory."""

from dataclasses import dataclass, field
from typing import Literal, Protocol


class PagingMetadata(Protocol):
    """Describe the validated paging headers supplied by the caller."""

    @property
    def total(self) -> int:
        """Return the advertised record count."""

    @property
    def limit(self) -> int:
        """Return the applied page size."""

    @property
    def page(self) -> int:
        """Return the page number."""


class ProjectedNetwork(Protocol):
    """Describe the source identity supplied by the projection."""

    @property
    def org_id(self) -> str:
        """Return the source organization identifier."""

    @property
    def resource_id(self) -> str:
        """Return the source network identifier."""

    def configuration(self) -> dict[str, object]:
        """Return the supported configuration for a read-only preview."""


@dataclass(frozen=True)
class NetworkInventoryResult:
    """Hold supported and blocked records without claiming a complete snapshot."""

    org_id: str = field(repr=False)
    networks: tuple[ProjectedNetwork, ...] = field(repr=False)
    blocked_network_ids: tuple[str, ...] = field(repr=False)
    page_count: int
    complete: Literal[False] = field(default=False, init=False)
    write_authorized: Literal[False] = field(default=False, init=False)
