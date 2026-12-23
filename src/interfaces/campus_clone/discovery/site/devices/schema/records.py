"""Validated shapes of one device page and one complete device inventory."""

from dataclasses import dataclass

from src.interfaces.campus_clone.discovery.site.devices.schema.constants import NOT_PROVEN_LIMITS


@dataclass(frozen=True)
class DeviceRecord:
    """Keep only the site, device ID, type, and reported model code."""

    device_id: str  # Unique identifier of the device
    site_id: str  # Site identifier that the device entry reported, equal to the requested site
    device_type: str  # Device type that the entry reported, such as ap, switch, or gateway
    model: str | None  # A missing model cannot establish an exact match.


@dataclass(frozen=True)
class PageMetadata:
    """Paging values that one response reported in its headers."""

    total: int  # Total number of devices that Mist reported for the site
    limit: int  # Page size that Mist applied to this response
    page: int  # Page number that Mist returned for this response


@dataclass(frozen=True)
class PageResult:
    """One validated page with its paging metadata."""

    metadata: PageMetadata  # Paging values from this page's headers
    records: tuple[DeviceRecord, ...]  # Devices from this page in response order


@dataclass(frozen=True)
class DeviceInventoryResult:
    """Candidate devices from validated pages. It is not a proven consistent snapshot."""

    site_id: str  # Site that the request used
    total: int  # Total device count that every page agreed on
    page_count: int  # Number of pages that were read
    devices: tuple[DeviceRecord, ...]  # Devices in page order, with each device ID unique
    not_proven: tuple[str, ...] = NOT_PROVEN_LIMITS  # Limits that the caller must not treat as proven
