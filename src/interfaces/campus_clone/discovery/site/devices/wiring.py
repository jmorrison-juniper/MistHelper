"""Composition root that connects the device inventory behavior to the Mist SDK read call.

This is the only module in the package that imports behavior modules together. Each behavior
module receives its collaborators from here, so tests can replace any of them.
"""

from mistapi.api.v1.sites import devices as site_devices_api  # Mist SDK module that holds listSiteDevices

from src.interfaces.campus_clone.discovery.site.devices.behavior.inventory import (
    DeviceListFunction,
    SiteDeviceInventory,
)
from src.interfaces.campus_clone.discovery.site.devices.behavior.page_validator import DevicePageValidator


def build_site_device_inventory(list_function: DeviceListFunction | None = None) -> SiteDeviceInventory:
    """Return an inventory reader. Pass a read function to replace the SDK call, for example in a test."""
    selected_function = (
        list_function if list_function is not None else site_devices_api.listSiteDevices
    )  # SDK by default
    return SiteDeviceInventory(list_function=selected_function, page_validator=DevicePageValidator())  # Inject both
