"""SiteDeviceExporter -- site-level device inventory + stats + port + VC exports.

Extracted from MistHelper.py during initiative 1013 (Cat B, position 34).
Backs menu options 60 (site devices), 61 (site device stats), 62 (site port stats),
and site device virtual-chassis exports. Direct imports cover stdlib + installed
packages (mistapi, prettytable). Live-global reads (``apisession``,
``DataProcessingUtils``, ``DataExporter``, ``PromptUtils``, ``ConfigUtils``,
``APICoreFetchUtils``, ``SiteExportUtils``, ``PROGRESS_EMITTER``,
``ProgressContext``) are resolved via lazy ``mh = the source dependency resolver``
inside each helper. Callers continue to reach the class through the
``MistHelper.SiteDeviceExporter`` re-export alias.
"""

from __future__ import annotations  # WHY: PEP 604 unions for return types.

import logging  # WHY: structured trace for device-export lifecycle events.
import time  # WHY: measure op_start for port-stats progress reporting.
from typing import Any  # WHY: mistapi response payloads + inventory rows are duck-typed here.

import mistapi  # WHY: direct calls to sites.devices + sites.stats endpoints + get_all pager.
from prettytable import PrettyTable  # WHY: debug-log a formatted inventory table.

from src.foundation.models.data.data_processing_utils import (
    DataProcessingUtils,
)  # WHY: 1015 T-10 canonical import (eliminates mh.DataProcessingUtils).
from src.foundation.runtime.config.source_dependency_resolver import (
    SourceDependencyResolver,  # WHY: resolve source dependencies without importing the root module.
)
from src.foundation.support.utils.tqdm_wrapper import (
    tqdm,
)  # WHY: 1015 T-14 -- canonical wrapper import (eliminates mh.tqdm).
from src.operations.exporting.export.site_export_utils import (
    SiteExportUtils,
)  # WHY: Pattern 1 inline construction for port_stats export.

logger = logging.getLogger(__name__)  # WHY: module-scoped logger for #886 print-to-logger migration.
_HTTP_OK = 200  # WHY: a response double without a status should keep legacy success behavior.
_HTTP_ERROR_MIN = 400  # WHY: HTTP 4xx and 5xx statuses mean the payload cannot prove emptiness.


def _response_status_code(response: Any) -> int:
    """Return the HTTP status when the SDK response exposes one."""
    status_code = getattr(response, "status_code", _HTTP_OK)  # WHY: old tests use simple response doubles.
    return status_code if isinstance(status_code, int) else _HTTP_OK  # WHY: non-int mock attributes are not statuses.


