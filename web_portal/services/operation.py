"""Operation execution service for the MistHelper web portal.

Dispatches menu operations in background threads, tracks run state,
captures log output, and publishes SSE events via PortalEventBus.
"""

import logging
import os
import re
import threading
import time
import uuid
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import wait as wait_for_futures
from pathlib import Path  # Resolve output names against the data directory safely.
from typing import Any

from src.foundation.models.operation_outcome import OperationOutcome  # Use handler state before log fallback.
from src.foundation.support.utils.operation_registry import OperationRegistry
from web_portal.services.output_scan import OutputFileScanner

logger = logging.getLogger(__name__)  # Use a module logger so records include this module name.

# The page groups the operations under a readable heading. A number outside
# every range below lands under "Other", which stays correct but less helpful.
# Issue #3082 widened the portal to every safe operation, so the ranges now
# cover the whole registry instead of stopping at menu 89.
CATEGORY_RANGES = [
    (1, 4, "Core Organization"),
    (5, 8, "WebSocket Device Commands"),
    (9, 10, "Packet Captures"),
    (11, 19, "Organization Exports"),
    (20, 28, "Location Exports"),
    (29, 34, "Site Data Exports"),
    (35, 39, "Template Exports"),
    (40, 41, "Statistics & Analytics"),
    (42, 48, "Security & Configuration"),
    (49, 65, "Site Config & Monitoring"),  # Keep the selected-site exports with their related operations.
    (66, 89, "Insights & Diagnostics"),
    (90, 96, "Device Troubleshooting"),
    (188, 208, "Org Administration"),
    (209, 234, "Site Operations"),
    (235, 247, "Counts & Summaries"),
    (248, 268, "Endpoint Explorer"),
    (269, 269, "Network Security Scans"),
    (270, 270, "Marvis Actions"),  # Issue #3299: the Marvis Actions export and bulk resolve.
    (271, 276, "Hygiene Reports"),  # Issue #3616 groups Tier 1 read-only hygiene reports.
    (277, 282, "Health Scorecards"),  # Issue #3617 groups Tier 2 read-only scorecard reports.
    (283, 290, "Diagnostic Utilities"),  # Issue #3618 groups Tier 3 diagnostics and safe reports.
    (294, 304, "Juniper RMA"),  # Juniper access, correlation, lookups, request reads, and asset reads (read-only).
    (307, 307, "AP Warning Reports"),
    (308, 308, "Hygiene Reports"),
]

# Menu numbers whose range gives the wrong category name. Issue #3153.
#
# A menu number records when an operation joined the menu. It does not record
# what the operation does. The ranges above therefore misfiled eight rows, and
# three category names described no operation they held. An operator who opened
# "Packet Captures" found two device inventory exports and no packet capture.
#
# Each entry below states the label the operator reads, so a reviewer can judge
# the destination without opening the menu.
CATEGORY_OVERRIDES = {
    5: "Organization Exports",  # Export E911 report for the organization.
    6: "Insights & Diagnostics",  # Site Config Analysis across every site.
    7: "Insights & Diagnostics",  # Site Inventory Health Analysis across every site.
    8: "Organization Exports",  # Export the full inventory of devices in the organization.
    9: "Organization Exports",  # Export a list of all devices in the organization.
    10: "Organization Exports",  # Export all devices with site and address information.
    40: "Template Exports",  # Export AP template information for the organization.
    41: "Template Exports",  # Export switch template information for the organization.
}

# The safety categories that the portal may run. `OperationRegistry` in
# src/foundation/support/utils/operation_registry.py is the single source of truth for the safety
# category of every operation, and this set is the only gate the portal applies.
#
# Issue #3082: a second bound, DESTRUCTIVE_THRESHOLD, once compared the menu
# number against 90. A menu number states when an operation was added, and it
# states nothing about what the operation does. That bound hid 79 operations
# that the registry calls safe, and it forced an explicit allowlist for menu
# 269. A new safe operation above the bound never appeared, and no test reported
# the absence. The registry verdict now decides alone.
PORTAL_RUNNABLE_CATEGORIES = frozenset({"safe", "interactive_safe"})

# --- Run registry memory caps ----------------------------------------------
# The portal runs as one long-lived Gunicorn worker. Issue #1860 showed that an
# unbounded run registry drives that worker into an out-of-memory kill, and the
# kill can interrupt a write to the data directory. Every cap below is a
# default. An operator raises or lowers a cap with the matching environment
# variable, which deploy/.env.example documents.

# Maximum log entries one run keeps in each of its two log stores.
DEFAULT_RUN_LOG_MAX_ENTRIES = 2000

# Maximum finished runs the registry keeps. An active run never counts here.
DEFAULT_RUN_HISTORY_MAX = 50

# Seconds the registry keeps a finished run. One hour matches the event bus.
DEFAULT_RUN_RETENTION_SECONDS = 3600

# Maximum output file names one run keeps. A per-site export writes one name
# for each site, so a large organization can report thousands of names.
DEFAULT_RUN_OUTPUT_FILES_MAX = 500

# The two states that mark work the portal must never evict.
ACTIVE_RUN_STATUSES = ("pending", "running")

# Seconds shutdown() waits for in-flight runs before it drops the pool.
# Issue #1861: without a bound, a stuck run could hang a restart forever.
DEFAULT_OPERATION_SHUTDOWN_GRACE_SECONDS = 30

# A completed run with no file must still state the empty-result reason.
NO_OUTPUT_REASON_MARKERS = (
    "not found",  # Some selection helpers use this wording for an empty lookup.
    "returned no data",  # Some get-by-id handlers use this explicit API result line.
    "skipping",  # Some optional workflows report an intentional skip.
    "0 ",  # Some summary lines state that zero records were exported.
)
# A missing required answer is not a successful run, even when the handler returned.
# Issue #3168: evaluate these markers before empty-data patterns, because a missing answer is not an empty result.
MISSING_INPUT_MARKERS = (
    "no site selected",  # Site-scoped handlers log this when the portal supplied no site answer.
    "no client input provided",  # Client insight handlers log this when no client answer arrived.
    "no device selected",  # Device insight handlers log this when no device answer arrived.
    "no identifier supplied",  # Get-by-id handlers log this when a required ID is blank.
    "no beacon selected",  # Beacon detail handlers log this when the beacon ID is blank.
    "no value provided",  # Shared identifier prompts log this when a required value is blank.
    "not available in web portal",  # The executor logs this when raw interactive input is required.
    "no org_id available",  # Site and org exporters log this when the organization context is absent.
)

# A handler that catches its own API error still did not produce a successful result.
HANDLED_ERROR_MARKERS = (
    "error fetching",  # Exporters use this wording when an SDK call failed and was caught.
    "failed to",  # Other helpers use this wording for a caught operational failure.
    "could not",  # Prompt and lookup helpers use this wording for an unrecoverable failure.
)

# Prompt helper caches can change during site-scoped operations, but they are not the operation result.
PROMPT_CACHE_OUTPUT_FILES = frozenset({"SiteInventory.csv", "SiteList.csv"})

# Menus 1 and 60 export prompt cache files as their direct results, so they keep those names first.
PROMPT_CACHE_EXPORT_MENUS = frozenset({"1", "60"})


def _read_positive_int_env(name: str, default: int) -> int:
    """Read a positive whole number cap from the environment."""
    raw = os.environ.get(name)  # An unset variable keeps the documented default.
    if raw is None:
        return default  # Return early, because the operator set no override.
    try:
        value = int(raw)  # The operator supplies the cap as a decimal string.
    except ValueError:
        # Report the bad value, because a silent fallback hides an operator mistake.
        logging.warning("Ignoring %s: the value %r is not a whole number", name, raw)
        return default  # Keep the default, because an unusable value must not remove the cap.
    if value < 1:
        # Report the bad value, because a cap below one would discard every record.
        logger.warning("Ignoring %s: the value %d is below the minimum of 1", name, value)
        return default  # Keep the default, because the cap must hold at least one item.
    return value  # Accept the override, because the value is usable.


# --- Parameter Definitions -------------------------------------------------
# Each entry maps a menu number to its category and ordered parameter list.
# param_type: site, device, client, choice, text, number
# depends_on: name of parameter this depends on (for cascading dropdowns)
# device_filter: ap, switch, gateway, all (only for param_type=device)


def _site_param(required: bool = True) -> dict:
    """Build a site-type parameter definition."""
    return {
        "name": "site_id",
        "label": "Site",
        "param_type": "site",
        "required": required,
    }


def _device_param(device_filter: str = "all") -> dict:
    """Build a device-type parameter definition."""
    return {
        "name": "device_id",
        "label": "Device",
        "param_type": "device",
        "required": True,
        "depends_on": "site_id",
        "device_filter": device_filter,
    }


def _text_param(name: str, label: str, **kwargs) -> dict:
    """Build a text-type parameter definition."""
    param = {"name": name, "label": label, "param_type": "text", "required": False}
    param.update(kwargs)
    return param


def _number_param(name: str, label: str, **kwargs) -> dict:
    """Build a number-type parameter definition."""
    param = {"name": name, "label": label, "param_type": "number", "required": False}
    param.update(kwargs)
    return param


def _required_text_param(name: str, label: str, **kwargs) -> dict:
    """Build a required text parameter definition."""
    param = _text_param(name, label, **kwargs)  # Reuse the optional text builder so all text metadata stays uniform.
    param["required"] = True  # Make the Run button wait for the identifier that the API path requires.
    return param  # Return a complete parameter definition for the portal form.


def _choice_param(name: str, label: str, options: list, **kwargs) -> dict:
    """Build a choice-type parameter definition."""
    param = {
        "name": name,
        "label": label,
        "param_type": "choice",
        "required": True,
        "options": options,
    }
    param.update(kwargs)
    return param


def _indexed_options(operation_names: list) -> list:
    """Number a list of operation names the way the chooser prompt numbers them.

    Why:
        ``CountExporter._choose`` and ``SimpleEndpointExporter._choose`` print a
        numbered table and then read one digit. The recorded answer must be that
        digit, so the control stores the position and shows the operation name.

    Args:
        operation_names: The operation names, in the order the chooser prints them.

    Returns:
        One option for each name, whose value is the 1-based position.
    """
    # The chooser numbers its rows from one, so the value must match that origin.
    return [{"value": str(position), "label": name} for position, name in enumerate(operation_names, start=1)]


def _identifier_label(identifier: str) -> str:
    """Return the label that the portal shows for one endpoint identifier."""
    labels = {  # Keep common Mist identifiers readable for a junior operator.
        "site_id": "Site",  # The site selector accepts the site name and resolves the ID.
        "msp_id": "MSP ID",  # The MSP prompt asks for a Mist MSP UUID.
        "org_id": "Organization ID",  # The portal usually resolves this from its active context.
    }
    if identifier in labels:  # Use the curated label when one exists.
        return labels[identifier]  # Return the approved label for this known identifier.
    return identifier.replace("_", " ").title()  # Fall back to a readable title for endpoint-specific IDs.


def _endpoint_family_prompt_parameter(identifier: str) -> dict | None:
    """Build the parameter that answers one endpoint family prompt."""
    if identifier == "org_id":  # The portal application context supplies the organization ID.
        return None  # Do not queue an answer that the handler will not read from input().
    if identifier == "site_id":  # Site prompts use the shared site selector.
        return _site_param()  # Return the existing site control so site labels stay consistent.
    return _required_text_param(  # All remaining endpoint identifiers are typed into CLI prompts.
        identifier,
        _identifier_label(identifier),
        placeholder=f"Enter {_identifier_label(identifier)}",
    )


