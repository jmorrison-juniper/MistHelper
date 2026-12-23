"""Validate a device page and retain only identifiers, device types, and model codes."""

import logging  # Record each validation step for operators
from collections.abc import Mapping  # Read each entry without trusting its exact type

from src.interfaces.campus_clone.discovery.site.devices.rules.field_rules import FieldRules
from src.interfaces.campus_clone.discovery.site.devices.rules.management import DeviceRoutes, ManagementRanges
from src.interfaces.campus_clone.discovery.site.devices.rules.paging import HeaderRules, expected_records_on_page
from src.interfaces.campus_clone.discovery.site.devices.rules.status import ResponseStatusRules
from src.interfaces.campus_clone.discovery.site.devices.schema.errors import SiteDeviceInventoryError
from src.interfaces.campus_clone.discovery.site.devices.schema.records import DeviceRecord, PageMetadata, PageResult
from src.interfaces.campus_clone.discovery.site.devices.schema.routers import RouterInterfaces
from src.interfaces.campus_clone.planning.routing.network import StaticRoutes

LOGGER = logging.getLogger(__name__)  # Module logger for validation progress


class DevicePageValidator:
    """Validate status, paging headers, body shape, and each entry. Missing evidence always fails."""

    def validate_page(self, response: object, site_id: str, page_number: int, page_size: int) -> PageResult:
        """Return the validated page. Raise SiteDeviceInventoryError for any missing or inconsistent evidence."""
        metadata, entries = DevicePage.read(response, page_number, page_size)
        DevicePage.require_entry_count(metadata, page_number, page_size, len(entries))
        records = tuple(
            self.parse_entry(entry, site_id, position) for position, entry in enumerate(entries, start=1)
        )  # Convert each entry in order, stopping at the first malformed one
        LOGGER.debug("Validated %d device entries on page %d", len(records), page_number)  # Log the accepted count
        return PageResult(metadata=metadata, records=records)

    def parse_entry(self, entry: object, site_id: str, position: int) -> DeviceRecord:
        """Reject foreign devices and invalid model codes before the private worker sends any rows."""
        if not isinstance(entry, Mapping):  # Each entry must be one JSON object
            raise SiteDeviceInventoryError(f"device entry {position} must be an object")
        device_id = FieldRules.require_uuid(f"device entry {position} id", entry.get("id"))
        entry_site_id = FieldRules.require_uuid(f"device entry {position} site_id", entry.get("site_id"))
        if entry_site_id.lower() != site_id.lower():
            raise SiteDeviceInventoryError(f"device entry {position} names a different site")
        device_type = FieldRules.require_device_type(f"device entry {position} type", entry.get("type"))
        return DeviceRecord(device_id, entry_site_id, device_type, FieldRules.optional_model(entry.get("model")))


class DevicePage:
    """Check response boundaries before the selected device projection receives any records."""

    @classmethod
    def read(cls, response: object, page_number: int, page_size: int) -> tuple[PageMetadata, list[object]]:
        """Require the exact requested page before using its total or limit."""
        LOGGER.info("Validating device page %d.", page_number)
        ResponseStatusRules.require_success(response)  # Reject every status other than HTTP 200
        metadata = HeaderRules.read_metadata(response)  # Read the paging headers, failing closed when missing
        cls._require_requested_paging(metadata, page_number, page_size)
        return metadata, cls._require_entry_list(getattr(response, "data", None))

    @staticmethod
    def _require_requested_paging(metadata: PageMetadata, page_number: int, page_size: int) -> None:
        """Require the page and the page size that the request asked for."""
        if metadata.page != page_number:  # Mist must return the page that the request named
            raise SiteDeviceInventoryError(
                f"paging header names page {metadata.page} but page {page_number} was requested"
            )
        if metadata.limit != page_size:  # Mist must apply the page size that the request named
            raise SiteDeviceInventoryError(
                f"paging header names page size {metadata.limit} but {page_size} was requested"
            )

    @staticmethod
    def _require_entry_list(data: object) -> list[object]:
        """Return the body when it is a JSON array. An empty array is valid only when the headers agree."""
        if not isinstance(data, list):  # The device list schema defines a JSON array
            raise SiteDeviceInventoryError("response body must be a list of devices")
        return data

    @staticmethod
    def require_entry_count(metadata: PageMetadata, page_number: int, page_size: int, count: int) -> None:
        """Require the exact entry count that the total and the page position imply."""
        expected = expected_records_on_page(metadata.total, page_size, page_number)  # Count implied by the headers
        if count != expected:  # A short page is incomplete, and a long page is inconsistent
            raise SiteDeviceInventoryError(
                f"page {page_number} holds {count} device entries but the paging headers imply {expected}"
            )