class SiteDeviceExporter:
    """Site Device Data Exporter.

    Handles site-level device inventory, stats, port stats, and VC exports.
    Extracted from SiteExportUtils.
    """

    @staticmethod
    def device_inventory(
        site_id: str, device_type: str = "all", csv_filename: str = "SiteInventory.csv"
    ) -> None:  # Export site device inventory.
        """Fetch, export, and display a site's device inventory (CSV + debug table).

        SECURITY: always fetches type=all then filters locally, avoiding Mist's APs-only default.
        """
        mh = SourceDependencyResolver  # WHY: resolve source dependencies without importing the root module.
        logger.info("Fetching device inventory for site_id=%s, device_type=%s", site_id, device_type)  # Log the fetch.
        rawdata = mistapi.api.v1.sites.devices.listSiteDevices(
            mh.apisession, site_id, type="all"
        ).data  # All device types
        if not rawdata:  # No devices.
            # WHY: preserve operator notice verbatim. Route through logger for capture/redirection.
            logger.warning("No devices found for the selected site.")  # Tell the user.
            logger.warning("No devices found for site_id=%s", site_id)  # Warn none found.
            return  # Abort.
        if device_type != "all":  # Type filter requested.
            rawdata = SiteDeviceExporter._filter_devices_by_type(rawdata, device_type, site_id)  # Keep matching types
            if rawdata is None:  # No devices remained after filtering (already logged/printed).
                return  # Abort.
        inventory = sorted(rawdata, key=lambda x: x.get("model", ""))  # Sort by model for easier viewing.
        inventory = DataProcessingUtils.flatten_nested_fields(inventory)  # Flatten nested fields.
        inventory = DataProcessingUtils.escape_multiline(inventory)
        fields = DataProcessingUtils.get_unique_keys(inventory)
        mh.DataExporter.write_with_format_selection(inventory, csv_filename, api_function_name="listSiteDevicesStats")
        logger.info("Device inventory written to %s (%s rows)", csv_filename, len(inventory))  # Log the write.
        SiteDeviceExporter._display_inventory_table(inventory, fields)  # Debug-log a PrettyTable of the inventory.

    @staticmethod
    def _filter_devices_by_type(
        rawdata: list[dict[str, Any]], device_type: str, site_id: str
    ) -> list[dict[str, Any]] | None:
        """Keep only devices whose type is in the comma-separated device_type. Return None when none remain."""
        requested_types = [dtype.strip() for dtype in device_type.split(",")]  # Parse requested types.
        filtered = [d for d in rawdata if d.get("type", "").lower() in requested_types]  # Keep matching devices.
        if not filtered:  # None after filter.
            # WHY: preserve operator notice verbatim. Route through logger for capture/redirection.
            logger.warning("No devices of type '%s' found at the selected site.", device_type)  # Tell the user.
            logger.warning("No devices of type '%s' found for site_id: %s", device_type, site_id)  # Warn none.
            return None  # Signal the caller to abort.
        return filtered  # Devices matching the requested type(s).

    @staticmethod
    def _display_inventory_table(inventory: list[dict[str, Any]], fields: list[str]) -> None:  # Debug-log a table
        """Build a PrettyTable of the inventory (sorted by model when present) and debug-log it."""
        table = PrettyTable()  # Build the table.
        table.field_names = fields  # Set columns.
        if "model" in fields:  # Model column present.
            try:
                table.sortby = "model"  # Sort by model.
            except Exception as error:  # Sort failed.
                logging.warning("! Could not sort table by 'model': %s", error)  # Warn sort failure.
        for item in inventory:  # Add each row.
            table.add_row([item.get(field, "") for field in fields])  # Build and add the row.
        logger.debug("\n%s", table.get_string())  # Log the table.

    @staticmethod
    def _persist_site_device_stats(rawdata: list[dict[str, Any]], site_name: str) -> None:
        """Flatten + write device-stats rows to a per-site CSV, or tell the user when empty."""
        mh = SourceDependencyResolver  # WHY: resolve source dependencies without importing the root module.
        if not rawdata:  # No data -- tell the user and return.
            # WHY: preserve operator notice verbatim. Route through logger for capture/redirection.
            logger.warning("! No device statistics found for this site")  # User notice.
            return  # Done.
        flattened_data = DataProcessingUtils.flatten_nested_fields(rawdata)  # Flatten nested fields.
        sanitized_data = DataProcessingUtils.escape_multiline(flattened_data)  # CSV-safe.
        filename = f"SiteDeviceStats_{site_name.replace(' ', '_')}.csv"  # Build per-site CSV name.
        mh.DataExporter.write_with_format_selection(
            sanitized_data, filename, api_function_name="listSiteDevicesStats"
        )  # Persist.
        # WHY: preserve operator notice verbatim. Route through logger for capture/redirection.
        logger.info("! %d device stats exported to %s", len(rawdata), filename)  # User notice with count.

    @staticmethod
    def _resolve_site_for_stats(export_label: str = "data") -> tuple[str, str] | None:
        """Prompt for a site + org, then return the chosen ``(site_id, site_name)`` or ``None`` to abort."""
        mh = SourceDependencyResolver  # WHY: resolve source dependencies without importing the root module.
        site_id = mh.PromptUtils.select_site()  # Prompt the operator to choose a site
        if not site_id:  # Operator skipped or no sites available
            logger.error("No site selected. Exiting.")
            return None
        current_org_id = mh.ConfigUtils.get_cached_or_prompted_org_id()  # Resolve the org context
        if not current_org_id:  # Org not resolvable -> cannot list sites
            logger.error("No org_id available. Exiting.")
            return None
        sites = mh.APICoreFetchUtils.all_sites_with_limit(current_org_id)  # Look up sites for friendly-name resolution
        site_name = next(
            (site["name"] for site in sites if site["id"] == site_id), site_id
        )  # Friendly name or id fallback
        logger.info("Exporting %s for site: %s", export_label, site_name)  # Trace which site is being exported
        return site_id, site_name

    @staticmethod
    def device_stats() -> None:  # Export site device stats.
        """Export device statistics for a site to SiteDeviceStats.csv."""
        mh = SourceDependencyResolver  # WHY: resolve source dependencies without importing the root module.
        # WHY: preserve operator notice verbatim. Route through logger for capture/redirection.
        logger.info("Site Device Statistics:")  # Header
        logger.info("Starting export of site device statistics...")  # Trace start
        resolved = SiteDeviceExporter._resolve_site_for_stats("device statistics")  # Prompt + org/site resolution
        if resolved is None:  # Abort signaled by resolver
            return
        site_id, site_name = resolved  # Unpack resolved identifiers
        try:
            response = mistapi.api.v1.sites.stats.listSiteDevicesStats(mh.apisession, site_id, type="all", limit=1000)
            rawdata = mistapi.get_all(response=response, mist_session=mh.apisession)  # Page all rows
            SiteDeviceExporter._persist_site_device_stats(rawdata, site_name)  # Persist or tell user empty
        except Exception as e:  # Fetch failed
            logging.error("Error fetching device stats for site %s: %s", site_name, e)  # Log the error
            # WHY: preserve operator notice verbatim. Route through logger for capture/redirection.
            logger.error("! Error fetching device statistics: %s", e)  # Tell the user

    @staticmethod
    def port_stats() -> None:  # Export site port stats.
        """Export port statistics for a site to SitePortStats.csv."""
        mh = SourceDependencyResolver  # WHY: resolve source dependencies without importing the root module.
        emitter = mh.PROGRESS_EMITTER  # Progress emitter.
        if emitter:  # Emitter present.
            emitter.emit_progress_start("29", "port_stats", 1)  # Signal progress start.
        op_start = time.time()  # Start the timer.
        SiteExportUtils(
            apisession=mh.apisession,
            PromptUtils=mh.PromptUtils,
            ConfigUtils=mh.ConfigUtils,
            DataProcessingUtils=DataProcessingUtils,
            DataExporter=mh.DataExporter,
            TimeUtils=mh.TimeUtils,
            EnhancedSSHRunner=mh.EnhancedSSHRunner,
            InsightMetricsUtils=mh.InsightMetricsUtils,
            PacketCaptureManager=mh.PacketCaptureManager,
            APICoreFetchUtils=mh.APICoreFetchUtils,
            check_fn=mh.IsDebugMode.check,
            PrettyTable=mh.PrettyTable,
            tqdm=tqdm,  # Preserve the existing behavior.
            mistapi=mh.mistapi,
        )._export_data(
            api_call=mistapi.api.v1.sites.stats.searchSiteSwOrGwPorts, data_type="port stats", sort_key="mac"
        )
        if emitter:  # Emitter present.
            emitter.emit_progress_complete(mh.ProgressContext("29", "port_stats", 1), 1, False, time.time() - op_start)

    @staticmethod
    def device_virtual_chassis() -> None:  # Export device virtual chassis.
        """Export virtual chassis data for a site to SiteDeviceVirtualChassis.csv."""
        mh = SourceDependencyResolver  # WHY: resolve source dependencies without importing the root module.
        # WHY: preserve operator notice verbatim. Route through logger for capture/redirection.
        logger.info("Export Virtual Chassis Information:")  # Header.
        logger.info("Starting export of site device virtual chassis information...")  # Log start.
        site_id = mh.PromptUtils.select_site()  # Select a site.
        if not site_id:  # No site.
            logger.error("No site selected. Exiting.")  # Log the error.
            return  # Abort.
        # Issue #431: inlined PromptUtils.select_device -> canonical select_device_id_from_inventory.
        device_id = mh.PromptUtils.select_device_id_from_inventory(site_id, device_type="switch")  # Select a switch.
        if not device_id:  # No switch.
            logger.error("No switch device selected. Exiting.")  # Log the error.
            return  # Abort.
        device_name = SiteDeviceExporter._resolve_device_name(site_id, device_id)  # Friendly name (falls back to id).
        logger.info("Exporting virtual chassis information for device: %s", device_name)  # Log the export.
        SiteDeviceExporter._export_vc_for_device(site_id, device_id, device_name)  # Fetch + write + summarize VC data.

    @staticmethod
    def _resolve_device_name(site_id: str, device_id: str) -> str:  # Resolve a device's friendly name
        """Return the device's name from the site device list, falling back to its id when not found."""
        mh = SourceDependencyResolver  # WHY: resolve source dependencies without importing the root module.
        response = mistapi.api.v1.sites.devices.listSiteDevices(
            mh.apisession, site_id, type="all"
        )  # List site devices.
        devices = mistapi.get_all(response=response, mist_session=mh.apisession)  # Page all rows.
        return next(
            (dev["name"] for dev in devices if dev["id"] == device_id), device_id
        )  # type: ignore[no-any-return]  # Name, else the id.

    @staticmethod
    def _export_vc_for_device(site_id: str, device_id: str, device_name: str) -> None:  # Fetch + write VC data
        """Fetch the device's virtual chassis, write it to a CSV, and print a short summary (non-fatal on error)."""
        mh = SourceDependencyResolver  # WHY: resolve source dependencies without importing the root module.
        try:
            response = mistapi.api.v1.sites.devices.getSiteDeviceVirtualChassis(
                mh.apisession, site_id, device_id
            )  # Fetch
            status_code = _response_status_code(response)  # WHY: a 5xx can carry an empty payload without raising.
            if status_code >= _HTTP_ERROR_MIN:  # WHY: a failing HTTP status makes the empty VC result untrustworthy.
                logger.error(  # WHY: the operator must see the cloud status instead of a false no-VC message.
                    "The cloud returned HTTP %s for virtual chassis at site %s",
                    status_code,
                    site_id,
                )
                return  # WHY: preserve the existing None return contract for this exporter.
            if not response.data:  # No VC payload.
                logger.warning("! No virtual chassis data returned for device %s", device_name)  # Warn no VC data.
                # WHY: preserve operator notice verbatim. Route through logger for capture/redirection.
                logger.warning("! No virtual chassis data found for device %s", device_name)  # Tell the user.
                return  # Nothing to export.
            vc_data = [response.data] if isinstance(response.data, dict) else response.data  # Normalize to a list.
            flattened = DataProcessingUtils.flatten_nested_fields(vc_data)  # Flatten nested fields.
            sanitized = DataProcessingUtils.escape_multiline(flattened)
            from src.operations.execution.ssh.ssh_runner import (
                EnhancedSSHRunner,
            )  # WHY: reuse the established filename sanitizer so device names are portable on Windows.

            safe_device_name = EnhancedSSHRunner.sanitize_filename(
                device_name.replace(" ", "_")
            )  # WHY: characters such as < and > cannot appear in a Windows file name.
            filename = f"VirtualChassis_{safe_device_name}.csv"  # Build the portable CSV name.
            mh.DataExporter.write_with_format_selection(
                sanitized, filename, api_function_name="getSiteDeviceVirtualChassis"
            )
            logger.info("! Virtual chassis information exported to %s", filename)  # Log the export.
            SiteDeviceExporter._print_vc_summary(sanitized, device_name, filename)  # Print a short operator summary.
        except Exception as e:  # Export failed.
            logging.error("! Failed to export virtual chassis information: %s", e)  # Log the error.
            # WHY: preserve operator notice verbatim. Route through logger for capture/redirection.
            logger.error("! Failed to export virtual chassis information: %s", e)  # Tell the user.

    @staticmethod
    def _print_vc_summary(sanitized: list[dict[str, Any]], device_name: str, filename: str) -> None:
        """Print a short VC summary (record count, optional members/preprovisioned fields, output path)."""
        if not sanitized:  # No records to summarize.
            return  # Nothing to print.
        # WHY: preserve operator notice verbatim. Route through logger for capture/redirection.
        logger.info("\n!! Virtual Chassis Summary for %s:", device_name)  # Header.
        # WHY: preserve operator notice verbatim. Route through logger for capture/redirection.
        logger.info("   * Records exported: %d", len(sanitized))  # Show the count.
        if "members" in sanitized[0]:  # Members present.
            # WHY: preserve operator notice verbatim. Route through logger for capture/redirection.
            logger.info("   * VC members: %s", sanitized[0].get("members", "N/A"))  # Show members.
        if "preprovisioned" in sanitized[0]:  # Preprovisioned present.
            # WHY: preserve operator notice verbatim. Route through logger for capture/redirection.
            logger.info("   * Preprovisioned: %s", sanitized[0].get("preprovisioned", "N/A"))  # Show preprovisioned.
        # WHY: preserve operator notice verbatim. Route through logger for capture/redirection.
        logger.info("   * Data saved to: %s", filename)  # Show the path.

    @staticmethod
    def _persist_site_devices(rawdata: list[dict[str, Any]], site_name: str) -> None:
        """Flatten + persist site-devices rows to a per-site CSV (or tell the user when empty)."""
        mh = SourceDependencyResolver  # WHY: resolve source dependencies without importing the root module.
        if not rawdata:  # No devices -- tell the user and return.
            # WHY: preserve operator notice verbatim. Route through logger for capture/redirection.
            logger.warning("! No devices found for this site")  # User notice.
            return  # Done.
        flattened_data = DataProcessingUtils.flatten_nested_fields(rawdata)  # Flatten nested fields.
        sanitized_data = DataProcessingUtils.escape_multiline(flattened_data)  # CSV-safe.
        filename = f"SiteDevices_{site_name.replace(' ', '_')}.csv"  # Per-site CSV name.
        mh.DataExporter.write_with_format_selection(
            sanitized_data, filename, api_function_name="listSiteDevices"
        )  # Persist.
        # WHY: preserve operator notice verbatim. Route through logger for capture/redirection.
        logger.info("! %d devices exported to %s", len(rawdata), filename)  # User notice with count.

    @staticmethod
    def devices() -> None:  # Export site device list.
        """Export device data for a site to SiteDevices.csv."""
        mh = SourceDependencyResolver  # WHY: resolve source dependencies without importing the root module.
        # WHY: preserve operator notice verbatim. Route through logger for capture/redirection.
        logger.info("Site Device List:")  # Header
        logger.info("Starting export of site device list...")  # Trace start
        resolved = SiteDeviceExporter._resolve_site_for_stats("device list")  # Prompt + org/site resolution
        if resolved is None:  # Abort signaled by resolver
            return
        site_id, site_name = resolved  # Unpack resolved identifiers
        try:
            response = mistapi.api.v1.sites.devices.listSiteDevices(mh.apisession, site_id, type="all")
            rawdata = getattr(response, "data", [])  # Unwrap data. Default empty
            SiteDeviceExporter._persist_site_devices(rawdata, site_name)  # Persist or tell user empty
        except Exception as e:  # Fetch failed
            logging.error("Error fetching devices for site %s: %s", site_name, e)  # Log the error
            # WHY: preserve operator notice verbatim. Route through logger for capture/redirection.
            logger.error("! Error fetching device data: %s", e)  # Tell the user