def _endpoint_family_dynamic_parameters(required: tuple[str, ...]) -> list[dict]:
    """Return the dynamic portal controls for one endpoint operation."""
    parameters = []  # Preserve the prompt order that the exporter table states.
    for identifier in required:  # Convert each required identifier into the prompt the browser must answer.
        parameter = _endpoint_family_prompt_parameter(identifier)  # Build one prompt control when input() reads it.
        if parameter is not None:  # Cached identifiers do not need a queued answer.
            parameters.append(parameter)  # Add only the controls that feed web_input_context.
    return parameters  # Return the controls in exporter order.


def _endpoint_family_choice_options(operations: tuple) -> tuple[list[dict], dict[str, list[dict]]]:
    """Build chooser options and per-choice prompt controls for one endpoint family."""
    from src.operations.exporting.export.endpoint_catalog import (
        menu_text,
    )  # Use the same readable text the CLI chooser prints.

    options = []  # Store the choices that the browser renders.
    dynamic_parameters = {}  # Store the later controls by one-based chooser value.
    for position, operation in enumerate(operations, start=1):  # Match the CLI one-based chooser.
        value = str(position)  # The handler expects this exact digit from the first prompt.
        options.append(  # Add one readable browser option with the exporter contract attached.
            {"value": value, "label": menu_text(operation.operation), "required": list(operation.required)}
        )
        dynamic_parameters[value] = _endpoint_family_dynamic_parameters(operation.required)  # Map later prompts.
    return options, dynamic_parameters  # Return both pieces so one registry entry owns the full model.


def _site_scoped_chooser_options() -> tuple:
    """Return the count and simple-endpoint choices that menus 236 and 261 offer.

    Why:
        Both menus print a table built from a tuple in the exporter module. A
        second copy of those names here would drift the moment either tuple
        changed, and the operator would then pick the wrong operation. Reading
        the tuples keeps one source of truth.

    Returns:
        The count options and the simple-endpoint options, in chooser order.
    """
    # These modules already load when the menu table builds, so the import is
    # resolved by this point and costs nothing extra.
    from src.operations.exporting.export.count_exporter import _SITE_OPS as site_count_ops
    from src.operations.exporting.export.simple_endpoint_exporter import _SITE_OPS as site_endpoint_ops

    count_options = _indexed_options([entry.operation for entry in site_count_ops])  # Menu 236 offers these.
    endpoint_options = _indexed_options([entry.operation for entry in site_endpoint_ops])  # Menu 261 offers these.
    return count_options, endpoint_options


# --- Juniper RMA menus (294 to 304) -------------------------------------------
# Each control below answers one input() prompt of a Juniper workflow, in the
# order that the workflow asks it. The browser sends one answer for every control
# in the form, so a missing or misplaced control moves each later answer to the
# wrong prompt. A workflow reads a blank answer as Enter, so an optional control
# sends an empty string when the operator leaves it blank.
JUNIPER_KEY_KIND_OPTIONS = [  # The two key kinds that the Juniper case reads and the lookup accept.
    {"value": "1", "label": "Request number"},  # Answer 1 selects a request number.
    {"value": "2", "label": "Customer case number"},  # Answer 2 selects a customer case number.
]


def _juniper_key_value_controls() -> dict[str, list[dict[str, object]]]:
    """Return the identifier control that follows each Juniper key kind.

    Why:
        The key kind decides which identifier the workflow asks for next. The form
        shows only the control that matches the chosen kind, so an operator never
        types a case number where a request number belongs.

    Returns:
        One list of controls for each key kind, keyed by the choice value.
    """
    return {  # The keys match JUNIPER_KEY_KIND_OPTIONS, so the chooser finds the right control.
        "1": [_required_text_param("request_number", "Request number", placeholder="Service request number")],
        "2": [_required_text_param("case_number", "Customer case number", placeholder="Customer case number")],
    }


def _juniper_key_kind_param() -> dict[str, object]:
    """Build the chooser that asks for a request number or a customer case number."""
    return _choice_param(  # Required, so Run stays off until the operator picks a key kind.
        "key_kind",  # The control name that the answer is sent under.
        "Key type",  # The label that the operator reads.
        [dict(option) for option in JUNIPER_KEY_KIND_OPTIONS],  # Copy each option so no row shares one list.
        dynamic_parameters=_juniper_key_value_controls(),  # Insert the matching identifier after the chooser.
    )


def _juniper_row(*parameters: dict[str, object]) -> dict[str, object]:
    """Return one interactive registry row whose controls keep the workflow prompt order."""
    return {"category": "interactive", "parameters": list(parameters)}  # The portal sends these answers in order.


def _juniper_rows() -> dict[str, dict[str, object]]:
    """Return the registry rows for the Juniper RMA menus that ask at least one question.

    Why:
        Menus 298, 299, 301, and 302 ask no question, so they keep no row. The portal
        then treats each of them as a menu with no controls, the same as every other
        read-only menu.

    Returns:
        The rows keyed by menu number. Each row lists its controls in prompt order.
    """
    return {  # One row for each menu that prompts, with its controls in prompt order.
        "294": _juniper_row(  # Menu 294 asks for the start date, and then for the end date.
            _text_param("start_date", "Start date (YYYY-MM-DD)", placeholder="Blank for 90 days ago"),
            _text_param("end_date", "End date (YYYY-MM-DD)", placeholder="Blank for today"),
        ),
        "295": _juniper_row(_juniper_key_kind_param()),  # Menu 295 asks the key kind, and then the key value.
        "296": _juniper_row(  # Menu 296 asks the RMA number, the request number, and an optional case number.
            _required_text_param("rma_number", "RMA number", placeholder="RMA number"),
            _required_text_param("request_number", "Service request number", placeholder="Request of the RMA"),
            _text_param("case_number", "Customer case number (optional)", placeholder="Blank to skip"),
        ),
        "297": _juniper_row(  # Menu 297 asks the key, and then an optional note identifier.
            _juniper_key_kind_param(),
            _text_param("note_id", "Note identifier (optional)", placeholder="Blank for every note"),
        ),
        "300": _juniper_row(  # Menu 300 asks the snapshot start and end dates, and both are optional.
            _text_param("start_date", "Snapshot start date (YYYY-MM-DD)", placeholder="Blank for 7 days ago"),
            _text_param("end_date", "Snapshot end date (YYYY-MM-DD)", placeholder="Blank for yesterday"),
        ),
        "303": _juniper_row(  # Menu 303 asks the key, and then an optional RMA number.
            _juniper_key_kind_param(),
            _text_param("rma_number", "RMA number (optional)", placeholder="Blank to skip"),
        ),
        "304": _juniper_row(  # Menu 304 asks for one line of serial numbers, and the line is required.
            _required_text_param("serial_numbers", "Serial numbers", placeholder="Separate with commas or spaces"),
        ),
    }


