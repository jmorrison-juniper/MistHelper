"""OperationRegistry -- centralised menu-option classification.

Extracted from MistHelper.py during initiative 1013 (Cat B, position 13).
Replaces the inline ``unsafe_options`` and ``interactive_read_only_options``
dictionaries with a single authoritative source for --test/--testinteractive
routing.

Categories
----------
safe             Automated GET -- runs in ``--test``
interactive_safe Read-only but needs site/device -- runs in ``--testinteractive``
destructive      Modifies state -- always skipped
wip              Work in progress -- unstable
resource_intensive  Takes >1 h or hits rate limits
websocket        Requires WebSocket + interactive selection
continuous_loop  Never terminates without user stop
interactive      Needs user input not automatable
unregistered     Fail-closed fallback (feature 1020) -- returned by ``get`` for any option
                 absent from ``_REGISTRY``. A SKIP_CATEGORIES member, never written into
                 ``_REGISTRY`` by hand, so an unclassified option is never auto-run.
"""

from __future__ import annotations  # WHY: enable PEP 604 unions on Python 3.9+.

import logging  # WHY: warn when an option is not registered so drift is detectable in test logs.
from collections.abc import Iterable  # WHY: accept any iterable of option strings in the option-list helpers.

logger = logging.getLogger(__name__)  # WHY: keep log records tied to this module.

# WHY: `dict[str, str]` covers both {"category": ...} and {"category": ..., "skip_reason": ...} entries.
_OptionEntry = dict[str, str]


def _natural_option_sort_key(option: str) -> float:
    """Sort key that treats an ``aN`` suffix as a decimal so ``26a`` sorts just after ``26``.

    The legacy inline sort used ``float(x.replace("a", ".1"))``. Keeping the same key preserves
    the historical ordering the guardrail tests rely on.
    """
    return float(option.replace("a", ".1"))


def _sort_options(options: Iterable[str]) -> list[str]:
    """Return options in the historical natural order used by systematic-test runners."""
    return sorted(options, key=_natural_option_sort_key)