class ConfigurationPage(DevicePageValidator):
    """Require explicit transport success and a final page for configuration reads."""

    def __init__(self, organization: str) -> None:
        """Bind every device page to the organization that owns the verified site."""
        self.organization = organization

    def parse_entry(self, entry: object, site_id: str, position: int) -> DeviceRecord:
        """A device may omit its owner but must not contradict the verified site."""
        if not isinstance(entry, Mapping) or entry.get("org_id", self.organization) != self.organization:
            raise SiteDeviceInventoryError("The device inventory names a different organization.")
        return super().parse_entry(entry, site_id, position)

    def validate_page(self, response: object, site_id: str, page_number: int, page_size: int) -> PageResult:
        """Do not use device settings from a proxy error or an incomplete page."""
        if getattr(response, "proxy_error", None) is not False:
            raise SiteDeviceInventoryError("Cannot verify the device inventory.")
        page = super().validate_page(response, site_id, page_number, page_size)
        if page_number * page_size >= page.metadata.total and getattr(response, "next", None):
            raise SiteDeviceInventoryError("The final configuration page reports more devices.")
        return page


class RouterIndex(ConfigurationPage):
    """Retain only the selected gateways until the complete device inventory passes."""

    def __init__(self, organization: str, identifiers: tuple[str, ...]) -> None:
        """Never select a gateway by its position in the site inventory."""
        super().__init__(organization)
        self.identifiers = identifiers
        self.rows: dict[str, dict[str, object]] = {}

    def parse_entry(self, entry: object, site_id: str, position: int) -> DeviceRecord:
        """Exclude management, credentials, and unselected devices from the projection."""
        record = super().parse_entry(entry, site_id, position)
        identifier = record.device_id.lower()
        if identifier not in self.identifiers:
            return record
        if record.device_type != "gateway" or not isinstance(entry, Mapping):
            raise SiteDeviceInventoryError("The selected device is not a gateway.")
        if entry.get("org_id") != self.organization:
            raise SiteDeviceInventoryError("The selected gateway owner or type changed.")
        self.rows[identifier] = {
            "id": identifier,
            "model": record.model,
            "router_id": entry.get("router_id"),
            "bgp_config": entry.get("bgp_config"),
            "routing_policies": entry.get("routing_policies", {}),
            **RouterInterfaces.project(entry),
            **{field: entry[field] for field in StaticRoutes.FAMILIES if field in entry},
        }
        return record


class ManagementIndex(ConfigurationPage):
    """Collect ranges only after the normal ownership and page checks succeed."""

    def __init__(self, organization: str) -> None:
        """Limit evidence to one inventory read for one organization."""
        super().__init__(organization)
        self.prefixes: set[str] = set()

    def parse_entry(self, entry: object, site_id: str, position: int) -> DeviceRecord:
        """Project the same validated row without retaining the original configuration."""
        record = super().parse_entry(entry, site_id, position)
        if not isinstance(entry, Mapping):
            raise SiteDeviceInventoryError("The management settings require a device record.")
        self.prefixes.update(ManagementRanges.collect(entry))
        self.prefixes.update(DeviceRoutes.collect(entry))
        return record