def _build_registry() -> dict:
    """Build the full PARAMETER_REGISTRY mapping."""
    registry = {}

    # --- Simple site-only operations (1 prompt: site) ---
    site_only_menus = [
        "31",
        "32",
        "66",  # Menu 66 prompts for a site through SiteExportUtils._export_data.
        "68",  # Menu 68 prompts for a site through SiteExportUtils._export_data.
        "70",
        "71",
        "84",
        "210",  # Menu 210 prompts for a site before it can read assets of interest.
        "213",  # Menu 213 prompts for a site before it can read the application list.
        "224",  # Menu 224 prompts for a site before it can search rogue events.
        # Issues #3179, #3151, and #3152. Each row below reaches exactly one
        # site prompt in its call graph, offered no control, and failed every
        # run of the full sweep with "No site selected". The operation printed
        # all 143 sites to the log, read a closed input stream, and gave up.
        "60",  # SiteDeviceExporter.devices
        "61",  # SiteDeviceExporter.device_stats
        "65",  # SiteClientExporter.clients
        "77",  # SiteAnomalyExporter.anomaly_events
        "92",  # PromptUtils.select_site_with_logging
        "93",  # InteractiveDisplayUtils.site_inventory
        "198",  # SiteWanUsageExporter.wan_usages
        "200",  # SiteGuestAuthorizationExporter.guest_authorization
        "201",  # SiteMistEdgeEventsExporter.mist_edge_events
        "202",  # SiteNacClientEventsExporter.nac_client_events
        "214",  # SiteSystemEventsExporter.system_events
        "215",  # SiteSearchExporter.alarms
        "216",  # SiteSearchExporter.assets
        "217",  # SiteSearchExporter.bgp_stats
        "218",  # SiteSearchExporter.calls
        "219",  # SiteSearchExporter.skyatp_events
        "220",  # SiteSearchExporter.wireless_client_events
        "221",  # SiteSearchExporter.wan_clients
        "222",  # SiteSearchExporter.device_events
        "223",  # SiteSearchExporter.devices
        "225",  # SiteSearchExporter.ospf_stats
        "226",  # SiteSearchExporter.device_last_configs
        "227",  # SiteSearchExporter.device_config_history
        "228",  # SiteSearchExporter.discovered_switches
        "244",  # SiteSearchExporter.service_path_events
        "257",  # SiteSearchExporter.nac_clients
        "258",  # SiteOtherDeviceEventsExporter.other_device_events
        # These rows use the site answer before optional prompts.
        "64",  # SiteClientExporter.wifi_clients
        "67",  # SiteConfigExporter.maps
        "82",  # SiteExportUtils.switches_metrics
        "83",  # SiteExportUtils.beacons_stats
        "197",  # ClientPacketCaptureDownloader.run
        "199",  # SiteWebhookDeliveriesExporter.deliveries
        "203",  # SiteClientExporter.wan_client_events
    ]
    for menu in site_only_menus:
        registry[menu] = {
            "category": "interactive",
            "parameters": [_site_param()],
        }

    switch_parameter = _device_param("switch")
    switch_parameter["label"] = "Switch"
    registry["63"] = {
        "category": "interactive",
        "parameters": [_site_param(), switch_parameter],
    }  # The actual VC handler requires the site answer before the switch answer.

    # Each row below reaches a site prompt and then one or more identifier
    # prompts that reject an empty answer. A site control alone let the run
    # start and then abort at the identifier prompt, so the portal reported a
    # complete run that wrote nothing. Issues #3181 and #3184 recorded that
    # silent abort. Every prompt now owns a control, in prompt order.
    registry["211"] = {  # Menu 211 reads one asset filter by its identifier.
        "category": "interactive",  # The portal must collect both values before Run.
        "parameters": [
            _site_param(),  # Answer the site prompt the handler reads first.
            _required_text_param(  # Answer the asset filter prompt that rejects an empty value.
                "assetfilter_id", "Asset Filter ID", placeholder="Mist asset filter UUID"
            ),
        ],
    }
    registry["212"] = {  # Menu 212 reads one asset by its identifier.
        "category": "interactive",  # The portal must collect both values before Run.
        "parameters": [
            _site_param(),  # Answer the site prompt the handler reads first.
            _required_text_param(  # Answer the asset prompt that rejects an empty value.
                "asset_id", "Asset ID", placeholder="Mist asset UUID"
            ),
        ],
    }
    registry["246"] = {  # Menu 246 troubleshoots one call for one client meeting.
        "category": "interactive",  # The portal must collect all three values before Run.
        "parameters": [
            _site_param(),  # Answer the site prompt the handler reads first.
            _required_text_param(  # Answer the client MAC prompt that rejects an empty value.
                "client_mac", "Client MAC", placeholder="98:3a:78:ea:4a:44"
            ),
            _required_text_param(  # Answer the meeting prompt that rejects an empty value.
                "meeting_id", "Meeting ID", placeholder="Meeting UUID"
            ),
        ],
    }

    # Menus 229, 236, and 261 each reach a plain prompt BEFORE the site prompt.
    # A site control alone would send the site name to that first prompt and
    # leave the site prompt reading a closed stream, so the run would still
    # fail. Each row therefore declares its first answer first, then the site.
    # Issue #3196 recorded this ordering requirement.
    count_options, endpoint_options = _site_scoped_chooser_options()  # Read both chooser tables once.

    registry["229"] = {  # Menu 229 searches zone sessions for one site.
        "category": "interactive",  # The portal must collect both answers before Run.
        "parameters": [
            _choice_param(  # Answer the zone type prompt the handler reads first.
                "zone_type",
                "Zone Type",
                [
                    {"value": "zones", "label": "zones"},  # The SDK path accepts this value.
                    {"value": "rssizones", "label": "rssizones"},  # The SDK path accepts this value.
                ],
                default="zones",  # The prompt uses the same default for an empty answer.
            ),
            _site_param(),  # Answer the site prompt the handler reads second.
        ],
    }
    registry["236"] = {  # Menu 236 runs one site-scoped count operation.
        "category": "interactive",  # The portal must collect both answers before Run.
        "parameters": [
            _choice_param("count_operation", "Count Operation", count_options),  # The chooser reads this digit first.
            _site_param(),  # Answer the site prompt the handler reads second.
        ],
    }
    registry["261"] = {  # Menu 261 runs one site-scoped simple read endpoint.
        "category": "interactive",  # The portal must collect both answers before Run.
        "parameters": [
            _choice_param("endpoint_operation", "Endpoint", endpoint_options),  # The chooser reads this digit first.
            _site_param(),  # Answer the site prompt the handler reads second.
        ],
    }

    # --- Site + device (all types) ---
    site_device_all_menus = ["72", "74", "78", "80", "81", "85", "94", "96"]
    for menu in site_device_all_menus:
        registry[menu] = {
            "category": "interactive",
            "parameters": [_site_param(), _device_param("all")],
        }

    # --- Site + gateway ---
    registry["73"] = {
        "category": "interactive",
        "parameters": [_site_param(), _device_param("gateway")],
    }
    registry["95"] = {
        "category": "interactive",
        "parameters": [_site_param(), _device_param("gateway")],
    }

    registry["75"] = {  # Menu 75 asks for a site and then one client.
        "category": "interactive",  # The portal must render input controls before Run.
        "parameters": [
            _site_param(),  # Answer the site prompt that the handler reads first.
            {
                "name": "client_mac",  # Match the client selector name used by the browser form.
                "label": "Client",  # Show the operator the required client choice.
                "param_type": "client",  # Load clients after the site choice is known.
                "required": True,  # A client insight export cannot run without a client.
                "depends_on": "site_id",  # Keep the client selector scoped to the selected site.
            },
        ],
    }

    registry["76"] = {  # Menu 76 asks for a site and then one device.
        "category": "interactive",  # The portal must render input controls before Run.
        "parameters": [_site_param(), _device_param("all")],  # Answer the site and device prompts.
    }

    registry["87"] = {  # Menu 87 asks only for the site before it exports gateway HA data.
        "category": "interactive",  # The portal must render the one prompt that the handler reaches.
        "parameters": [_site_param()],  # Answer the single site prompt and do not ask stale device questions.
    }

    registry["88"] = {  # Menu 88 asks for one AP model number after it prints the model table.
        "category": "interactive",  # The portal must feed exactly one answer to the raw prompt.
        "parameters": [
            _number_param(  # Answer the numbered model prompt without stale site or device selectors.
                "ap_model_number",
                "AP Model Number",
                required=True,
                default="1",
                min_value=1,
                placeholder="Enter 1 to use the first model, or use SSH to view the model table",
            ),
        ],
    }

    # --- Client operations ---
    # Menus 69 and 86 once carried a client control as well. Neither handler
    # asks for a client. SiteConfigExporter.wlans exports the WLAN list of a
    # site, and current_channel_planning reads the RRM plan of a site. Each
    # reaches one site prompt and stops. The extra control forced the operator
    # to answer a question the operation never asks, and the client list was
    # empty for most sites, so the Run control never became usable. Issue #3191
    # recorded that blocked state.
    registry["69"] = {  # Menu 69 exports the WLAN list of one site.
        "category": "interactive",  # The portal must render the site control before Run.
        "parameters": [_site_param()],  # Answer the single site prompt the handler reaches.
    }
    registry["86"] = {  # Menu 86 exports the RRM channel and power plan of one site.
        "category": "interactive",  # The portal must render the site control before Run.
        "parameters": [_site_param()],  # Answer the single site prompt the handler reaches.
    }

    registry["209"] = {  # Menu 209 asks for raw identifiers, not a site name.
        "category": "interactive",  # The portal must block Run until both identifiers exist.
        "parameters": [
            _required_text_param("site_id", "Site ID", placeholder="Mist site UUID"),  # API path site identifier.
            _required_text_param(  # Build the required beacon identifier control.
                "beacon_id", "Beacon ID", placeholder="Mist beacon UUID"  # API path beacon identifier.
            ),
        ],
    }

    # Issue #3299: menu 270 asks up to seven questions, and the controls below
    # follow that prompt order. Modes 1, 2, and 4 read the first three answers
    # only, and the input queue drops the rest when the run ends. Mode 3 reads
    # all seven when a verified resolve has a joined alarm. Issue #3342 adds
    # mode 4, the report of the closed actions. Issue #3357 adds the optional
    # alarm acknowledge confirmation as the last control.
    # The subcategory values use the category/subcategory pair, because the
    # categories ap and gateway both hold the subcategory key non_compliant.
    from src.mist.intelligence.marvis.actions.model import (
        CATEGORY_NAMES,  # Read the category names that the CLI table shows.
        RESOLUTION_CODES,  # Read the four codes in the order of the Mist UI.
        TOPIC_NAMES,  # Read the subcategory names that the CLI table shows.
    )

    registry["270"] = {  # Menu 270 exports or resolves the Marvis Actions of one topic set.
        "category": "interactive",  # The portal must render the seven controls before Run.
        "parameters": [
            _choice_param(  # Answer prompt 1, the mode.
                "marvis_mode",  # Name the control for the mode prompt.
                "Mode",  # Show a short label above the list.
                [  # Offer the four modes with the words that the CLI prompt uses.
                    {"value": "1", "label": "1 - Export every Marvis Action (report only)"},  # Read only.
                    {"value": "2", "label": "2 - Export the open Marvis Actions (report only)"},  # Read only.
                    {"value": "3", "label": "3 - Resolve the open Marvis Actions (changes Mist)"},  # Writes a status.
                    {"value": "4", "label": "4 - Export the closed Marvis Actions (report only)"},  # Read only.
                ],
                default="1",  # Preselect the report, because it changes nothing.
            ),
            _choice_param(  # Answer prompt 2, the category.
                "marvis_category",  # Name the control for the category prompt.
                "Category",  # Show a short label above the list.
                [{"value": "all", "label": "All categories"}]  # Offer every category first.
                + [  # Offer each category key, sorted like the CLI table.
                    {"value": key, "label": f"{name} ({key})"}  # Show the Mist UI name and the key.
                    for key, name in sorted(CATEGORY_NAMES.items())  # Keep the order of the CLI table.
                ],
                default="all",  # Preselect every category, like the blank CLI answer.
            ),
            _choice_param(  # Answer prompt 3, the subcategory.
                "marvis_subcategory",  # Name the control for the subcategory prompt.
                "Subcategory",  # Show a short label above the list.
                [{"value": "all", "label": "All subcategories of the selected categories"}]  # Offer all first.
                + [  # Offer each category/subcategory pair, sorted like the CLI table.
                    {  # Build one option for one topic.
                        "value": f"{category}/{symptom}",  # Send the pair, which names one topic only.
                        "label": f"{CATEGORY_NAMES[category]} - {name} ({category}/{symptom})",  # Show both names.
                    }
                    for (category, symptom), name in sorted(TOPIC_NAMES.items())  # Keep the CLI table order.
                ],
                default="all",  # Preselect every subcategory, like the blank CLI answer.
            ),
            _choice_param(  # Answer prompt 4, the resolution code. Only mode 3 reads it.
                "marvis_resolution_code",  # Name the control for the resolution code prompt.
                "Resolution Code (mode 3 only)",  # Tell the operator that the report modes skip it.
                [  # Offer the four codes in the order of the Mist UI.
                    {"value": code.key, "label": f"{code.name} ({code.key})"}  # Show the Mist UI text and the key.
                    for code in RESOLUTION_CODES  # Keep the order of the Mist UI.
                ],
                default=RESOLUTION_CODES[0].key,  # Preselect the suggested code, like the Mist UI.
                required=False,  # Let a report run start without a code.
            ),
            _text_param(  # Answer prompt 5, the comment. Only mode 3 reads it.
                "marvis_comment",  # Name the control for the comment prompt.
                "Comment (mode 3 only)",  # Tell the operator that the report modes skip it.
                placeholder="Required for the code nonsuggested. Up to 1000 characters.",  # State the rule.
            ),
            _text_param(  # Answer prompt 6, the typed confirmation. Only mode 3 reads it.
                "marvis_confirmation",  # Name the control for the confirmation prompt.
                "Confirmation (mode 3 only)",  # Tell the operator that the report modes skip it.
                placeholder=(  # State the typed answer, and state how a blank answer shows the count.
                    "Type RESOLVE and the count, for example RESOLVE 12. "  # The exact form that the check accepts.
                    "Leave it blank to see the count."  # A blank answer logs the preview and the count.
                ),
            ),
            _text_param(  # Answer prompt 7, the optional alarm acknowledge guard. Only mode 3 can read it.
                "marvis_alarm_ack_confirmation",  # Name the control for the second destructive confirmation.
                "Alarm Acknowledge Confirmation (mode 3 only)",  # Tell the operator what this value controls.
                placeholder=(  # State the exact answer and the safe blank default.
                    "Type ACKNOWLEDGE and the alarm count, for example ACKNOWLEDGE 12. "
                    "Leave it blank to skip the alarm acknowledge step."
                ),
            ),
        ],
    }

    registry["288"] = {  # Menu 288 asks whether to write SSR registration commands to a file.
        "category": "interactive",  # The portal must send the y/N answer before Run.
        "parameters": [
            _choice_param(  # Answer the file-write prompt exactly as the console prompt expects.
                "ssr_registration_write",  # Name the control for the optional file write.
                "Write registration commands to data/SsrRegistrationCommands.txt?",  # Show the protected action.
                [
                    {"value": "N", "label": "No"},  # Keep the safe default from the console prompt.
                    {"value": "y", "label": "Yes"},  # Send the only answer that approves the file write.
                ],
                default="N",  # Preselect the safe answer because the text can include a live code.
            ),
        ],
    }

    from src.mist.intelligence.reports.client_fingerprint_census.model import (
        DISTINCT_FIELDS,
    )  # Read the OpenAPI field list.

    registry["289"] = {  # Menu 289 asks for one site and one distinct field.
        "category": "interactive",  # The portal must collect both answers before Run.
        "parameters": [
            _site_param(),  # Answer the site prompt the handler reads first.
            _choice_param(  # Answer the distinct-field prompt with the one-based menu number.
                "client_fingerprint_distinct",  # Name the control for the grouping field.
                "Distinct Field",  # Show the OpenAPI field purpose to the operator.
                [
                    {"value": str(position), "label": field_name}  # Match the console prompt numbering.
                    for position, field_name in enumerate(DISTINCT_FIELDS, start=1)  # Preserve prompt order.
                ],
            ),
        ],
    }

    # --- CLI-only operations ---
    registry["62"] = {
        "category": "cli_only",
        "parameters": [],
        "cli_only_message": (
            "Interactive troubleshooting requires multi-step keyboard input. " "Use SSH access on port 2200."
        ),
    }
    registry["79"] = {
        "category": "cli_only",
        "parameters": [],
        "cli_only_message": (
            "Interactive CLI shell requires persistent keyboard input. " "Use SSH access on port 2200."
        ),
    }
    # Menu 241 starts a metrics server that serves until an operator stops it.
    # A browser run held a worker thread until the request timed out, then
    # reported "Operation requires interactive input". That message named the
    # wrong cause, and the run wasted a thread the portal needs for real work.
    # Issue #3182 recorded the misleading failure.
    registry["241"] = {  # Menu 241 serves Mist Cloud health on port 8057.
        "category": "cli_only",  # The portal hides Run and explains the reason instead.
        "parameters": [],  # A server takes no operator answer, so it needs no control.
        "cli_only_message": (  # Name the port and the start path the operator should use.
            "This operation starts a long-running metrics server on port 8057 and serves "
            "until you stop it. A browser run cannot host it. Start it with the "
            "--metrics-gateway flag, or use SSH access on port 2200."
        ),
    }

    # --- Issue #3230 required plain prompts and endpoint family explorers ---
    from src.operations.exporting.export.count_exporter import (
        _MSP_OPS as msp_count_ops,
    )  # Read the MSP chooser source of truth.
    from src.operations.exporting.export.count_exporter import (
        _ORG_OPS as org_count_ops,
    )  # Read the org chooser source of truth.
    from src.operations.exporting.export.endpoint_family_exporter import (
        _MSP_DETAIL_OPS as msp_detail_ops,
    )  # Read menu 267 table.
    from src.operations.exporting.export.endpoint_family_exporter import (
        _ORG_DETAIL_OPS as org_detail_ops,
    )  # Read menu 266 table.
    from src.operations.exporting.export.endpoint_family_exporter import (
        _OTHER_DETAIL_OPS as other_detail_ops,
    )  # Read menu 268 table.
    from src.operations.exporting.export.endpoint_family_exporter import (
        _SITE_DETAIL_OPS as site_detail_ops,
    )  # Read menu 265 table.
    from src.operations.exporting.export.endpoint_family_exporter import (
        _SITE_MAP_OPS as site_map_ops,
    )  # Read menu 264 table.
    from src.operations.exporting.export.endpoint_family_exporter import (
        _SITE_SLE_OPS as site_sle_ops,
    )  # Read menu 263 table.
    from src.operations.exporting.export.simple_endpoint_exporter import (
        _MSP_OPS as msp_endpoint_ops,
    )  # Read the MSP endpoint table.
    from src.operations.exporting.export.simple_endpoint_exporter import (
        _NONE_OPS as global_endpoint_ops,
    )  # Read the global endpoint table.
    from src.operations.exporting.export.simple_endpoint_exporter import (
        _ORG_OPS as org_endpoint_ops,
    )  # Read the org endpoint table.

    org_count_options = _indexed_options([entry.operation for entry in org_count_ops])  # Match menu 235 chooser order.
    msp_count_options = _indexed_options([entry.operation for entry in msp_count_ops])  # Match menu 237 chooser order.
    global_endpoint_options = _indexed_options(  # Build menu 259 choices from the exporter table.
        [entry.operation for entry in global_endpoint_ops]
    )
    org_endpoint_options = _indexed_options([entry.operation for entry in org_endpoint_ops])  # Match menu 260 order.
    msp_endpoint_options = _indexed_options([entry.operation for entry in msp_endpoint_ops])  # Match menu 262 order.
    endpoint_family_tables = {  # Map each endpoint family menu to its source table.
        "263": site_sle_ops,  # Site SLE endpoints ask for SLE scope identifiers after choice.
        "264": site_map_ops,  # Site map endpoints ask for map and site identifiers after choice.
        "265": site_detail_ops,  # Site detail endpoints ask for site and endpoint identifiers after choice.
        "266": org_detail_ops,  # Organization detail endpoints use context org and later identifiers.
        "267": msp_detail_ops,  # MSP detail endpoints ask for MSP identifiers after choice.
        "268": other_detail_ops,  # Other endpoints range from global to single identifier prompts.
    }

    registry["235"] = {  # Menu 235 asks for an org count operation before it uses the cached org.
        "category": "interactive",  # The portal can run this row after it records the chooser answer.
        "parameters": [
            _choice_param("count_operation", "Count Operation", org_count_options),  # Answer the required chooser.
        ],
    }
    registry["237"] = {  # Menu 237 asks for an MSP count operation and then an MSP identifier.
        "category": "interactive",  # The portal can run this row after both required answers exist.
        "parameters": [
            _choice_param("count_operation", "Count Operation", msp_count_options),  # Answer the required chooser.
            _required_text_param("msp_id", "MSP ID", placeholder="Mist MSP UUID"),  # Answer the required MSP prompt.
        ],
    }
    registry["238"] = {  # Menu 238 asks for an MSP identifier before it lists MSP licenses.
        "category": "interactive",  # The portal must collect the MSP identifier before Run is enabled.
        "parameters": [
            _required_text_param("msp_id", "MSP ID", placeholder="Mist MSP UUID"),  # Answer the required MSP prompt.
        ],
    }
    registry["242"] = {  # Menu 242 asks for the SSID and aborts when the answer is empty.
        "category": "interactive",  # The portal must collect the SSID before Run is enabled.
        "parameters": [
            _required_text_param("ssid", "SSID", placeholder="Production Wi-Fi"),  # Answer the required SSID prompt.
        ],
    }
    registry["247"] = {  # Menu 247 verifies an email change token from a Mist email.
        "category": "interactive",  # The portal must collect the token before Run is enabled.
        "parameters": [
            _required_text_param(  # Answer the token prompt without echoing the token meaning in logs.
                "email_change_token", "Email Change Token", placeholder="Token from the Mist email"
            ),
        ],
    }
    registry["259"] = {  # Menu 259 asks which global endpoint to export.
        "category": "interactive",  # The portal can run this row after it records the chooser answer.
        "parameters": [
            _choice_param("endpoint_operation", "Endpoint", global_endpoint_options),  # Answer the required chooser.
        ],
    }
    registry["260"] = {  # Menu 260 asks which org endpoint to export before it uses the cached org.
        "category": "interactive",  # The portal can run this row after it records the chooser answer.
        "parameters": [
            _choice_param("endpoint_operation", "Endpoint", org_endpoint_options),  # Answer the required chooser.
        ],
    }
    registry["91"] = {  # Menu 91 accepts a table index in the CLI and a manufacturer name in the portal.
        "category": "interactive",  # The portal can run this row after it collects the optional filter.
        "parameters": [
            _text_param(  # An empty answer keeps the complete manufacturer report.
                "manufacturer",
                "Manufacturer (optional)",
                answer_context="manufacturer_report_selection",
            ),
        ],
    }
    registry["195"] = {  # Menu 195 needs controls built from the current data directory.
        "category": "interactive",  # The portal can run the audit after it validates current choices.
        "parameters": [],
    }
    registry["262"] = {  # Menu 262 asks which MSP endpoint to export and then asks for an MSP identifier.
        "category": "interactive",  # The portal can run this row after both required answers exist.
        "parameters": [
            _choice_param("endpoint_operation", "Endpoint", msp_endpoint_options),  # Answer the required chooser.
            _required_text_param("msp_id", "MSP ID", placeholder="Mist MSP UUID"),  # Answer the required MSP prompt.
        ],
    }
    for menu, operations in endpoint_family_tables.items():  # These families ask different prompts per choice.
        options, dynamic_parameters = _endpoint_family_choice_options(operations)  # Build the per-choice model.
        registry[menu] = {  # Return the row to the browser after the dynamic prompt model exists.
            "category": "interactive",  # The portal can now collect the selected operation's prompts.
            "parameters": [
                _choice_param(  # First answer the chooser prompt that selects the endpoint operation.
                    "endpoint_operation",
                    "Endpoint",
                    options,
                    dynamic_parameters=dynamic_parameters,
                )
            ],
        }

    registry.update(_juniper_rows())  # Add the Juniper RMA rows for menus 294 to 304.
    return registry