class OperationRegistry:
    """Centralised classification of all menu operations.

    Each entry maps a menu option string to a dict with ``category`` and optional
    ``skip_reason``.  ``get`` fails **closed** for unregistered options (feature 1020):
    it returns the ``unregistered`` category (a SKIP_CATEGORIES member) and emits a warning,
    so a forgotten/unclassified option is never auto-run in ``--test``/``--testinteractive``.
    """

    _REGISTRY: dict[str, _OptionEntry] = {
        # --- control --------------------------------------------------------
        "0": {"category": "interactive", "skip_reason": "Exit option"},
        # --- resource intensive ---------------------------------------------
        "19": {
            "category": "resource_intensive",
            "skip_reason": "Port-level statistics - extremely resource intensive (8+ hours)",
        },
        "59": {
            "category": "resource_intensive",
            "skip_reason": "Site configurations - hits API rate limits after 7+ hours",
        },
        # --- websocket ------------------------------------------------------
        "102": {
            "category": "websocket",
            "skip_reason": "WebSocket ping - requires interactive site and device selection",
        },
        "103": {
            "category": "websocket",
            "skip_reason": "WebSocket traceroute - requires interactive site and device selection",
        },
        "104": {
            "category": "websocket",
            "skip_reason": "WebSocket release DHCP - requires interactive site and device selection",
        },
        "105": {
            "category": "websocket",
            "skip_reason": "WebSocket cable test - requires interactive site and device selection",
        },
        "118": {
            "category": "websocket",
            "skip_reason": "WebSocket bounce port - requires interactive site and device selection",
        },
        "119": {
            "category": "websocket",
            "skip_reason": "WebSocket ARP - requires interactive site and device selection",
        },
        "120": {
            "category": "websocket",
            "skip_reason": "WebSocket service ping - requires interactive site and device selection",
        },
        "121": {
            "category": "websocket",
            "skip_reason": "WebSocket ARP command - requires interactive site and device selection",
        },
        # --- interactive (needs user input, not automatable) -----------------
        "134": {
            "category": "interactive",
            "skip_reason": "Packet capture - requires interactive configuration and site selection",
        },
        "135": {
            "category": "interactive",
            "skip_reason": "Packet capture - requires interactive configuration and MxEdge ID",
        },
        "136": {"category": "interactive", "skip_reason": "MSP export - requires interactive MSP selection"},
        "137": {
            "category": "interactive",
            "skip_reason": "Firmware upgrade status - requires interactive scope selection",
        },
        "138": {"category": "interactive", "skip_reason": "CSV comparison - requires interactive file selection"},
        "139": {
            "category": "interactive",
            "skip_reason": "Marvis troubleshooting - requires interactive option selection",
        },
        "92": {"category": "interactive_safe", "skip_reason": "Interactive site selection"},
        "93": {"category": "interactive_safe", "skip_reason": "Interactive site inventory browser"},
        "94": {"category": "interactive_safe", "skip_reason": "Interactive device stats viewer"},
        "95": {"category": "interactive_safe", "skip_reason": "Interactive device tests viewer"},
        "96": {"category": "interactive_safe", "skip_reason": "Interactive device config viewer"},
        "140": {"category": "interactive", "skip_reason": "Interactive CLI shell session"},
        "141": {"category": "interactive", "skip_reason": "Interactive TUI API browser - keyboard navigation required"},
        "148": {
            "category": "interactive",
            "skip_reason": "WLAN RADIUS timer management - requires interactive site selection",
        },
        "149": {
            "category": "interactive",
            "skip_reason": "Requires interactive site selection for WAN2 variable configuration",
        },
        "150": {
            "category": "interactive",
            "skip_reason": "Requires interactive template selection for configuration extraction",
        },
        "142": {
            "category": "interactive",
            "skip_reason": "Maps Manager - requires interactive Dash web server and browser",
        },
        "143": {"category": "interactive", "skip_reason": "Requires interactive login with email/password credentials"},
        "144": {"category": "interactive", "skip_reason": "MSP Inventory Export - requires MSP privileges via --login"},
        # --- interactive_safe (read-only, need site/device, automatable) -----
        "62": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "65": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "60": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "61": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "63": {"category": "interactive_safe", "skip_reason": "Requires site and device selection"},
        "64": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "69": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "66": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "67": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "68": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "73": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "74": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "75": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "76": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "77": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "78": {"category": "interactive_safe", "skip_reason": "Requires site and device selection"},
        "79": {"category": "interactive_safe", "skip_reason": "Requires site and client selection"},
        # --- continuous loop ------------------------------------------------
        # WHY: 152 was a duplicate of 151 (issue #2066). The number stays
        # retired; do not reuse it.
        "151": {"category": "continuous_loop", "skip_reason": "Continuous loop operation"},
        # --- resource intensive (file/support) ------------------------------
        "100": {
            "category": "resource_intensive",
            "skip_reason": "File processing operation - potentially resource intensive",
        },
        "101": {
            "category": "resource_intensive",
            "skip_reason": "Support package generation - potentially resource intensive",
        },
        # --- long-running exports (52-week time windows) --------------------
        "97": {"category": "resource_intensive", "skip_reason": "52-week device events export - long-running"},
        "98": {"category": "resource_intensive", "skip_reason": "52-week audit logs export - long-running"},
        "99": {"category": "resource_intensive", "skip_reason": "All-site gateway configs export - long-running"},
        # --- destructive ----------------------------------------------------
        "154": {"category": "destructive", "skip_reason": "DESTRUCTIVE: AP firmware upgrade operation"},
        "158": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Device reboot operation"},
        "161": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Virtual chassis conversion"},
        "162": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Virtual chassis conversion - bulk operation"},
        "175": {
            "category": "destructive",
            "skip_reason": "DESTRUCTIVE: Enhanced SSH Command Runner - runs arbitrary commands, "
            "requires interactive host and command input",
        },
        "176": {
            "category": "destructive",
            "skip_reason": "DESTRUCTIVE: SSH Runner by gateway template - runs arbitrary commands, "
            "requires interactive template and command input",
        },
        "155": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Switch firmware upgrade operation"},
        "156": {"category": "destructive", "skip_reason": "DESTRUCTIVE: SSR firmware upgrade operation"},
        "163": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Updates gateway templates with WAN2 variable"},
        "164": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Applies gateway template configuration"},
        "171": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Creates 137 test sites from CSV"},
        "172": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Creates country-specific RF templates"},
        "173": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Creates device profiles for AP models"},
        "174": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Assigns APs to device profiles"},
        "165": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Clones gateway templates by state/country"},
        "166": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Configures WAN probe override on templates"},
        "167": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Configures WAN probe on device port overrides"},
        "157": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Org-level AP firmware upgrade"},
        "168": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Site Auto-Upgrade Configuration"},
        "169": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Site Analytics Configuration"},
        "170": {
            "category": "destructive",
            "skip_reason": "DESTRUCTIVE: Bulk RADIUS WLAN Configuration - modifies WLAN auth settings",
        },
        # Device Utility Commands (123-157)
        "123": {"category": "websocket", "skip_reason": "WebSocket traceroute - interactive site/device"},
        "106": {"category": "websocket", "skip_reason": "WebSocket OSPF neighbors - interactive gateway"},
        "107": {"category": "websocket", "skip_reason": "WebSocket OSPF interfaces - interactive gateway"},
        "108": {"category": "websocket", "skip_reason": "WebSocket OSPF database - interactive gateway"},
        "109": {"category": "websocket", "skip_reason": "WebSocket OSPF summary - interactive gateway"},
        "110": {"category": "websocket", "skip_reason": "WebSocket show sessions - interactive gateway"},
        "111": {"category": "websocket", "skip_reason": "WebSocket show service path - interactive gateway"},
        "112": {"category": "websocket", "skip_reason": "WebSocket BGP summary - interactive device"},
        "113": {"category": "websocket", "skip_reason": "WebSocket ARP table - interactive device"},
        "114": {"category": "websocket", "skip_reason": "WebSocket DHCP leases - interactive device"},
        "115": {"category": "websocket", "skip_reason": "WebSocket 802.1X table - interactive switch"},
        "116": {"category": "websocket", "skip_reason": "WebSocket EVPN database - interactive device"},
        "117": {"category": "websocket", "skip_reason": "WebSocket DNS resolution - interactive gateway"},
        "124": {"category": "interactive", "skip_reason": "Monitor traffic streaming - interactive port + Ctrl+C"},
        "125": {"category": "interactive", "skip_reason": "Run top streaming - interactive device + Ctrl+C"},
        "128": {"category": "interactive", "skip_reason": "Locate device - interactive device selection"},
        "129": {"category": "interactive", "skip_reason": "Unlocate device - interactive device selection"},
        "159": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Bounce port - disrupts traffic"},
        "122": {"category": "websocket", "skip_reason": "WebSocket cable test - interactive switch/port"},
        "160": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Reprovision - pushes fresh config"},
        "130": {"category": "interactive", "skip_reason": "Re-adopt device - interactive switch selection"},
        "131": {"category": "interactive", "skip_reason": "ZTP password - interactive device selection"},
        "132": {"category": "interactive", "skip_reason": "Config CLI commands - interactive switch"},
        "133": {"category": "interactive", "skip_reason": "Upload support file - interactive device/type"},
        "177": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Clear ARP cache"},
        "178": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Clear BGP routes"},
        "179": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Clear session"},
        "180": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Clear MAC table"},
        "181": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Clear BPDU errors"},
        "182": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Clear learned MACs from port"},
        "183": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Clear policy hit count"},
        "184": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Release DHCP lease"},
        "185": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Release SSR DHCP lease"},
        "126": {"category": "interactive", "skip_reason": "Poll switch stats - interactive switch"},
        "127": {"category": "interactive", "skip_reason": "Create device snapshot - interactive switch"},
        "26": {"category": "safe"},
        "145": {"category": "interactive", "skip_reason": "Interactive multi-phase workflow with write-capable phases"},
        "89": {"category": "interactive_safe"},
        "90": {"category": "interactive_safe"},
        "91": {"category": "interactive_safe"},
        "146": {"category": "interactive", "skip_reason": "Interactive VPN pod management with API writes"},
        "147": {"category": "interactive", "skip_reason": "Interactive VPN builder with API writes"},
        "153": {
            "category": "resource_intensive",
            "skip_reason": "Bulk org data collection - runs 57 API calls, resource intensive",
        },
        "70": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "71": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "72": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "88": {"category": "interactive_safe", "skip_reason": "Requires AP model selection"},
        "25": {"category": "safe"},
        "196": {
            "category": "interactive_safe",
            "skip_reason": "Prompts for the per-device detail preference",
        },
        "197": {"category": "interactive_safe", "skip_reason": "Requires site + client + VLAN selection"},
        "198": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "199": {"category": "interactive_safe", "skip_reason": "Requires site + webhook selection"},
        "200": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "201": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "202": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "203": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "209": {"category": "interactive_safe", "skip_reason": "Requires site and beacon selection"},
        "210": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "211": {"category": "interactive_safe", "skip_reason": "Requires site and asset filter selection"},
        "212": {"category": "interactive_safe", "skip_reason": "Requires site and asset selection"},
        "213": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "214": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "215": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "216": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "217": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "218": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "219": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "220": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "221": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "222": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "223": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "224": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "225": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "226": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "227": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "228": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "229": {"category": "interactive_safe", "skip_reason": "Requires site and zone type selection"},
        "230": {"category": "safe"},
        "231": {"category": "safe"},
        "232": {"category": "safe"},
        "233": {"category": "safe"},
        "234": {"category": "safe"},
        "235": {"category": "interactive_safe", "skip_reason": "Requires a count operation choice"},
        "236": {"category": "interactive_safe", "skip_reason": "Requires a count operation and site"},
        "237": {"category": "interactive_safe", "skip_reason": "Requires a count operation and MSP ID"},
        "259": {"category": "interactive_safe", "skip_reason": "Requires a simple endpoint operation choice"},
        "260": {"category": "interactive_safe", "skip_reason": "Requires a simple endpoint operation and org"},
        "261": {"category": "interactive_safe", "skip_reason": "Requires a simple endpoint operation and site"},
        "262": {"category": "interactive_safe", "skip_reason": "Requires a simple endpoint operation and MSP ID"},
        "263": {
            "category": "interactive_safe",
            "skip_reason": "Requires a site SLE endpoint operation and identifier prompts",
        },
        "264": {
            "category": "interactive_safe",
            "skip_reason": "Requires a site map endpoint operation and identifier prompts",
        },
        "265": {
            "category": "interactive_safe",
            "skip_reason": "Requires a site detail endpoint operation and identifier prompts",
        },
        "266": {
            "category": "interactive_safe",
            "skip_reason": "Requires an org detail endpoint operation and identifier prompts",
        },
        "267": {
            "category": "interactive_safe",
            "skip_reason": "Requires an MSP detail endpoint operation and identifier prompts",
        },
        "268": {
            "category": "interactive_safe",
            "skip_reason": "Requires an endpoint operation choice and identifier prompts",
        },
        # WHY: issue #2985. The scan reads alarms, switch events, and Marvis config actions,
        # and it writes nothing back to the Mist cloud. The organization comes from the cache
        # or the environment, so no prompt blocks an automated pass.
        "269": {"category": "safe"},
        # WHY: issue #3299. Menu 270 exports the Marvis Actions of the organization, and mode 3
        # marks the open actions of the selected topics as resolved. The operations portal runs
        # only `safe` and `interactive_safe` rows, and the user requires the portal, so the row
        # is `interactive_safe` and not `destructive`. Mode 3 still counts as safe for three
        # reasons. It writes an action status only and never a device configuration. The Mist UI
        # can set each action back to Open. It sends no request until the operator types
        # RESOLVE and the target count, which no automated pass can produce. The default mode 1
        # reads only, so an unattended `--testinteractive` pass writes a report and changes nothing.
        "270": {
            "category": "interactive_safe",
            "skip_reason": "Requires a mode, a category, and a subcategory choice",
        },
        # WHY: Menu 271 reads only organization subscription, license usage, and JSI contract data,
        # then writes two local reports. It changes no Mist object, sends no update request, and
        # needs no operator prompt, because it resolves the organization from the cache or the
        # environment.
        "271": {"category": "safe"},
        # WHY: Menu 272 gives operators one read-only certificate expiry report across device
        # certificates, RadSec, NAC, SSO, PSK portal, and CA sources. Mist raises certificate
        # alerts on a fixed expiry calendar, but the portal does not show one renewal worklist.
        # The entry stays `safe` because it only reads Mist API data and writes CertificateExpiry.csv.
        "272": {"category": "safe"},
        # WHY: Admin and API token hygiene is read-only and safe for automated tests because it
        # reads administrator, organization token, and organization setting metadata. It writes
        # reports only under `data/`, and it never prints or stores token key values.
        "273": {"category": "safe"},
        # WHY: Menu 274 is safe because it only reads organization PSKs, WLANs, and WLAN templates.
        # It writes PskHygiene.csv through the normal export path, and it never writes passphrase
        # or old_passphrase values. The report states that site-level WLANs are outside scope.
        "274": {"category": "safe"},
        # WHY: Menu 275 only reads organization templates, WLANs, device profiles, sites, and site
        # variables, then writes CSV reports. It is safe for --test because it prompts for nothing
        # and does not change Mist configuration.
        "275": {"category": "safe"},
        # WHY: Menu 276 is a read-only organization settings audit that writes
        # OrgSecurityPosture.csv and uses fixture data in --test.
        "276": {"category": "safe"},
        # WHY: menu 277 gives NOC engineers one organization-wide switch scorecard without
        # repeated site-page checks.
        "277": {"category": "safe"},
        # WHY: Menu 278 is a read-only organization AP health export. It mirrors the Mist
        # Access Points page tiles across all sites, writes operator evidence to
        # data/ApScorecard.csv and data/ApScorecardBySite.csv, and uses the existing org
        # device statistics pagination seam instead of a custom loop.
        "278": {"category": "safe"},
        # WHY: menu 279 is safe because it reads organization gateway statistics only, writes
        # report files under data/, and makes no Mist configuration change.
        "279": {"category": "safe"},
        # WHY: Menu 280 reads recent alarms and writes a shift handover digest without
        # changing Mist cloud state. Menu 281 changes alarm acknowledgement state, so it
        # stays in the destructive category, requires the operator to type `ACK <count>`,
        # and supports `--dry-run` for a no-change preview.
        "280": {"category": "safe"},
        "281": {
            "category": "destructive",
            "skip_reason": (
                "DESTRUCTIVE: Menu 281 acknowledges Mist alarms; requires typed ACK <count> "
                "confirmation and supports --dry-run."
            ),
        },
        # WHY: Menu 282 is safe because it reads Mist rogue, WLAN, and site setting evidence,
        # then writes local evidence files only. PCI DSS 4.0 requires evidence of rogue and
        # unknown wireless access point detection, so this operation packages detection rows,
        # site detection settings, and a short evidence summary for review.
        "282": {"category": "safe"},
        # WHY: menu 283 starts one Mist synthetic test only after an explicit y/N confirmation.
        # It is interactive because it prompts for a site, scope, optional device, and test
        # parameters. The operation masks RADIUS secrets and writes only a safe request summary
        # and result.
        "283": {
            "category": "interactive",
            "skip_reason": "Requires a site, an optional device, and a y/N confirmation",
        },
        # WHY: menu 284 tests one guest portal SMS provider setup. It is interactive because it
        # asks for hidden credentials, confirms before it sends a test message, calls one
        # /api/v1/utils/ provider test endpoint, and writes a credential-free result row.
        "284": {
            "category": "interactive",
            "skip_reason": "Requires hidden provider credentials and a y/N confirmation",
        },
        # WHY: menu 285 validates one Access Assurance identity provider credential before a
        # cutover. It is interactive because it asks for a provider, a username, a hidden
        # password, and a final y/N confirmation before it sends the credential to Mist. The
        # operation writes only the safe verdict and returned attributes, so the password never
        # enters the export path.
        "285": {
            "category": "interactive",
            "skip_reason": "Requires a provider, a username, a hidden password, and a y/N confirmation",
        },
        # WHY: Client CoA, reauthentication, disconnect, guest unauthorize, and rogue client
        # deauth can drop live sessions, so menu 286 is destructive and requires typed target
        # confirmation plus dry-run support.
        "286": {
            "category": "destructive",
            "skip_reason": (
                "DESTRUCTIVE: Menu 286 disconnects or reauthenticates live client sessions; requires typed "
                "target confirmation and must not run in automated safe or fast tests."
            ),
        },
        # WHY: Menu 287 moves an existing Mist device configuration to an unassigned
        # replacement during an RMA. It is destructive because the Mist cloud changes
        # inventory assignment and configuration ownership. The operation requires the
        # typed word REPLACE, writes a backup under data/rma_backups/ before the request,
        # and supports --dry-run so an operator can prove the path without changing Mist.
        "287": {
            "category": "destructive",
            "skip_reason": (
                "DESTRUCTIVE: Menu 287 moves a device configuration for an RMA; requires typed REPLACE "
                "confirmation and supports --dry-run."
            ),
        },
        # WHY: Menu 288 prints SSR registration commands for a NOC engineer who must manually
        # onboard a Session Smart Router. The read is safe and has no prompt, but the optional
        # file write asks y/N because the command text can include a live registration code.
        # Keep the row in `interactive_safe` so `--testinteractive` can skip it with the
        # write-prompt reason.
        "288": {
            "category": "interactive_safe",
            "skip_reason": (
                "Prompts before writing `data/SsrRegistrationCommands.txt` with "
                "`Write registration commands to data/SsrRegistrationCommands.txt? (y/N):`"
            ),
        },
        # WHY: A NOC engineer needs a site-scoped client fingerprint census before NAC policy
        # design and capacity planning. The operation prompts for one site and one OpenAPI
        # distinct field, then exports a read-only count report.
        "289": {
            "category": "interactive_safe",
            "skip_reason": "Requires a site prompt and a distinct-field prompt.",
        },
        # WHY: Menu 290 starts bounded RF diagnostics only after an operator confirmation. The
        # operation can run AP spectrum analysis or client RF diagnostic recording, and it stops
        # a recording in a finally block so Ctrl+C does not leave cloud work running.
        "290": {
            "category": "interactive",
            "skip_reason": "Requires a mode, a site, target values, and a y/N confirmation",
        },
        # WHY: this destructive site RRM action must capture the current plan before it
        # changes channels or power, and typed confirmation keeps accidental optimize or
        # reset requests from reaching Mist.
        "291": {
            "category": "destructive",
            "skip_reason": (
                "DESTRUCTIVE: Menu 291 changes AP radio state; requires typed OPTIMIZE or RESET "
                "confirmation and supports --dry-run."
            ),
        },
        # WHY: menu 292 imports PSKs, user MACs, and assets into Mist Cloud from CSV
        # files under data/. It creates or updates cloud records, so it is destructive
        # and must stay behind the exact IMPORT <row_count> confirmation and --dry-run
        # support.
        "292": {
            "category": "destructive",
            "skip_reason": (
                "DESTRUCTIVE: Menu 292 creates Mist records from CSV; requires typed IMPORT <row_count> "
                "confirmation and supports --dry-run."
            ),
        },
        # WHY: Menu 293 changes Mist Edge organization inventory, site assignment, tunnel
        # data ports, and firmware state. It is destructive, so the operator must use
        # the sub-menu typed confirmation words and dry-run mode before any live request.
        "293": {
            "category": "destructive",
            "skip_reason": (
                "DESTRUCTIVE: Menu 293 changes Mist Edge inventory, site assignment, tunnel data ports, "
                "and firmware state; requires typed confirmation and a live Mist tenant."
            ),
        },
        # WHY: Juniper RMA correlation (menus 294 to 304). The menus read Juniper
        # service APIs over HTTPS with OAuth 2.0, and they write local exports only. They never
        # write to Juniper. They need settings from .env, so each row is interactive_safe. A runtime
        # guard refuses live calls under --test and --testinteractive unless JUNIPER_LIVE_TESTS=1 is set.
        "294": {"category": "interactive_safe", "skip_reason": "Requires Juniper settings and a date window"},
        "295": {"category": "interactive_safe", "skip_reason": "Requires Juniper settings and an identifier"},
        "296": {"category": "interactive_safe", "skip_reason": "Requires Juniper settings and an RMA number"},
        "297": {"category": "interactive_safe", "skip_reason": "Requires Juniper settings and a request key"},
        "298": {"category": "interactive_safe", "skip_reason": "Requires Juniper settings"},
        "299": {"category": "interactive_safe", "skip_reason": "Requires Juniper settings"},
        "300": {"category": "interactive_safe", "skip_reason": "Requires Juniper settings and a date window"},
        "301": {"category": "interactive_safe", "skip_reason": "Requires Juniper settings in .env"},
        "302": {"category": "interactive_safe", "skip_reason": "Requires Juniper settings and Mist tickets"},
        "303": {"category": "interactive_safe", "skip_reason": "Requires Juniper settings and an identifier"},
        "304": {"category": "interactive_safe", "skip_reason": "Requires Juniper settings and serial numbers"},
        "305": {
            "category": "destructive",
            "skip_reason": (
                "DESTRUCTIVE: Menu 305 changes organization policies and removes site overrides; "
                "requires typed CONFIGURE and verified complete settings backups, supports --dry-run."
            ),
        },
        "306": {
            "category": "destructive",
            "skip_reason": (
                "DESTRUCTIVE: Menu 306 restores firmware policies from private backups; "
                "requires typed RESTORE and verified recovery backups, supports --dry-run."
            ),
        },
        "307": {"category": "safe"},
        "308": {"category": "safe"},
        "309": {
            "category": "resource_intensive",
            "skip_reason": (
                "Opens a shell on every connected EX switch - resource intensive, requires a typed confirmation"
            ),
        },
        "310": {
            "category": "destructive",
            "skip_reason": "DESTRUCTIVE: A new lab switch or gateway template requires an MSP login and typed CONFIRM.",
        },
        "238": {"category": "interactive_safe", "skip_reason": "Requires an MSP ID"},
        "240": {
            "category": "interactive_safe",
            "skip_reason": "Requires an org and a security intelligence profile choice",
        },
        # WHY: menu 241 starts a local web server that runs until an operator stops it. An
        # automated pass would therefore never reach menu 242. The gateway reads Mist Cloud
        # and never writes it, so the row is `interactive_safe` and not `destructive`.
        "241": {
            "category": "interactive_safe",
            "skip_reason": (
                "Menu 241 starts the metrics gateway on port 8057 and serves until an operator "
                "stops it. The menu needs an org choice and a browser or a monitoring system."
            ),
        },
        "242": {
            "category": "interactive_safe",
            "skip_reason": "Requires an SSID input and reads effective WLANs for every site",
        },
        # WHY: menu 243 only reads three checked-in files and writes one MIB. It never calls Mist Cloud.
        "243": {
            "category": "safe",
        },
        # WHY: menu 244 is a read-only Mist Cloud search that prompts for a site, so it is
        # `interactive_safe` like the other site-scoped search menus (215-229).
        "244": {
            "category": "interactive_safe",
            "skip_reason": "Requires site selection",
        },
        # WHY: menu 245 reads one org status object and writes one row. It never writes Mist Cloud,
        # so the row is `interactive_safe` and not `destructive`. The org prompt keeps it out of
        # the plain `safe` set, like menu 238.
        "245": {
            "category": "interactive_safe",
            "skip_reason": "Requires an org selection",
        },
        # WHY: menu 246 reads one call troubleshooting record and never writes Mist Cloud.
        "246": {
            "category": "interactive_safe",
            "skip_reason": "Requires a site, a client MAC, and a meeting ID",
        },
        # WHY: menu 247 verifies a single-use email change token. The call applies the email
        # change on a 200, so the row is `interactive_safe` and not `destructive`, because it
        # targets the operator's own account and the token is the authorization. An automated
        # pass cannot answer the token prompt, so the skip reason records that need.
        "247": {
            "category": "interactive_safe",
            "skip_reason": "Requires an email change token from the Mist email",
        },
        # WHY: menus 248-253 and 255 read organization data and write exports without changing Mist Cloud.
        "248": {"category": "safe"},
        # WHY: menu 249 reads organization devices and writes only local export data.
        "249": {"category": "safe"},
        # WHY: menu 250 reads organization variables and writes only local export data.
        "250": {
            "category": "safe",
        },
        # WHY: menu 251 reads organization user MAC assignments and writes only local export data.
        "251": {"category": "safe"},
        # WHY: menu 252 reads organization other-device events and writes only local export data.
        "252": {"category": "safe"},
        # WHY: menu 253 reads the organization Mist Edges and writes only local export data.
        "253": {"category": "safe"},
        # WHY: menu 254 is a read-only inventory search that prompts for optional filters.
        "254": {
            "category": "interactive_safe",
            "skip_reason": "Requires an organization selection and optional search filters",
        },
        # WHY: menu 255 reads organization PSK portal logs and writes only local export data.
        "255": {"category": "safe"},
        # WHY: menu 256 reads organization webhook deliveries and prompts for a webhook selection.
        "256": {
            "category": "interactive_safe",
            "skip_reason": "Requires an organization and webhook selection",
        },
        # WHY: menu 257 reads NAC client records for a selected site and never writes Mist Cloud.
        "257": {
            "category": "interactive_safe",
            "skip_reason": "Requires site selection",
        },
        # WHY: menu 258 reads other-device events for a selected site and writes only local
        # export data. The site prompt makes this interactive_safe, not safe.
        "258": {
            "category": "interactive_safe",
            "skip_reason": "Requires a site selection",
        },
        # WHY: menu 239 starts a local web server and drives a firmware upgrade, so it writes
        # device state. The fail-closed guardrail needs this row or the build breaks.
        #
        # Issue #2065: the portal used to sit at menu 238. Menu 238 reached `main` first as
        # the MSP license export, which is `interactive_safe` and therefore runs under
        # `--testinteractive`. Keeping both at 238 would have let one merge resolution start
        # a firmware upgrade portal inside an automated test pass, so the portal moved to 239.
        "239": {
            "category": "destructive",
            "skip_reason": (
                "DESTRUCTIVE: Menu 239 starts the upgrade capture portal on port 8056 and "
                "drives a firmware upgrade for the selected site. The menu needs a browser "
                "and a live Mist test tenant."
            ),
        },
        "186": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Deletes all generated cache CSV files"},
        "58": {"category": "safe"},
        "187": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Creates config objects in destination org"},
        # Site Stats, Metrics & Channel Planning (178-185)
        "80": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "81": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "82": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "83": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "84": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "85": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "86": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        "23": {"category": "safe"},
        # HA Gateway Cluster Info (186)
        "87": {"category": "interactive_safe", "skip_reason": "Requires site selection"},
        # Org Device Inventory Summary (187) - fully automated, no user input required
        "13": {"category": "safe"},
        # ------------------------------------------------------------------
        # Feature 1020 (safe --test clean run): explicit classification of the
        # 60 previously-unregistered menu_actions keys. Each category was
        # decided from the handler's real read-only versus state-changing
        # behavior (see research.md R1). Read-only exporters are "safe";
        # heavy sweeps are "resource_intensive". Write/create operations are
        # "destructive". Ticket viewing prompts for a selection so it is
        # "interactive". This removes reliance on the fail-closed default for
        # any currently-reachable option.
        # ------------------------------------------------------------------
        # --- read-only org/site/device/template/admin exports (safe) --------
        "1": {"category": "safe"},  # OrgSiteExporter.sites - read-only site list export.
        "2": {"category": "safe"},  # OrgSiteExporter.sites_with_location - read-only export.
        "3": {"category": "safe"},  # OrgSiteExporter.sites_list_api - read-only list-API export.
        "4": {"category": "safe"},  # Guest users export - read-only CSV export.
        "5": {"category": "safe"},  # OrgExportUtils.e911_report - read-only report export.
        "6": {"category": "safe"},  # Site config analysis scan - read-only deviation report.
        "7": {"category": "safe"},  # Site inventory health analysis - read-only report.
        "8": {"category": "safe"},  # OrgInventoryExporter.inventory - read-only export.
        "9": {"category": "safe"},  # OrgInventoryExporter.devices - read-only export.
        "10": {"category": "safe"},  # OrgInventoryExporter.devices_with_site_info - read-only export.
        "11": {"category": "safe"},  # OrgInventoryExporter.gateways_with_site_info - read-only export.
        "12": {"category": "safe"},  # OrgInventoryExporter.combined_inventory_with_site_info - read-only.
        "15": {"category": "safe"},  # OrgDeviceStatsExporter.device_stats - read-only export.
        "16": {"category": "safe"},  # OrgDeviceStatsExporter.vpn_peer_stats - read-only export.
        "17": {"category": "safe"},  # OrgDeviceStatsExporter.switch_vc_stats - read-only export.
        "20": {"category": "safe"},  # OrgAlarmEventExporter.alarms - read-only export.
        "21": {"category": "safe"},  # OrgAlarmEventExporter.device_events - read-only export.
        "22": {"category": "safe"},  # Audit logs export - read-only export.
        "24": {"category": "safe"},  # OrgClientSecurityExporter.security_events - read-only export.
        "27": {"category": "safe"},  # OrgClientSecurityExporter.wireless_clients - read-only export.
        "28": {"category": "safe"},  # OrgClientSecurityExporter.wired_clients - read-only export.
        "29": {"category": "safe"},  # OrgClientSecurityExporter.rogue_clients - read-only export.
        "30": {"category": "safe"},  # OrgClientSecurityExporter.rogue_aps - read-only export.
        "31": {"category": "safe"},  # Gateway management overlay IPs - read-only export.
        "32": {"category": "safe"},  # Gateway templates - read-only export.
        "33": {"category": "safe"},  # GatewayTestExporter.synthetic_tests - read-only export.
        "34": {"category": "safe"},  # GatewayTestExporter.test_results_by_site - read-only export.
        "35": {"category": "safe"},  # WAN override compliance report - read-only (verified: WanOverrideWalker.walk).
        "36": {"category": "safe"},  # WAN port IP conflict analysis - read-only (verified: analyze + export report).
        "37": {"category": "safe"},  # OrgTemplateExporter.all_templates - read-only export.
        "38": {"category": "safe"},  # OrgTemplateExporter.network_templates - read-only export.
        "39": {"category": "safe"},  # OrgTemplateExporter.rf_templates - read-only export.
        "40": {"category": "safe"},  # OrgTemplateExporter.ap_templates - read-only export.
        "41": {"category": "safe"},  # OrgTemplateExporter.switch_templates - read-only export.
        "42": {"category": "safe"},  # OrgAdminExporter.licenses - read-only export.
        "43": {"category": "safe"},  # OrgAdminExporter.usage - read-only export.
        "44": {"category": "safe"},  # OrgConfigExporter.psks - read-only export.
        "45": {"category": "safe"},  # OrgConfigExporter.webhooks - read-only export.
        "46": {"category": "safe"},  # OrgConfigExporter.wlans - read-only export.
        "47": {"category": "safe"},  # OrgAdminExporter.api_tokens - read-only export.
        "48": {"category": "safe"},  # OrgAdminExporter.admins - read-only export.
        "49": {"category": "safe"},  # OrgAdminExporter.sso - read-only export.
        "50": {"category": "safe"},  # OrgConfigExporter.mx_edges - read-only export.
        "51": {"category": "safe"},  # OrgExportUtils.sle_metrics - read-only export.
        "52": {"category": "safe"},  # OrgExportUtils.sites_sle_summary - read-only export.
        "53": {"category": "safe"},  # OrgExportUtils.insight_metrics - read-only export.
        "54": {"category": "safe"},  # Const definitions export - read-only export.
        "55": {"category": "safe"},  # OrgExportUtils.ospf_stats - read-only export.
        "56": {"category": "safe"},  # OrgExportUtils.jsi_pbn - read-only export.
        "57": {"category": "safe"},  # OrgExportUtils.jsi_sirt - read-only export.
        "204": {"category": "safe"},  # OrgExportUtils.jsi_assets - read-only export (spec 865 / #1373).
        "205": {"category": "safe"},  # OrgExportUtils.mist_edge_events - read-only export (spec 866 / #1374).
        "188": {"category": "safe"},  # OrgTicketManager.list_tickets - read-only ticket list export (no selection).
        "193": {"category": "safe"},  # OrgTicketManager.export_ticket_details - read-only (exports all, no selection).
        # Read-only, but it prompts the operator to pick a CSV, so it is not unattended.
        "195": {
            "category": "interactive_safe",
            "skip_reason": "Prompts the operator to choose a CSV file from data/",
        },
        # --- heavy sweeps (resource_intensive) ------------------------------
        "14": {
            "category": "resource_intensive",
            "skip_reason": "Virtual chassis conversion status for all switches - resource intensive",
        },
        "18": {
            "category": "resource_intensive",
            "skip_reason": "Gateway device stats with freshness check - resource intensive",
        },
        # --- ticket write operations (destructive) --------------------------
        "189": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Creates a new organization support ticket"},
        "190": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Adds a comment to a live support ticket"},
        "191": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Updates fields on an existing support ticket"},
        "194": {"category": "destructive", "skip_reason": "DESTRUCTIVE: Clone Device Config to Gateway Template"},
        "206": {
            "category": "destructive",
            "skip_reason": "DESTRUCTIVE: Modifies org synthetic_test.custom_probes",
        },
        "207": {
            "category": "destructive",
            "skip_reason": (
                "DESTRUCTIVE: Menu 207 mutates AP-to-device-profile bindings across every "
                "site in the selected organization; requires a live Mist test tenant."
            ),
        },
        "208": {
            "category": "destructive",
            "skip_reason": (
                "DESTRUCTIVE: Menu 208 reverts a prior AP-to-device-profile migration by "
                "reassigning each listed AP back to its original device profile; "
                "requires the backup file written by menu 207."
            ),
        },
        # --- ticket viewer (interactive selection) --------------------------
        "192": {"category": "interactive", "skip_reason": "View support ticket - requires interactive selection"},
    }

    # Wave 1 deterministic baseline map used by routing guardrail tests.
    # This remains intentionally small and representative for compliance checks.
    WAVE1_ENTRY_ROUTING_BASELINE: dict[str, str] = {
        "102": "websocket",
        "62": "interactive_safe",
        "97": "resource_intensive",
        "120": "websocket",
        "154": "destructive",
        "158": "destructive",
        "156": "destructive",
        "141": "interactive",
        "26": "safe",
        "58": "safe",
        "187": "destructive",
    }

    # Wave 1 deterministic safety-boundary baseline used by classification guardrails.
    # Feature 1020: the former "9999" sentinel was a key absent from menu_actions that only
    # read True under the old fail-open default. Replaced with real safe key "13" now that the
    # default is fail-closed (an unregistered key like "9999" is now correctly is_safe()==False).
    WAVE1_SAFETY_CLASSIFICATION_BASELINE: dict[str, list[str]] = {
        "safe_true": ["26", "58", "13"],
        "safe_false": ["120", "154", "158", "155", "156", "187"],
        "interactive_safe_true": ["62"],
        "interactive_safe_false": ["154", "141", "187"],
        "destructive_markers": ["154", "158", "155", "156", "171", "159", "187"],
    }

    # Categories that are safe for --test (fully automated, no user input)
    SAFE_CATEGORIES = frozenset({"safe"})
    OFFLINE_SAFE_OPTIONS = frozenset({"243"})  # Menu 243 reads checked-in files and needs no Mist API token.
    # Categories that are safe for --testinteractive (need site but automatable)
    INTERACTIVE_SAFE_CATEGORIES = frozenset({"interactive_safe"})
    # Categories always skipped
    SKIP_CATEGORIES = frozenset(
        {
            "destructive",
            "wip",
            "resource_intensive",
            "websocket",
            "continuous_loop",
            "interactive",
            # Feature 1020: fail-closed fallback category for any option absent from _REGISTRY.
            # Membership here excludes it from both SAFE_CATEGORIES and INTERACTIVE_SAFE_CATEGORIES,
            # so an unclassified option can never run in --test or --testinteractive.
            "unregistered",
        }
    )

    @classmethod
    def get(cls, option: str) -> _OptionEntry:
        """Return classification for *option*.

        Registered options return their explicit entry. Unregistered options fail **closed**:
        they return the ``unregistered`` category (a SKIP_CATEGORIES member) rather than defaulting
        to ``safe``, so an unclassified/forgotten menu option is never auto-run (feature 1020).
        """
        entry = cls._REGISTRY.get(str(option))
        if entry is not None:
            return entry
        # WHY: fail closed - an unknown option must never be treated as safe-to-run automatically.
        logger.warning(
            "OperationRegistry: option %s not registered, failing closed as 'unregistered' (not run)", option
        )
        return {
            "category": "unregistered",
            "skip_reason": "Unregistered menu option - fail-closed pending classification",
        }

    @classmethod
    def is_safe(cls, option: str) -> bool:
        """True if *option* can run in ``--test`` mode."""
        return cls.get(option)["category"] in cls.SAFE_CATEGORIES

    @classmethod
    def requires_api_token(cls, option: str) -> bool:
        """True if *option* needs a Mist API token during ``--test``."""
        is_safe_option = cls.is_safe(option)  # Limit token checks to entries that --test could execute.
        is_offline_option = str(option) in cls.OFFLINE_SAFE_OPTIONS  # Keep checked-in-file checks offline.
        return is_safe_option and not is_offline_option  # API-backed safe entries need a token to run.

    @classmethod
    def is_interactive_safe(cls, option: str) -> bool:
        """True if *option* can run in ``--testinteractive`` mode."""
        return cls.get(option)["category"] in cls.INTERACTIVE_SAFE_CATEGORIES

    @classmethod
    def skip_reason(cls, option: str) -> str:
        """Return skip reason or empty string."""
        return cls.get(option).get("skip_reason", "")

    @classmethod
    def skip_category(cls, option: str) -> str:
        """Return skip category name."""
        return cls.get(option)["category"]

    @classmethod
    def safe_options(cls, all_options: Iterable[str]) -> list[str]:
        """Return sorted list of options safe for ``--test``."""
        return _sort_options(o for o in all_options if cls.is_safe(o))

    @classmethod
    def interactive_safe_options(cls, all_options: Iterable[str]) -> list[str]:
        """Return sorted list of options safe for ``--testinteractive``."""
        return _sort_options(o for o in all_options if cls.is_interactive_safe(o))

    @classmethod
    def unsafe_options(cls, all_options: Iterable[str]) -> list[str]:
        """Return sorted list of options NOT safe for ``--test``."""
        return _sort_options(o for o in all_options if not cls.is_safe(o))

    @classmethod
    def registered_options(cls) -> set[str]:
        """Return the set of all explicitly-registered option keys.

        Feature 1020: the exhaustive menu/registry coverage guardrail asserts this is a superset of
        every ``MistHelper.menu_actions`` key, so any menu addition without a matching classification
        fails CI immediately instead of silently falling through to the fail-closed default.
        """
        return set(cls._REGISTRY.keys())

    @classmethod
    def wave1_entry_routing_baseline(cls) -> dict[str, str]:
        """Return a copy of the Wave 1 routing baseline map for deterministic tests."""
        return dict(cls.WAVE1_ENTRY_ROUTING_BASELINE)

    @classmethod
    def wave1_safety_classification_baseline(cls) -> dict[str, list[str]]:
        """Return a copy of the Wave 1 safety classification baseline for deterministic tests."""
        return {key: list(values) for key, values in cls.WAVE1_SAFETY_CLASSIFICATION_BASELINE.items()}
