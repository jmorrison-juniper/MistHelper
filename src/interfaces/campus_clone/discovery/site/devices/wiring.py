"""Composition root that connects the device inventory behavior to the Mist SDK read call.

This is the only module in the package that imports behavior modules together. Each behavior
module receives its collaborators from here, so tests can replace any of them.
"""

from mistapi import APISession
from mistapi.api.v1.sites import devices as site_devices_api  # Mist SDK module that holds listSiteDevices

from src.interfaces.campus_clone.discovery.site.devices.behavior.inventory import (
    DeviceListFunction,
    DeviceQuery,
    SiteDeviceInventory,
)
from src.interfaces.campus_clone.discovery.site.devices.behavior.page_validator import DevicePageValidator


def build_site_device_inventory(list_function: DeviceListFunction | None = None) -> SiteDeviceInventory:
    """Return an inventory reader. Pass a read function to replace the SDK call, for example in a test."""

    def read_page(session: APISession, site_id: str, query: DeviceQuery) -> object:
        """Pass explicit SDK arguments so Mist does not limit the list to access points."""
        return site_devices_api.listSiteDevices(
            session, site_id, type=query["type"], limit=query["limit"], page=query["page"]
        )

    selected = list_function if list_function is not None else read_page
    return SiteDeviceInventory(selected, DevicePageValidator().validate_page)