PARAMETER_REGISTRY = _build_registry()


class OperationExecutor:
    """Execute MistHelper menu operations in background threads.

    Tracks OperationRun state, captures stdout/log output,
    and publishes real-time SSE events via the event bus.
    """

    def __init__(
        self,
        menu_actions: dict,
        apisession: Any | None,
        org_id: str | None,
        event_bus: Any | None,
    ):
        """Initialize with shared MistHelper dependencies."""
        self._menu_actions = menu_actions
        self._apisession = apisession
        self._org_id = org_id
        self._event_bus = event_bus
        self._runs = {}
        self._lock = threading.Lock()
        self._sequence = 0  # A rising number orders the runs when the clock repeats a value.
        self._legacy_no_output_fallback_count = 0  # Count handlers that still use empty-result log markers.
        self._shutdown_done = False  # Guards shutdown(), so a repeat call is a safe no-op.
        self._configure_limits()  # Read the caps once, so every run shares one setting.
        cpu_count = os.cpu_count() or 2
        max_workers = max(1, cpu_count - 1)
        logger.info("Operation pool: %d workers (CPUs detected: %d)", max_workers, cpu_count)
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="op")

    def _configure_limits(self) -> None:
        """Read the run registry memory caps from the environment."""
        logger.info("Reading the web portal run registry memory caps")  # Log before the read.
        # Each cap reads one variable and falls back to the documented default.
        self._log_max_entries = _read_positive_int_env("PORTAL_RUN_LOG_MAX_ENTRIES", DEFAULT_RUN_LOG_MAX_ENTRIES)
        self._history_max = _read_positive_int_env("PORTAL_RUN_HISTORY_MAX", DEFAULT_RUN_HISTORY_MAX)
        self._retention_seconds = _read_positive_int_env("PORTAL_RUN_RETENTION_SECONDS", DEFAULT_RUN_RETENTION_SECONDS)
        self._output_files_max = _read_positive_int_env("PORTAL_RUN_OUTPUT_FILES_MAX", DEFAULT_RUN_OUTPUT_FILES_MAX)
        # Read the shutdown grace period, so shutdown() honors an operator override.
        self._shutdown_grace_seconds = _read_positive_int_env(
            "PORTAL_OPERATION_SHUTDOWN_GRACE_SECONDS", DEFAULT_OPERATION_SHUTDOWN_GRACE_SECONDS
        )
        # Record the result, so an operator can confirm the caps the portal applied.
        logger.debug(
            "Run caps: %d log entries, %d finished runs, %d seconds of retention, %d output files, "
            "%d second shutdown grace period",
            self._log_max_entries,
            self._history_max,
            self._retention_seconds,
            self._output_files_max,
            self._shutdown_grace_seconds,
        )

    def start_operation(self, menu_number: str, parameters: dict) -> dict:
        """Validate and start an operation in a background thread."""
        error = self._validate_operation(menu_number)
        if error:
            return error
        context_answers, error = self._prepare_context_answers(menu_number, parameters)
        if error:
            return error
        if context_answers is not None:
            parameters = {**parameters, "input_context_answers": context_answers}
        conflict = self._check_conflict(menu_number)
        if conflict:
            return conflict
        run = self._create_run(menu_number)
        # Keep the future, so shutdown() can wait for this run before it closes the pool.
        run["_future"] = self._pool.submit(self._execute_operation, run, parameters)
        return self._run_to_dict(run)

    def get_run_status(self, run_id: str) -> dict | None:
        """Return current status of a specific operation run."""
        with self._lock:
            run = self._runs.get(run_id)
        if run is None:
            return None
        return self._run_to_dict(run)

    def get_active_runs(self) -> list:
        """Return list of currently running operations."""
        with self._lock:
            return [self._run_to_summary(run) for run in self._runs.values() if run["status"] in ACTIVE_RUN_STATUSES]

    def stop_operation(self, run_id: str) -> dict:
        """Request graceful stop of a running operation.

        Creates the ``stop_loop.txt`` sentinel file that loop-style
        operations (Menu 75/76) check between iterations.  Also marks
        the run as ``failed`` so that ``_check_conflict`` no longer
        blocks a fresh start of the same menu number.

        Returns:
            Dict with status message or error.
        """
        with self._lock:
            run = self._runs.get(run_id)
        if run is None:
            return {"error": "Run not found"}
        if run["status"] not in ACTIVE_RUN_STATUSES:
            return {"error": "Operation is not running"}
        run["_stop_requested"] = True
        self._update_status(run, "failed", 100)
        run["error_message"] = "Stopped by user"
        try:
            stop_path = os.path.join(os.getcwd(), "stop_loop.txt")
            with open(stop_path, "w", encoding="utf-8") as fh:
                fh.write("stop requested by web portal\n")
            logger.info("Stop signal sent for run %s (stop_loop.txt created)", run_id)
        except OSError as exc:
            logging.warning("Could not create stop_loop.txt: %s", exc)
        return {"status": "stop_requested", "run_id": run_id}

    def shutdown(self, grace_seconds: float | None = None) -> None:
        """Wait for in-flight runs, then shut down the worker pool.

        A second call is a no-op. A duplicate shutdown signal, or a
        duplicate call from a test, must not raise or repeat the work.
        """
        with self._lock:
            if self._shutdown_done:  # A prior call already drained the pool, so skip the repeat work.
                logger.debug("Operation pool already shut down, skipping repeat call")
                return
            self._shutdown_done = True  # Mark shutdown first, so a second call returns above.
            # Collect only the futures still in flight, so a finished run is not awaited again.
            pending: list[Future] = [
                run["_future"]
                for run in self._runs.values()
                if run.get("_future") is not None and not run["_future"].done()
            ]
        # Fall back to the configured default, so a caller need not pass a value.
        wait_seconds = self._shutdown_grace_seconds if grace_seconds is None else grace_seconds
        logger.info(
            "Stopping the operation pool: %d run(s) in flight, %s second grace period", len(pending), wait_seconds
        )
        # Bound the wait, so one stuck run cannot hang the whole shutdown path.
        done, not_done = wait_for_futures(pending, timeout=wait_seconds)
        if not_done:
            # Warn, because an operator must know a run did not finish before the pool closed.
            logger.warning("Operation pool shutdown: %d run(s) still in flight after the grace period", len(not_done))
        self._pool.shutdown(wait=False)  # Release the worker threads now, the wait above already bounded the delay.
        logger.info("Operation pool stopped: %d of %d run(s) finished cleanly", len(done), len(pending))

    def build_category_list(self, menu_actions: dict) -> list:
        """Build category rows with one INFO action and a DEBUG count summary."""
        logger.info("Portal builds the operation category list")
        categories = {}
        refused = 0
        for key, value in menu_actions.items():
            if not self._is_portal_runnable(key):  # One rule for the page and the run gate.
                refused += 1
                continue
            num = self._parse_menu_number(key)  # Safe here, because the gate proved the key parses.
            category = self._get_category(num)
            desc = value.title  # Use the named menu row instead of legacy tuple positions.
            reg_entry = PARAMETER_REGISTRY.get(key)
            op_category = reg_entry["category"] if reg_entry else "non_interactive"
            if category not in categories:
                categories[category] = []
            row = {
                "menu_number": key,
                "description": desc,
                "category": op_category,
            }
            if category == "Work In Progress":
                row["work_in_progress"] = True  # Guidance follows the displayed category, not run permission.
            categories[category].append(row)
        for operations in categories.values():
            # Sort by the numeric value, not the text. Text order puts "10"
            # before "9", and the page showed an operator a shuffled list.
            operations.sort(key=lambda op: self._parse_menu_number(op["menu_number"]))
        logger.debug("Portal operation list: listed=%d refused=%d", len(menu_actions) - refused, refused)
        return [{"name": name, "operations": ops} for name, ops in sorted(categories.items(), key=lambda x: x[0])]

    def get_operation_parameters(self, menu_number: str) -> dict | None:
        """Return parameter requirements for an operation."""
        if menu_number not in self._menu_actions:
            return None
        value = self._menu_actions[menu_number]
        desc = value.title  # Use the named menu row instead of legacy tuple positions.
        entry = PARAMETER_REGISTRY.get(menu_number)
        if entry is not None:
            parameter_list = entry.get("parameters", [])
            if menu_number == "195":
                parameter_list = self._address_audit_parameters()
            result = {
                "menu_number": menu_number,
                "description": desc,
                "category": entry.get("category", "interactive"),
                "parameters": parameter_list,
            }
            if "cli_only_message" in entry:
                result["cli_only_message"] = entry["cli_only_message"]
            return result
        return {
            "menu_number": menu_number,
            "description": desc,
            "category": "non_interactive",
            "parameters": [],
        }

    @staticmethod
    def _address_audit_files() -> list[Path]:
        """Return current CSV and TSV files that menu 195 can select."""
        data_directory = Path.cwd() / "data"  # Match the audit operation's data directory.
        return sorted(  # Keep option order stable between the form and its validation.
            path for pattern in ("*.csv", "*.tsv") for path in data_directory.glob(pattern) if path.is_file()
        )

    @staticmethod
    def _address_audit_file_options(files: list[Path], include_skip: bool = False) -> list[dict]:
        """Build safe browser options from file basenames, never from submitted paths."""
        options = [{"value": f"file:{path.name}", "label": path.name} for path in files]
        if include_skip:
            options.insert(0, {"value": "", "label": "Skip"})
        return options

    def _address_audit_parameters(self, *, bind_primary: bool = False) -> list[dict]:
        """Bind a sole file at submission without adding a choice to the operator form."""
        files = self._address_audit_files()  # Use one listing for both choices and the automatic default.
        if not files:  # No form answer can identify a file that arrives later.
            return []
        options = self._address_audit_file_options(files)  # Keep paths out of the submitted values.
        parameters = []
        if bind_primary or len(files) > 1:  # A queued run always needs the original basename.
            parameters.append(
                _choice_param(
                    "primary_csv",
                    "Primary CSV",
                    options,
                    default=options[0]["value"] if len(files) == 1 else "",  # Never guess between candidates.
                    answer_context="address_audit_csv_pick",
                )
            )
        parameters.append(
            _choice_param(
                "authority_csv",
                "Authority CSV (optional)",
                self._address_audit_file_options(files, include_skip=True),
                required=False,
                answer_context="address_audit_business_csv_pick",
            )
        )
        parameters.extend(self._address_audit_followup_parameters())
        return parameters

    @staticmethod
    def _address_audit_followup_parameters() -> list[dict]:
        """Describe the prompts that follow the optional authority file."""
        parameters = []
        if not os.environ.get("BUSINESS_NAME", "").strip():
            parameters.append(
                _text_param(
                    "business_name",
                    "Business name (optional)",
                    answer_context="address_audit_business_name",
                )
            )
        parameters.extend(
            [
                _choice_param(
                    "post_table_action",
                    "After the audit",
                    [
                        {"value": "1", "label": "Save report"},
                        {"value": "q", "label": "Quit"},
                    ],
                    default="q",
                    answer_context="address_audit_post_table",
                ),
                _choice_param(
                    "write_back",
                    "Write corrections to Mist",
                    [
                        {"value": "n", "label": "No (use the CLI to write corrections)"},
                    ],
                    default="n",
                    answer_context="address_audit_writeback_gate",
                ),
            ]
        )
        return parameters

    def _prepare_context_answers(self, menu_number: str, parameters: dict) -> tuple[dict | None, dict | None]:
        """Validate browser answers for menus whose prompt order can change."""
        if menu_number not in {"91", "195"}:
            return None, None
        if "input_answers" in parameters:
            return None, {"error": f"Menu {menu_number} requires prompt-context answers"}
        controls = self._context_answer_controls(menu_number)
        received = parameters.get("input_context_answers", {})
        if not isinstance(received, dict):
            return None, {"error": "Prompt answers must be an object"}
        unknown = set(received) - set(controls)
        if unknown:
            return None, {"error": f"Unknown prompt answer: {sorted(unknown)[0]}"}
        return self._normalize_context_answers(controls, received)

    def _context_answer_controls(self, menu_number: str) -> dict[str, dict]:
        """Index live portal controls by the prompt context they answer."""
        if menu_number == "195":  # A worker cannot safely repeat the automatic choice after a queue delay.
            parameters = self._address_audit_parameters(bind_primary=True)
        else:
            details = self.get_operation_parameters(menu_number) or {}  # Keep other menu controls unchanged.
            parameters = details.get("parameters", [])
        return {parameter["answer_context"]: parameter for parameter in parameters if parameter.get("answer_context")}

    @staticmethod
    def _normalize_context_answers(
        controls: dict[str, dict],
        received: dict[str, str],
    ) -> tuple[dict[str, str] | None, dict | None]:
        """Fill optional defaults and reject missing or invalid prompt values."""
        normalized = {}
        for context, parameter in controls.items():
            value = received.get(context, parameter.get("default", ""))
            if not isinstance(value, str):
                return None, {"error": f"Invalid answer for {context}"}
            if parameter.get("required") and not value:
                return None, {"error": f"Required answer missing: {context}"}
            if parameter.get("param_type") == "choice":
                choices = {option["value"] for option in parameter.get("options", [])}
                if value not in choices:
                    return None, {"error": f"Invalid answer for {context}"}
            normalized[context] = value
        return normalized, None

    def _validate_operation(self, menu_number: str) -> dict | None:
        """Check that the operation exists and that the portal may run it."""
        logger.info("Portal checks whether it may run operation %s", menu_number)  # Record actual run gates only.
        if menu_number not in self._menu_actions:
            return {"error": f"Operation {menu_number} not found"}
        if not self._is_portal_runnable(menu_number):  # One rule for the page and the run gate.
            return {"error": self._refusal_message(menu_number)}
        value = self._menu_actions[menu_number]
        func = value.handler  # Use the named menu row instead of legacy tuple positions.
        if func is None:
            return {"error": "API not authenticated. Connect via SSH to run operations."}
        return None

    def _is_portal_runnable(self, menu_number: str) -> bool:
        """Report whether the portal may run one operation.

        The check reads `OperationRegistry`, which the project documents as the
        single source of truth for the safety category. The check fails closed.
        An unregistered key, an unparseable key, and any category outside
        `PORTAL_RUNNABLE_CATEGORIES` all return False.
        """
        category = OperationRegistry.skip_category(menu_number)  # Authoritative safety verdict.
        num = self._parse_menu_number(menu_number)  # None when int() cannot read the key.
        allowed = (
            category in PORTAL_RUNNABLE_CATEGORIES  # The registry must call the operation safe.
            and num is not None  # A key the page cannot place must never run.
        )
        logger.debug("Portal verdict for operation %s: category=%s allowed=%s", menu_number, category, allowed)
        return allowed

    @staticmethod
    def _refusal_message(menu_number: str) -> str:
        """Build the message that tells the operator why the portal refused."""
        category = OperationRegistry.skip_category(menu_number)  # Name the reason for the refusal.
        return (
            f"Menu number {menu_number} is not a safe operation, so the portal cannot run it. "
            f"The safety category is '{category}'. Connect over SSH to run this operation."
        )

    def _check_conflict(self, menu_number: str) -> dict | None:
        """Check if the same operation is already running."""
        with self._lock:
            for run in self._runs.values():
                if run["menu_number"] == menu_number and run["status"] in ACTIVE_RUN_STATUSES:
                    return {
                        "error": f"Operation {menu_number} is already running",
                        "run_id": run["run_id"],
                    }
        return None

    def _create_run(self, menu_number: str) -> dict:
        """Create a new OperationRun record and bound the registry."""
        run = self._build_run_record(menu_number)  # Build the record apart, so this method stays short.
        with self._lock:
            self._sequence += 1  # Give the run an order that does not depend on the clock resolution.
            run["sequence"] = self._sequence  # Store the order, because two runs can share one timestamp.
            self._runs[run["run_id"]] = run  # Publish the run, so the status endpoints can find it.
        self._prune_runs()  # Prune after the insert, so the registry cannot grow past the cap.
        return run

    def _build_run_record(self, menu_number: str) -> dict:
        """Return one run record that holds bounded log stores."""
        value = self._menu_actions[menu_number]
        desc = value.title  # Use the named menu row instead of legacy tuple positions.
        return {
            "run_id": str(uuid.uuid4()),
            "menu_number": menu_number,
            "description": desc,
            "status": "pending",
            "started_at": time.time(),
            "completed_at": None,
            "progress_pct": 0,
            # A bounded deque drops the oldest entry, so one long run cannot fill the worker memory.
            "log_messages": deque(maxlen=self._log_max_entries),
            "debug_messages": deque(maxlen=self._log_max_entries),
            # The counter covers both stores, so the operator sees the total loss.
            "dropped_log_count": 0,
            "error_message": None,
            "handler_outcome": None,  # Hold the handler result only until terminal classification.
            # A bounded deque keeps the newest name, so a per-site export cannot grow the record.
            "output_files": deque(maxlen=self._output_files_max),
            # The counter reports the output file names the cap discarded.
            "dropped_output_file_count": 0,
            "completion_message": None,
        }

    def _prune_runs(self) -> None:
        """Remove the finished runs that pass the cap or the retention period."""
        with self._lock:
            # Select the finished runs only, because an active run must survive every prune.
            finished = [(rid, run) for rid, run in self._runs.items() if run["status"] not in ACTIVE_RUN_STATUSES]
            stale = self._select_stale_runs(finished)  # Decide inside the lock, so the registry cannot change.
            for run_id in stale:
                del self._runs[run_id]  # Drop the record, so the worker gets the memory back.
            remaining = len(self._runs)  # Read the size inside the lock, because another thread can add a run.
        if stale:
            # Log the removal, so an operator can explain a run record that left the portal.
            logger.info("Removed %d finished operation runs, %d runs remain", len(stale), remaining)

    def _select_stale_runs(self, finished: list) -> list:
        """Return the identifiers of the finished runs the portal may drop.

        The caller holds the registry lock. Only finished runs reach this
        method, so the portal never evicts a pending or a running operation.
        """
        cutoff = time.time() - self._retention_seconds  # A run that ended before this time is past retention.
        ordered = sorted(finished, key=self._sort_key, reverse=True)  # Put the newest finished run first.
        stale = [run_id for run_id, _ in ordered[self._history_max :]]  # Every run past the cap leaves.
        kept = ordered[: self._history_max]  # The cap keeps the most recent finished runs.
        stale.extend(run_id for run_id, run in kept if self._finished_at(run) < cutoff)  # Retention drops old work.
        return stale

    def _sort_key(self, item: tuple) -> tuple:
        """Return the key that orders the finished runs from oldest to newest."""
        run = item[1]  # A registry item pairs the identifier with the record.
        return (self._finished_at(run), run.get("sequence", 0))  # The sequence breaks a clock tie.

    @staticmethod
    def _finished_at(run: dict) -> float:
        """Return the time the run finished, or the start time as the fallback."""
        return run["completed_at"] or run["started_at"]

    def _execute_operation(self, run: dict, parameters: dict) -> None:
        """Execute the operation function in a background thread."""
        owner_token = OutputFileScanner.bind_owner(run["run_id"])  # Name this run on every record this worker emits.
        try:  # Keep the name through the capture and the terminal assessment alike.
            self._run_operation_for_owner(run, parameters)  # Run the operation flow under this run name.
        finally:
            OutputFileScanner.reset_owner(owner_token)  # Clear the name before this worker accepts another run.

    def _run_operation_for_owner(self, run: dict, parameters: dict) -> None:
        """Run the operation and assess its result while this run owns the worker."""
        from web_portal.services.input_hook import web_input_context  # Keep submitted answers scoped to this worker.

        self._update_status(run, "running", 0)  # Publish the active state before the handler starts.
        input_answers = parameters.get("input_answers", [])  # Read the submitted operator answers.
        context_answers = parameters.get("input_context_answers")  # Read the optional answer context.
        try:  # Convert handler failures into the portal's terminal result.
            func = self._menu_actions[run["menu_number"]].handler  # Use the named menu row for execution.
            if input_answers or context_answers is not None:  # Scope supplied answers to this handler.
                with web_input_context(input_answers, context_answers):  # Prevent answer leakage across runs.
                    run["handler_outcome"] = self._capture_and_run(run, func)  # Keep explicit handler evidence.
            else:  # Keep a no-input run outside the answer context.
                run["handler_outcome"] = self._capture_and_run(run, func)  # Keep explicit handler evidence.
            if not run.get("_stop_requested"):  # Do not finish a handler that the operator stopped.
                self._finish_successful_operation(run)  # Assess result evidence before the portal reports success.
        except (EOFError, SystemExit):  # Convert missing web input into a visible failure.
            if not run.get("_stop_requested"):  # Preserve an intentional stop state.
                self._handle_failure(
                    run, "Operation requires interactive input (not available in web portal)"
                )  # Explain the unsupported prompt.
        except Exception as exc:  # Convert unexpected handler errors into the run record.
            if not run.get("_stop_requested"):  # Preserve an intentional stop state.
                self._handle_failure(run, str(exc))  # Show the handler's failure reason.

    def _capture_and_run(self, run: dict, func) -> Any:
        """Run function with log capture via a logging handler.

        Captures logging output from the operation function and publishes
        it via SSE. Print output goes to container stdout (not captured)
        since MistHelper logs all meaningful progress via logging.info().

        A scanner watches the data directory around the call, because the log
        prose names only some of the files an operation writes (issue #3089).
        """
        owner_token = OutputFileScanner.bind_owner(run["run_id"])  # Bind nested worker evidence to this run.
        handler = _RunLogHandler(run, self._event_bus, run["run_id"])  # Reject records from other runs.
        root_logger = logging.getLogger()  # Attach capture to the process logger used by legacy operations.
        root_logger.addHandler(handler)  # Start owner-filtered log and SSE evidence capture.
        handler.activate()  # Permit ownerless helper-thread records only while this run is active.
        scanner = OutputFileScanner(owner_id=run["run_id"])  # Attribute writable opens to this run context.
        scanner_started = False  # Avoid a scan when snapshot setup failed before registration.
        handler_outcome = None  # Keep the handler result apart from the scanner evidence.
        try:  # Capture the result while output evidence is active.
            scanner.snapshot()  # Record the pre-run state, so a new file is visible later.
            scanner_started = True  # Permit final evidence collection after successful setup.
            handler_outcome = func()  # Run the handler and retain its optional result value.
        finally:  # Release every capture resource after return or error.
            root_logger.removeHandler(handler)  # Stop this run's log capture on return or exception.
            handler.deactivate()  # Remove this run from the ownerless helper-thread fallback.
            try:  # Collect output evidence only after a successful snapshot.
                if scanner_started:  # Collect and finalize only after snapshot registration succeeded.
                    self._record_scanned_files(run, scanner)  # Report a file even when no log line named it.
                    self._finalize_output_files(run, scanner.root)  # Remove phantom names and order results.
            finally:  # Always remove scanner ownership before the worker accepts another run.
                scanner.close()  # Remove partial or completed scanner registration without a leak.
                OutputFileScanner.reset_owner(owner_token)  # Clear ownership before this worker accepts another run.
        return handler_outcome  # Give terminal classification the handler's explicit result.

    def _finish_successful_operation(self, run: dict) -> None:
        """Mark a returned handler as complete only when the result is honest."""
        logger.info("Assessing operation %s result evidence", run["menu_number"])  # Log before the evidence check.
        handler_outcome = run.pop("handler_outcome", None)  # Consume explicit evidence before consulting log text.
        if self._finish_handler_outcome(run, handler_outcome):  # Prefer a migrated handler's typed result.
            return  # Keep all marker inference on the legacy path.
        missing_input = self._missing_input_reason(run)  # Read the log for a required answer that never arrived.
        if missing_input:  # A required missing answer means the operation did not really run.
            logger.debug("Operation %s missed required input: %s", run["menu_number"], missing_input)  # Result trace.
            self._handle_failure(run, f"Operation could not run because required input was missing: {missing_input}")
            return
        handled_error = self._handled_error_reason(run)  # Read the log for an error that the handler caught.
        if handled_error:  # A caught handler error must not report as successful completion.
            logger.debug(  # Result trace.
                "Operation %s returned after a handled error: %s", run["menu_number"], handled_error
            )
            self._handle_failure(run, handled_error)  # Surface the concrete handler error to the status record.
            return
        completion_message = self._completion_message(run)  # Build the message shown on the completed run.
        if completion_message is None:  # No file and no no-data reason would be silent success.
            logger.debug("Operation %s produced no output evidence", run["menu_number"])  # Result trace.
            self._handle_failure(run, "Operation finished without an output file or a no-data message.")
            return
        self._complete_operation(run, completion_message)  # Publish the honest result message and terminal state.

    def _finish_handler_outcome(self, run: dict, handler_outcome: Any) -> bool:
        """Apply an explicit handler result without reading its log wording."""
        if run["menu_number"] == "92" and isinstance(handler_outcome, str) and handler_outcome.strip():
            handler_outcome = OperationOutcome("completed", "Site selection completed. No output file is required.")
        if not isinstance(handler_outcome, OperationOutcome):  # Keep legacy handlers on marker classification.
            return False  # No typed result means the old checks still decide the run state.
        logger.info("Applying the typed outcome for operation %s", run["menu_number"])  # Log before state mapping.
        if handler_outcome.state in ("failed", "missing_input"):  # A typed failure cannot report completion.
            self._handle_failure(run, handler_outcome.message)  # Preserve the handler's reason for the operator.
            return True  # Stop before any log marker can change the typed result.
        if handler_outcome.state == "no_output":  # An explicit empty result does not need marker prose.
            completion_message = (
                f"Operation completed with no output file: {handler_outcome.message}"  # Show its reason.
            )
        else:  # A completed handler supplies its own operator-facing message.
            completion_message = handler_outcome.message  # Keep the message supplied by a completed handler.
        self._complete_operation(run, completion_message)  # Publish the result selected by the handler.
        return True  # Prevent the legacy marker scan from changing this result.

    def _complete_operation(self, run: dict, completion_message: str) -> None:
        """Store and publish a successful result message."""
        run["completion_message"] = completion_message  # Store the message for REST replay and SSE completion.
        logger.debug("Operation %s completion message: %s", run["menu_number"], completion_message)  # Result trace.
        self._update_status(run, "completed", 100)  # Mark completion after the result evidence passes.
        self._publish_complete(run)  # Publish the complete event with the selected result message.

    def _completion_message(self, run: dict) -> str | None:
        """Return a completion message that names a file or an empty-result reason."""
        if run["output_files"]:  # Output files are concrete evidence that the operation produced a result.
            return "Operation completed"  # Keep the established success message when a result exists.
        reason = self._no_output_reason(run)  # Read the main log for the empty-result explanation.
        if reason:  # A readable no-data line is an honest completed result.
            self._record_legacy_no_output_fallback(run)  # Count this handler's dependence on marker prose.
            return f"Operation completed with no output file: {reason}"  # Show the legacy handler's reason.
        return None  # No file and no explanation must not become a silent success.

    def _record_legacy_no_output_fallback(self, run: dict) -> None:
        """Log the cumulative number of empty results classified from legacy markers."""
        with self._lock:  # Serialize increments because several operations can finish together.
            self._legacy_no_output_fallback_count += 1  # Count one legacy handler use.
            fallback_count = self._legacy_no_output_fallback_count  # Snapshot the count before releasing the lock.
        logger.info(  # Record the menu and count so operators can measure remaining migrations.
            "Legacy no-output marker fallback used for menu %s; count=%d",
            run["menu_number"],  # Identify which handler still uses marker prose.
            fallback_count,  # Measure remaining legacy handlers cumulatively.
        )

    def _missing_input_reason(self, run: dict) -> str | None:
        """Return the first log line that says a required input was missing."""
        for message in self._run_log_messages(run):  # Scan the user-facing log in the order the operator saw.
            lowered = message.lower()  # Normalize case so marker checks stay simple.
            if any(marker in lowered for marker in MISSING_INPUT_MARKERS):  # Detect a required missing answer.
                return message  # Return the exact log line, so the operator sees the concrete missing input.
        return None  # No missing-input message appeared.

    def _handled_error_reason(self, run: dict) -> str | None:
        """Return the first log line that says the handler caught an error."""
        for message in self._run_log_messages(run):  # Scan the user-facing log in the order the operator saw.
            lowered = message.lower()  # Normalize case so marker checks stay simple.
            if any(marker in lowered for marker in HANDLED_ERROR_MARKERS):  # Detect a caught handler failure.
                return message  # Return the exact error line, so the operator sees the concrete cause.
        return None  # No handled-error message appeared.

    def _no_output_reason(self, run: dict) -> str | None:
        """Return the first log line that explains a completed run with no file."""
        for message in reversed(self._run_log_messages(run)):  # Prefer the latest summary line.
            lowered = message.lower()  # Normalize case so marker checks stay simple.
            if any(marker in lowered for marker in MISSING_INPUT_MARKERS):  # Issue #3168: a missing answer first.
                continue  # Skip the line, because a missing required input is not an honest empty result.
            empty_result_match = re.search(  # Reject unrelated warnings that only contain empty-result nouns.
                r"\bno\s+(?:[\w-]+\s+){0,2}(?:data|records?|rows?|results?)"
                r"(?:\s+(?:found|provided|available|collected|matched|returned|to\s+export)\b|\s+for\b)|"
                r"^\s*no\s+inventory\s+data[.!]?\s*$|"
                r"\bno\s+(?:open|closed)\s+marvis\s+actions\s+match\s+the\s+filter\b|"
                r"\bno\s+file\s+is\s+written\s+by\s+this\s+check\b",
                # Anchor the result noun near "no" and accept known outcome wording.
                lowered,  # Search the normalized log text.
            )
            has_empty_data = empty_result_match is not None  # Record whether the line names an empty result.
            has_known_reason = any(  # Preserve the established reason phrases.
                marker in lowered for marker in NO_OUTPUT_REASON_MARKERS  # Check each known empty-result marker.
            )
            if has_empty_data or has_known_reason:  # Require empty-result words, not any line that says "no".
                return message  # Return the exact line from the handler.
        return None  # No empty-result message appeared.

    @staticmethod
    def _run_log_messages(run: dict) -> list[str]:
        """Return the user-facing log messages from a run record."""
        messages: list[str] = []  # Keep a plain list so callers can scan more than once.
        for entry in run.get("log_messages", []):  # The run stores dict entries from _RunLogHandler.
            if isinstance(entry, dict):  # Normal path for records captured by the handler.
                messages.append(str(entry.get("message", "")))  # Use only the text for marker checks.
            else:  # Defensive path for older tests or legacy run records.
                messages.append(str(entry))  # Preserve the message text in a uniform list.
        return messages  # Return the normalized log messages.

    def _record_scanned_files(self, run: dict, scanner: OutputFileScanner) -> None:
        """Merge the scanned file names into the run record without a duplicate."""
        logger.info("Run %s collects the files it wrote", run["run_id"])  # Log before the comparison.
        try:
            found = scanner.changed_files()  # Ask the directory, not the log prose.
        except OSError as error:  # A scan failure must not fail an operation that already finished.
            logging.warning("Run %s could not scan %s: %s", run["run_id"], scanner.root, error)
            return
        known = set(run["output_files"])  # The log scrape may already hold a name.
        added = [name for name in found if name not in known]
        for name in added:
            run["output_files"].append(name)  # The bounded deque drops the oldest name when it is full.
        logger.debug("Run %s added %d scanned files to %d known names", run["run_id"], len(added), len(known))

    def _finalize_output_files(self, run: dict, data_root: Path) -> None:
        """Keep only files that exist and put prompt caches after results."""
        logger.info("Run %s finalizes its output file evidence", run["run_id"])  # Log before pruning and ordering.
        original = list(run["output_files"])  # Freeze the deque, because the method rebuilds it in place.
        existing = [name for name in original if self._output_file_exists(data_root, name)]  # Drop phantom names.
        evidence = self._drop_cache_only_empty_result(run, existing)  # Do not let a prompt cache hide no data.
        ordered = self._order_output_files_for_preview(run, evidence)  # Put the preview-worthy result first.
        target = run["output_files"]  # Reuse the bounded deque that the run record already owns.
        target.clear()  # Clear stale names so the response cannot list a removed file.
        for name in ordered:
            target.append(name)  # Rebuild the deque in the order the Results panel should preview.
        logger.debug(  # Log the final counts so an operator can explain a missing name.
            "Run %s kept %d of %d output file names",
            run["run_id"],
            len(ordered),
            len(original),
        )

    @staticmethod
    def _output_file_exists(data_root: Path, filename: str) -> bool:
        """Return True when a reported output name exists under the data root."""
        root = Path(data_root).resolve()  # Resolve the root once so a relative filename cannot escape silently.
        candidate = (root / str(filename)).resolve()  # Resolve the reported name under the data root.
        try:
            candidate.relative_to(root)  # Reject an absolute or parent-relative name outside the data root.
        except ValueError:
            return False  # Do not list a path outside the output directory.
        return candidate.is_file()  # A previewable output must be a file that exists now.

    def _drop_cache_only_empty_result(self, run: dict, names: list[str]) -> list[str]:
        """Remove prompt caches when they are the only evidence for a no-data run."""
        menu_number = str(run.get("menu_number", ""))  # Normalize the menu number for the cache exception.
        if menu_number in PROMPT_CACHE_EXPORT_MENUS:
            return names  # Menu 1 writes this file as its true result.
        if not names or not all(name in PROMPT_CACHE_OUTPUT_FILES for name in names):
            return names  # A real output name makes the list useful to the operator.
        if self._no_output_reason(run):
            return []  # The completion guard must show the no-data reason instead of the cache.
        return names  # Keep a cache-only list when no log line proves an empty result.

    @staticmethod
    def _order_output_files_for_preview(run: dict, names: list[str]) -> list[str]:
        """Return output names in the order the Results panel should preview."""
        menu_number = str(run.get("menu_number", ""))  # Normalize the key because run records store strings.
        if menu_number in PROMPT_CACHE_EXPORT_MENUS or len(names) < 2:
            return names  # Menu 1 and single-file runs already have the correct preview target.
        result_names = [name for name in names if name not in PROMPT_CACHE_OUTPUT_FILES]  # Prefer operation results.
        cache_names = [name for name in names if name in PROMPT_CACHE_OUTPUT_FILES]  # Keep cache files visible later.
        return result_names + cache_names  # Move cache files after real results without hiding them.

    def _update_status(self, run: dict, status: str, progress: int) -> None:
        """Update run status and publish SSE event."""
        with self._lock:
            run["status"] = status
            run["progress_pct"] = progress
            if status in ("completed", "failed"):
                run["completed_at"] = time.time()
        if self._event_bus:
            self._event_bus.publish(
                "status",
                {
                    "run_id": run["run_id"],
                    "status": status,
                    "progress_pct": progress,
                    "menu_number": run["menu_number"],
                    "description": run["description"],
                },
            )
        if status not in ACTIVE_RUN_STATUSES:
            self._prune_runs()  # Free an old finished run as soon as this run finishes.

    def _publish_complete(self, run: dict) -> None:
        """Publish completion SSE event."""
        if not self._event_bus:
            return
        duration = (run["completed_at"] or time.time()) - run["started_at"]
        self._event_bus.publish(
            "complete",
            {
                "run_id": run["run_id"],
                "status": "completed",
                "message": run.get("completion_message") or "Operation completed",
                "completion_message": run.get("completion_message") or "Operation completed",
                # Copy the bounded deque into a list, so the SSE stream can encode the event.
                "output_files": list(run["output_files"]),
                "duration_seconds": round(duration, 1),
            },
        )

    def _handle_failure(self, run: dict, message: str) -> None:
        """Update run to failed state and publish error event."""
        with self._lock:
            run["status"] = "failed"
            run["error_message"] = message
            run["completed_at"] = time.time()
        if self._event_bus:
            duration = run["completed_at"] - run["started_at"]
            self._event_bus.publish(
                "error_event",
                {
                    "run_id": run["run_id"],
                    "status": "failed",
                    "message": message,
                    "error_message": message,
                    "duration_seconds": round(duration, 1),
                },
            )
        self._prune_runs()  # A failed run is finished, so free an old record now.

    def _run_to_dict(self, run: dict) -> dict:
        """Convert run record to API response format."""
        return {
            "run_id": run["run_id"],
            "menu_number": run["menu_number"],
            "description": run["description"],
            "status": run["status"],
            "started_at": run["started_at"],
            "completed_at": run["completed_at"],
            "progress_pct": run["progress_pct"],
            "error_message": run["error_message"],
            "completion_message": run.get("completion_message"),
            "output_files": list(run.get("output_files", [])),
            # The read boundary copies each bounded deque into a list, so JSON encoding still works.
            "log_messages": list(run.get("log_messages", [])),
            "debug_messages": list(run.get("debug_messages", [])),
            # Report the loss, so the operator knows the cap truncated the run log.
            "dropped_log_count": run.get("dropped_log_count", 0),
            # Report the same loss for the output file names the cap discarded.
            "dropped_output_file_count": run.get("dropped_output_file_count", 0),
        }

    def _run_to_summary(self, run: dict) -> dict:
        """Convert run to abbreviated summary for active list."""
        return {
            "run_id": run["run_id"],
            "menu_number": run["menu_number"],
            "description": run["description"],
            "status": run["status"],
            "progress_pct": run["progress_pct"],
            # Show the loss in the active list, so a long run reports the truncation early.
            "dropped_log_count": run.get("dropped_log_count", 0),
            # Show the same loss for the output file names the cap discarded.
            "dropped_output_file_count": run.get("dropped_output_file_count", 0),
        }

    def _parse_menu_number(self, key: str) -> int | None:
        """Parse string menu key to integer, return None if non-numeric."""
        try:
            return int(key)
        except (ValueError, TypeError):
            return None

    def _get_category(self, num: int) -> str:
        """Map a menu number to its category name."""
        override = CATEGORY_OVERRIDES.get(num)
        if override is not None:
            return override  # The range gives the wrong name for this row. Issue #3153.
        for low, high, name in CATEGORY_RANGES:
            if low <= num <= high:
                return name
        return "Other"


