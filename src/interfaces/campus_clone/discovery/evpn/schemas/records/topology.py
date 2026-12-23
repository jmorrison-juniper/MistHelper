"""Hold the immutable topology records that the EVPN discovery returns."""

from __future__ import annotations

from dataclasses import dataclass, field
from ipaddress import ip_interface
from typing import ClassVar, Literal, NamedTuple

from ..checks.overrides import SwitchOverride
from ..foundation.claims import DETAIL_NOT_PROVEN, LIST_NOT_PROVEN


@dataclass(frozen=True)
class EvpnTopologySummary:
    """One topology entry from the list endpoint. The list carries no switch members."""

    topology_id: str  # Unique identifier of the EVPN topology
    org_id: str  # Organization that the entry named, equal to the requested organization
    name: str | None  # Display name, or None when the response omitted it
    site_id: str | None  # Site identifier, or None when the response omitted it
    for_site: bool | None  # Whether the topology is scoped to a site, or None when omitted


@dataclass(frozen=True)
class EvpnListResult:
    """Topology summaries from validated list pages, with the claims that the pages cannot prove."""

    org_id: str  # Organization that the request used
    for_site: str  # Scope filter that the request used: any, false, or true
    page_count: int  # Number of list pages that were read
    topologies: tuple[EvpnTopologySummary, ...]  # Summaries in page order, with each identifier unique
    complete: Literal[False] = field(default=False, init=False)  # Never claim a complete inventory
    not_proven: tuple[str, ...] = LIST_NOT_PROVEN  # Limits that the caller must not treat as proven


@dataclass(frozen=True)
class EvpnSwitchMember:
    """One switch member of a topology. Optional fields are None when the response omitted them."""

    class Links(NamedTuple):
        """Preserve the three peer lists in the order used by the private report."""

        uplinks: tuple[str, ...] | None
        downlinks: tuple[str, ...] | None
        esilag: tuple[str, ...] | None

    @dataclass(frozen=True, slots=True, repr=False)
    class Addresses:
        """Keep literal member observations inside the private topology record."""

        router_id: str | None
        downlink_ips: tuple[str, ...] | None

    mac: str = field(repr=False)
    role: str  # EVPN role from the fixed enum
    pod: int | None  # Pod number, or None when the response omitted it
    evpn_id: int | None  # Topology identifier number, or None when the response omitted it
    links: Links = field(repr=False)
    addresses: Addresses = field(repr=False)
    pods: tuple[int, ...] | None = None

    def protected_prefixes(self) -> set[str]:
        """Exclude reported addresses even if no device matches the topology member."""
        prefixes = {str(ip_interface(value).network) for value in self.addresses.downlink_ips or ()}
        if self.addresses.router_id is not None:
            prefixes.add(f"{self.addresses.router_id}/32")
        return prefixes


@dataclass(frozen=True)
class EvpnOptionsProjection:
    """Keep supported options without exposing their contents in a representation."""

    status: Literal["absent", "unsupported", "available"]  # An omitted field is not an empty configuration
    configuration: bytes | None = field(repr=False)  # Immutable JSON is present only for available options


@dataclass(frozen=True)
class EvpnTopologyDetail:
    """One topology read with its switch members, plus the claims that one read cannot prove."""

    @dataclass(frozen=True, slots=True, repr=False)
    class Settings:
        """Keep topology labels and member overrides separate from the shared EVPN options."""

        overrides: tuple[SwitchOverride, ...]
        pod_names: tuple[tuple[str, str], ...] | None

    topology_id: str  # Unique identifier of the EVPN topology that the request named
    org_id: str  # Organization that the response named, equal to the requested organization
    name: str | None  # Display name, or None when the response omitted it
    site_id: str | None  # Site identifier, or None when the response omitted it
    switches: tuple[EvpnSwitchMember, ...]  # Switch members in response order, with each MAC unique
    options: EvpnOptionsProjection  # Unsupported options cannot be used for a preview
    not_proven: ClassVar[tuple[str, ...]] = DETAIL_NOT_PROVEN  # These limits apply to every topology.
    settings: Settings = field(repr=False)