class _RunLogHandler(logging.Handler):
    """Logging handler that captures log lines to an OperationRun.

    Routes log output into two tiers based on source and content:
    - Main log: user-facing progress messages (fetched N records, wrote file)
    - Debug log: library internals, rate limiter, API plumbing

    Also auto-detects output file paths from log messages so the
    Output Files section populates without changes to legacy menu code.
    """

    _active_lock = threading.RLock()  # Guard the ownerless helper-thread fallback registry.
    _active_handlers: set[_RunLogHandler] = set()  # Track run-bound handlers during operation execution.

    # Logger name prefixes whose output always goes to debug panel
    _DEBUG_LOGGERS = frozenset(
        (
            "urllib3",
            "requests",
            "werkzeug",
            "flask",
            "mistapi",
            # Issue #3232: the polyglot writers bind these bare names, outside
            # src.foundation.persistence.db, so the prefix rule below cannot reach them.
            "redis_writer",
            "redis_json_writer",
        )
    )

    # Issue #3232: the site prompt refreshes SiteList.csv, and that refresh
    # writes the polyglot store. src.foundation.persistence.db logs one JSON line for each collection,
    # so every site-scoped run showed database internals. The prefix applies at
    # INFO only, because the WARNING check runs first and keeps a failure visible.
    _DEBUG_LOGGER_PREFIXES = ("src.foundation.persistence.db.",)

    # Scanner marks name the shared data root, so no run store keeps them. The process log keeps each mark.
    _EVIDENCE_EXCLUDED_LOGGERS = ("web_portal.services.output_scan",)

    # Message prefixes that indicate internal plumbing (even at INFO)
    _INTERNAL_PREFIXES = (
        "apiresponse:",
        "apirequest:",
        "apitoken:",
        "Rate limiting:",
        "Hour boundary crossed",
        "Adaptive delay",
        "PID controller",
        "request headers:",
        "_gen_query:",
        "_check_next",
        "_url:",
        "Processing ",
        "Connection-aware threading:",
        "CPU-aware threading:",
        "Connection pool protection:",
        "API Optimization:",
        "Fast mode:",
        "Retry ",
        "FAST RETRY",
        # Issue #3229: the dependency resolver and the bootstrap log these lines
        # at INFO, because the repository logging standard requires an INFO
        # record before each action. They describe plumbing, not the operation.
        # In a small operation they filled most of the Execution Log and pushed
        # the result out of view. script.log keeps each one at INFO, and the
        # Debug Log panel still shows each one.
        "Resolving the bound host module",
        "Resolving the active dependency host",
        "Resolving source dependency ",
        "Resolving the active application context",
        "Resolving the application context for ",
        "Selecting the bootstrap application context",
        "Activating the bootstrap application context",
        "Setting the active application context",
        "Polyglot write:",  # Issue #3232: the store summary of a site cache refresh.
        "Polyglot DatabaseRouter initialized",  # Issue #3232: the store start line of the same refresh.
    )

    # Regex to extract output filenames from log messages.
    # Issue #3089: the phrase list and the extension list were both too short,
    # so a Markdown report announced as "Mermaid report: data/X.md" never
    # matched. Require a write phrase, so an input path cannot become a result.
    _OUTPUT_FILE_RE = re.compile(
        r"(?:(?:wrote \d+ rows to|written to|wrote results to|saved to|report:|exported to)"
        r"\s+(?:data[/\\])?)"
        r"(\S+\.(?:csv|db|json|sqlite|md|html|htm|txt|xlsx|xls|pcap|yaml|yml|xml|png|pdf))",
        re.IGNORECASE,
    )

    def __init__(self, run: dict, event_bus, owner_id: str | None = None):
        """Initialize with the run record and event bus."""
        super().__init__()  # Initialize the logging framework lock and handler state.
        self._run = run  # Mutate only this operation run after owner validation.
        self._event_bus = event_bus  # Publish existing run-scoped SSE payloads.
        self._owner_id = owner_id  # Bind production records to one propagated run context.
        self._owner_thread_id = threading.get_ident()  # Preserve direct single-thread handler tests.

    def activate(self) -> None:
        """Register this run handler for ownerless helper-thread fallback."""
        if self._owner_id is None:  # Direct unit handlers do not represent an active portal run.
            return  # Keep direct tests outside the process-wide fallback registry.
        with self._active_lock:  # Serialize activation with emit() and deactivation.
            self._active_handlers.add(self)  # Make a sole active run the ownerless fallback.

    def deactivate(self) -> None:
        """Remove this run handler from ownerless helper-thread fallback."""
        with self._active_lock:  # Serialize removal with an ownerless record decision.
            self._active_handlers.discard(self)  # A repeated cleanup remains a safe no-op.

    def emit(self, record: logging.LogRecord) -> None:
        """Capture a log record and route to appropriate SSE channel."""
        if not self._accepts_record(record):  # Decide ownership before formatting or mutating run evidence.
            return  # Reject a foreign direct record with no bound run context.
        scanner_mark = record.name.startswith(self._EVIDENCE_EXCLUDED_LOGGERS)  # Scanner marks name the shared root.
        if scanner_mark and record.levelno < logging.WARNING:  # A scanner warning still reaches the operator.
            return  # Leave the mark to the process log that the timing harness reads.
        message = self.format(record)  # Format only a record that belongs to this run.
        level = record.levelname.lower()  # Preserve the established lowercase event level.
        timestamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(record.created))  # Keep the SSE timestamp shape.
        is_main = self._is_user_facing(record, message)  # Preserve existing main versus debug classification.
        event_type = "log" if is_main else "debug_log"  # Keep the established SSE event names.
        storage = "log_messages" if is_main else "debug_messages"  # Keep the established bounded stores.
        self._store_message(storage, message, level)  # The bounded store counts an entry the cap drops.
        if is_main:  # Only operator-facing prose can announce an output file.
            self._check_output_file(message)  # Preserve existing filename extraction after ownership succeeds.
        if self._event_bus:  # Publish accepted evidence only to the existing run-filtered bus.
            self._event_bus.publish(
                event_type,
                {
                    "run_id": self._run["run_id"],
                    "message": message,
                    "level": level,
                    "timestamp": timestamp,
                },
            )

    def _accepts_record(self, record: logging.LogRecord) -> bool:
        """Return true when this handler owns the record."""
        context_owner = OutputFileScanner.current_owner()  # Read propagated ownership for this logging call.
        if self._owner_id is None:
            return record.thread == self._owner_thread_id  # Direct tests use the creating thread.
        if context_owner is not None:
            return context_owner == self._owner_id  # Propagated work names one exact run.
        with self._active_lock:  # Freeze the active set for one ownerless helper-thread decision.
            return len(self._active_handlers) == 1 and self in self._active_handlers

    def _store_message(self, storage: str, message: str, level: str) -> None:
        """Append one entry to a bounded run log and count a discarded entry.

        This method writes no log record. The handler sits on the root logger,
        so a log call here would capture its own output. The logging framework
        holds the handler lock during a call, so the counter needs no lock.
        """
        target = self._run[storage]  # The store is the bounded deque the run record created.
        maxlen = getattr(target, "maxlen", None)  # A plain list reports no cap, so the count stays at zero.
        if maxlen is not None and len(target) >= maxlen:
            # Count the entry the deque is about to discard, so the response can report the loss.
            self._run["dropped_log_count"] = self._run.get("dropped_log_count", 0) + 1
        target.append({"message": message, "level": level})  # The deque drops the oldest entry when it is full.

    def _is_user_facing(self, record: logging.LogRecord, message: str) -> bool:
        """Decide if a message belongs in the main execution log."""
        if self._is_site_menu_line(record, message):  # A pick list already answered this menu.
            return False
        if record.levelno >= logging.WARNING:
            return True
        if record.levelno < logging.INFO:
            return False
        logger_root = record.name.split(".")[0]
        if logger_root in self._DEBUG_LOGGERS:
            return False
        if record.name.startswith(self._DEBUG_LOGGER_PREFIXES):  # Database internals are plumbing at INFO.
            return False
        if any(message.startswith(prefix) for prefix in self._INTERNAL_PREFIXES):
            return False
        if self._looks_like_http_log(message):
            return False
        return True

    # Issue #3232: the site prompt prints its whole menu, a heading and one row
    # for each site, at WARNING, because the command line hides INFO by default
    # (#886). The portal sends each WARNING to the Execution Log, so every
    # site-scoped run showed 144 menu lines that the pick list already answered.
    # The routing stays narrow: one logger, and the two line shapes of that menu.
    _SITE_MENU_LOGGER = "src.interfaces.visualization.ui.prompt_utils"
    _SITE_MENU_HEADING = "Available Sites:"
    _SITE_MENU_ROW = re.compile(r"^\[\d+\] \S")

    @classmethod
    def _is_site_menu_line(cls, record: logging.LogRecord, message: str) -> bool:
        """Report whether one record is a heading or a row of the command-line site menu."""
        if record.name != cls._SITE_MENU_LOGGER:  # Another module's numbered line is real output.
            return False
        text = message.strip()  # The heading carries a leading newline for the terminal.
        return text == cls._SITE_MENU_HEADING or bool(cls._SITE_MENU_ROW.match(text))

    @staticmethod
    def _looks_like_http_log(message: str) -> bool:
        """Detect urllib3-style HTTP request log lines."""
        return message.startswith("http") and "HTTP/" in message

    def _check_output_file(self, message: str) -> None:
        """Extract output filenames from log messages."""
        match = self._OUTPUT_FILE_RE.search(message)
        if match:
            filename = match.group(1)  # The first group holds the file name without the data prefix.
            if filename not in self._run["output_files"]:
                self._store_output_file(filename)  # The bounded store counts a name the cap drops.

    def _store_output_file(self, filename: str) -> None:
        """Append one output file name and count a discarded name.

        This method writes no log record, for the reason `_store_message`
        states. The logging framework holds the handler lock during a call,
        so the counter needs no lock.
        """
        target = self._run["output_files"]  # The store is the bounded deque the run record created.
        maxlen = getattr(target, "maxlen", None)  # A plain list reports no cap, so the count stays at zero.
        if maxlen is not None and len(target) >= maxlen:
            # Count the name the deque is about to discard, so the response can report the loss.
            self._run["dropped_output_file_count"] = self._run.get("dropped_output_file_count", 0) + 1
        target.append(filename)  # The deque drops the oldest name, so the newest output stays visible.
