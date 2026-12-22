# Web Portal

MistHelper includes a Flask-based web portal for browser access to data, operations, and map viewing.

## Quick Start

```powershell
# Local development (Windows)
python MistHelper.py --web-portal

# Container (runs automatically alongside SSH)
podman compose up -d
```

Open http://localhost:8055 in your browser.

Caution: the command above starts the production local stack. If you start a
container for a test, for a debug session, or for an end-to-end run, obey the
policy in [Container Setup](Container-Setup.md#test-and-debug-containers). Start
the container inside the compose group. Name it
`misthelper-tmp-<issue|pr><number>-<slug>`. Publish a port in the range 9600
through 9699. Remove the container when the test ends. A test container that
publishes 8055 takes the port from the running portal, and the portal then stops
answering.

## Sign in to Mist

The licensing pages have a browser sign-in form. Each browser uses its own Mist account for licensing reads and downloads.
See the [licensing guide](../licensing-comparison.md#sign-in) for the cloud selection and second-factor step.

The [server settings](../licensing-comparison.md#server-settings) describe
`MISTHELPER_LICENSING_CREDENTIAL_MODE`, the session lifetime, and the `WEB_CONCURRENCY=1` requirement.
Shared environment mode requires an explicit setting. A failed browser sign-in does not select the server account.

Other portal operations still use the launcher's Mist session.
[Sign in for an MSP run](../operator-guide.md#sign-in-for-an-msp-run) describes that workflow.
Issue #4936 remains open for broader operations-portal integration.

## Campus fabric address preview

Open **Operations** and select **Campus fabric lab tools**.
Use HTTPS or a local loopback connection. Shared environment mode cannot provide an operator session.
If the portal requests an MSP account, use the sign-in link in a new tab.
Return to the preview tab and select **Check MSP access**.

Enable JavaScript for the campus preview.
The portal hides the form and results when you leave the tab.
It checks the original MSP session when you return and every 15 seconds while the tab stays visible.
If the session changes, expires, or fails verification, the portal removes the form and results.
Open a new preview from Operations.

To label the preview, select **Select organizations and sites** before you enter addresses.
Select different source and destination organizations. Select **Read sites**.
Select one site from each list. To return to the manual form, select **Cancel site selection**.
The directory combines MSP grants. It accepts up to 200 organizations and one complete page of up to 100 sites per organization.
The portal checks the selections again before it shows their names and identifiers with the result.
This does not verify a common MSP, read site settings, or authorize a change.

### Compare devices

1. Select **Compare devices, review a lab switch template, or check a result**.
2. Select an MSP and different source and lab organizations. Select one site in each organization.
3. Leave the template and address fields empty. Select **Read both device lists**.
4. Select individual source devices, device types, or both. Select at least one component.
5. Select **Check both lists again and compare devices**.

The report shows requested components and device shortages by type. It cannot authorize a change.
Compare the reported model codes for each selected type. An equal switch count can hide a different model.
`unavailable` means Mist did not supply the model. The report does not infer a device pair or a fabric role.
If a model changes before the comparison, read both device lists again.
Select **Fabric topology** to compare site EVPN roles for selected source switches with all lab switches.
The worker checks up to five site topologies per site. It does not send switch MAC addresses to the browser.
`none` is a reported role. `unavailable` means the worker could not verify membership.
Neither value counts as an assigned role. The report cannot prove that a lab switch is free.
Select **Switch templates** or **Gateway templates** to compare direct and derived template IDs at both sites.
The report identifies differences without changing either site. It does not determine inheritance order.
See [the device comparison limits](../cli-reference.md#compare-devices).

### Review one unattached switch template

The separate switch form requires a private operator service with campus commands.
If the service lacks these commands, the portal offers only the address preview.

1. Select **Compare devices, review a lab switch template, or check a result**.
2. Select the MSP that manages both organizations. Use its identifier if the name is unavailable.
3. Select different source and lab organizations. Select one site in each organization.
4. Enter a new name that starts with `lab-`. Enter the source prefixes, lab pool, and protected prefixes.
5. Include all management and transit routes. Select **Check the lab and review settings**.
6. Check both site identifiers, the source template, the exclusions, each translation, and the exact settings.
7. To stop, select **Cancel review**. To create the template, type `CONFIRM` and select **Create one unattached template**.

Warning: Another client can create a conflict after the last check. The template does not configure a site or verify connectivity.
The worker checks organization networks, supported switch templates, and up to five lab site EVPN topologies.
It protects reported EVPN pools and possible Mist defaults. Missing page totals or topology options block the review.
Include management, transit, and organization-wide fabric prefixes in the protected list.
If the result is unknown, do not repeat the submission.
Use the same account, MSP, organizations, sites, and name. Leave the three address fields empty.
Select **Check saved result**. Check the lab inventory before any further action.

### Preview supplied addresses

Enter source prefixes, one lab pool, and the protected lab prefixes.
Include management and transit routes. Separate entries with commas.
If you want to translate router addresses, enter them in the host field.
For EVPN, LAN gateways, or templates, expand the example below the optional JSON field.
Use `fabric` for EVPN options and networks. Include each referenced network once.
For two gateways, enter both addresses, their BGP settings, and all referenced routing policies.
Use `templates` for switch and gateway templates. Supply each template's own networks and routing policies.
To check for name conflicts, replace the example `destination_names` lists with current lab names.
Include a list for each selected template type. Use an empty list only if that type has no existing templates.
If the switch list includes `FLOOR`, the portal rejects the proposed `floor` template and shows no partial result.
If you omit `destination_names`, the portal does not compare names with the lab.
Warning: Another client can use a proposed name after the check. The portal does not reserve names.
To compare devices, include `device_pairs` under `templates`. The example shows a switch pair.
Give each device a unique alias. Match the type, model, and switch role.
For gateways, omit the role and select a gateway template.
The portal does not verify live device compatibility or assign templates.
For application policies, supply named services and network tenants. The preview preserves the order of allow and deny rules.
You can put `fabric`, `gateways`, `policies`, and `templates` in one JSON object.
Do not enter credentials, keys, or complete device exports.
Select **Calculate address pairs**.

The preview keeps the prefix sizes and the host offsets.
It uses one allocation for EVPN subnets, network gateways, BGP neighbors, template router IDs, custom service subnets, and supported policy prefixes.
It retains explicit BFD settings and the order of the policy terms.
For two external IPv4 LAN gateway groups, **Reference design comparison** shows differences from the Juniper Layer 3 eBGP MX example.
The comparison checks the local AS, group hold time, and BFD multiplier.
It identifies unavailable values separately and never changes the proposal.
If a network reference does not match a supplied record, the preview shows no partial result.
It does not verify the lab inventory, inherited settings, or peer reachability.
It uses only your entries. It does not verify the destination inventory or change Mist.
If the session expires during calculation, the portal discards the result.

## Features

- **Data Browser**: Browse, preview, search, and download the CSV and SQLite output files.
- **Operations**: Run the operations whose registry category is `safe` or `interactive_safe`.
- **Map Viewer**: View a floor plan in an interactive Plotly.js viewer with device markers.
- **WAN Dashboard**: Review authorized gateway health, inspect WAN ports and VPN peer paths, view traffic and WAN Insights, and export CSV data.
- **WebSockets**: Open a live Mist API stream, run a device utility, or use a terminal session. See [WebSockets Tab](#websockets-tab).
- **Themes**: Brand Magenta, Dark, Light, and High Contrast themes with instant switching (persisted in localStorage). Brand Magenta is the default and matches the upgrade capture portal.
- **Branding**: Customize the title, the logo, and the accent color with environment variables.

The Operations page reports an empty result from the handler outcome. A handler
that does not return an outcome keeps the legacy log-marker behavior.

## Firmware policies and recovery

Open **Operations**, then expand **Firmware Policies & Recovery**.
Menu **305** configures organization policies. Menu **306** restores firmware policies from complete private backups.
Both workflows appear beside the left menu, not above the operations page.
Model checkboxes reveal version choices. Numeric version components sort highest first.
The AP schedule defaults to every day at `02:00`.

Prepare verified backups before typed confirmation. Progress and compact scope tables remain below the workflow.
Private settings never appear in these tables.
Large bundles have no arbitrary aggregate size limit.
Request allowance waits do not expire active preparation.
An interrupted worker never repeats uncertain writes automatically.
Policy confirmation also requires each backup to pass firmware policy restoration projection.
Same-host workers share plan ownership and organization write exclusion through the private data directory.
Unrelated current settings remain unchanged. Complete private source and recovery backups remain available.
See the [restoration guide](../backup-restoration.md#exact-restoration-scope) for the user-directed scope and contract limits.

Warning: these workflows change cloud settings. Restored or enabled policies can permit later upgrades.

See the [policy guide](../org-auto-upgrade-policy.md) and [restoration guide](../backup-restoration.md) for safety and recovery rules.

## WAN Dashboard

Open the WAN Dashboard at `/wan-dashboard`. It uses the active Mist session and
the existing organization. It runs inside the current web portal and uses the
shared Redis cache. It adds no database, Redis service, web server, or port.

Use the site filter or search field to narrow the gateway table. Select
**Details** to view WAN port settings, live counters, and VPN peer paths. Select
a traffic range to view a port chart. Select a WAN Insights range to view
bandwidth, link health, and Application Health values.

Use **Export gateways** to download the filtered table. Use **Export hourly port
metrics** to download the selected port metrics. The exports neutralize
spreadsheet formulas. The page credits and follows the CC BY-NC-SA 4.0 license
of [MistCircuitStats](https://github.com/jmorrison-juniper/MistCircuitStats).

## WebSockets Tab

The WebSockets tab at `/websockets` opens the live streams of the Mist API. The
portal server holds each stream. The browser reads message sessions one time
each second. It reads terminal sessions with a long poll.

The tab gives three kinds of entry.

Select an entry in the catalog to prepare a session. Select **Cancel** to clear
the selected entry and its values before you start it. Cancel does not stop a
live session. The page ignores responses from earlier selections.

| Kind | Action | Examples |
| - | - | - |
| Channel | Subscribes to one Mist API stream and shows each message. | Device statistics, client statistics, and map locations |
| Utility | Runs one command on one device and shows the output. | Ping, traceroute, ARP table, packet capture, Top, and Monitor Traffic |
| Shell | Opens a command shell on one device. | The device shell |

The catalog holds 18 channels and 54 utilities. One channel session can follow
1 to 10 sites, devices, or maps. Each message shows the site, the device, or the
map that sent it.

Each utility has one safety class.

| Class | Effect on the device | Default state |
| - | - | - |
| `read` | Reads the device state. It changes nothing. | Available |
| `capture` | Captures packets for a selected duration of up to 3,600 seconds. It changes nothing. | Available |
| `change` | Bounces a port, runs a cable test, releases a DHCP lease, or clears sessions. | Locked |
| `shell` | Opens a command shell on the device. | Locked |

Warning: a `change` utility can stop the traffic on a production port. A shell
can change any device setting. Unlock a class only when an operator needs it.

Warning: a shell sends each key to a live device. A command can change the
device configuration.

To unlock a class, do these steps.

1. Set `PORTAL_WS_ENABLE_CHANGES` or `PORTAL_WS_ENABLE_SHELL` to `true`.
2. Restart the portal.
3. Type the device name when the tab asks for it.

The portal writes one audit line at the WARNING level for each start of a
`change` utility or a shell. The line never holds the text that you type in a
shell.

### Client suggestions

Some utility forms show client suggestions for a selected EX switch.
The portal reads wired-client records and shows only clients associated with that switch.
This lookup does not start a utility.

Keep the MAC field editable. You can enter a disconnected or unlisted client.
For SRX and SSR, enter a MAC address manually because gateway association is unverified.
Client selection does not release a lease. The utility still uses its lock and confirmation checks.

The tab obeys these session limits.

- The tab keeps 5 live sessions or fewer.
- A session stops when no page reads it for 120 seconds.
- A session stops after 30 minutes.
- You can download the messages of a session as a JSON Lines file.
- A terminal session keeps 1,024 KiB of output bytes by default.

### Terminal panel

The tab shows an xterm.js terminal panel for a shell session. It shows a
read-only xterm.js panel for Top and Monitor Traffic. The panel has a toolbar,
a terminal screen, a status line, a time notice, and a gap notice.

Top and Monitor Traffic use a fixed device screen of 80 columns and 40 rows.
The page does not fit this screen to the panel, and it sends no resize request.
The warning line says, "This view is read-only. The device sends the screen."
The Paste toolbar button and the Paste menu item are disabled.

The status line shows the session state, the terminal size, and the end reason.
The session header shows the same state names, such as `Live` and `Finished`.
For a terminal session, the header counter shows `Output: N bytes`. `N` is the
newest terminal read position. The session list item shows the state only. The
Stop button is disabled after a final state.

Select a session in the session list to show its output. The page then scrolls
to the terminal panel and replays the output that the portal holds.

A new terminal can wait for the first output from the device. Until the output
arrives, the header shows this notice.

```text
The portal waits for the first output from the device.
```

If no output arrives in 20 seconds, the header shows this notice.

```text
The device sent no output in 20 seconds. Stop this session. Start a new session after one minute.
```

A device can accept a terminal and send no output. This can occur after three
or four quick shells on one device. The Mist cloud then closes the terminal
after approximately 90 seconds. The session ends as `Failed` with this reason.

```text
The device sent no output before the Mist cloud closed the terminal. Start a new session after one minute.
```

Issue #3710 records this behavior.

If the portal cannot open the WebSocket connection, the session ends as
`Failed`. The reason names one of these causes.

```text
The Mist cloud refused the WebSocket connection with HTTP status N.
The Mist cloud did not answer the WebSocket connection in time.
The TLS check of the Mist cloud connection failed.
The portal could not find the address of the Mist cloud.
The portal could not connect to the Mist cloud.
```

A stream session tries the connection again before it ends. A refusal with an
HTTP status from 400 through 499 ends the session at once. HTTP status 408 and
429 get a new try. The operator guide gives the next step for each cause.

The time notice appears when less than two minutes remain. The gap notice shows
how many terminal bytes the portal no longer holds.

Use these copy actions.

- Select text to copy it. This setting is on by default.
- Press Ctrl+Shift+C or Ctrl+Insert to copy selected text.
- Press Ctrl+C with selected text to copy it.
- Press Ctrl+C with no selected text to send the interrupt character.
- Select Copy from the right-click menu.

Use these paste actions.

- Press Ctrl+V, Ctrl+Shift+V, or Shift+Insert.
- Select Paste from the toolbar or from the right-click menu.
- If the browser blocks clipboard read, paste text into the dialog.
- If the text has more than one line, confirm the paste first.
- `Lines: N` counts the lines. A line end at the end of the text adds no line.
- The `Paste text` label appears only with the paste text box.
- If the text is larger than 256 KiB, the page refuses it.

The page sends pasted text through xterm.js. xterm.js changes the text to the
terminal bytes that the device receives. For large paste text, the page sends
parts of 4 KiB or less. It shows a progress bar above 16 KiB.

For Ctrl+Shift+V and Shift+Insert, the page reads the clipboard directly. For
Ctrl+V, the page can use the native paste event. The preference
`ctrlVBehavior` controls that behavior.

The right-click menu has Copy, Paste, Select all, and Clear. Clear removes only
the local terminal screen. It does not stop the session.

The terminal settings are stored in browser local storage under
`misthelper.wsTerminal.prefs`. The visible settings keep copy on select,
multi-line paste confirmation, and font size. The stored settings also keep
`ctrlVBehavior` and `rightClickAction`. The A+ and A- buttons change the font
size from 10 to 28.

Select Download in the terminal toolbar to save the visible terminal history as
a text file. The file contains the xterm.js buffer text and no terminal control
codes.

### WebSockets repair notes

The WebSockets tab now owns the Mist live connections for terminal and command
sessions. This repairs two defects in the Mist software kit path.

- A device command subscribes before the trigger request. This prevents lost
  first output lines. Issue #3660 records the defect.
- Top and Monitor Traffic now use the terminal parser in xterm.js. This prevents
  split terminal control sequences from showing as stray text. Issue #3659
  records the defect.
- A terminal that gets no output from the device now shows a notice and a
  plain failed reason. Before this repair, the page showed `Live` and an empty
  screen for 90 seconds. Issue #3710 records the defect.

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `PORTAL_TITLE` | `MistHelper` | Browser tab and navbar title |
| `PORTAL_LOGO_URL` | `/static/img/logo-default.svg` | Logo image URL |
| `PORTAL_ACCENT_COLOR` | `#E20074` | Accent color for buttons and highlights |
| `PORTAL_THEME` | `magenta` | Default theme (magenta, dark, light, high-contrast) |
| `WEB_PORT` | `8055` | Web portal listen port |
| `PORTAL_ALLOWED_IPS` | *(empty = all)* | Comma-separated CIDR allowlist |
| `PORTAL_SECRET_KEY` | *(auto-generated)* | Flask session secret key |
| `PORTAL_WS_ENABLE_CHANGES` | `false` | Unlocks the `change` utilities of the WebSockets tab |
| `PORTAL_WS_ENABLE_SHELL` | `false` | Unlocks the device shell of the WebSockets tab. The EX hardware inventory action of the Multi Site tab needs it, too. See [the operator guide](../operator-guide.md#collect-ex-chassis-hardware-as-one-csv-report-or-one-xml-file) |
| `PORTAL_WS_MAX_SESSIONS` | `5` | Live WebSockets sessions, 1 to 20 |
| `PORTAL_WS_IDLE_SECONDS` | `120` | Seconds without a page read before a session stops, 30 to 3600 |
| `PORTAL_WS_BUFFER_MESSAGES` | `500` | Messages that each session keeps, 50 to 5000 |
| `PORTAL_WS_BUFFER_MB` | `8` | Megabytes that each session keeps, 1 to 64 |
| `PORTAL_WS_MAX_STREAM_MINUTES` | `30` | Minutes before a session stops, 1 to 240 |
| `PORTAL_WS_TERMINAL_HISTORY_KB` | `1024` | KiB of terminal output bytes per session, 256 to 8192 |
| `PORTAL_WS_HARDWARE_CONCURRENCY` | `3` | Shells that the EX hardware inventory action opens at the same time, 1 to 5 |

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/` | GET | Dashboard with data summary |
| `/data` | GET | Data browser page |
| `/operations` | GET | Operations page |
| `/maps` | GET | Map viewer page |
| `/wan-dashboard` | GET | WAN Dashboard page |
| `/wan-dashboard/api/overview` | GET | Read the authorized, filterable gateway overview |
| `/wan-dashboard/api/gateways/<gateway_id>/ports` | GET | Read one authorized gateway's WAN port details and peer paths |
| `/wan-dashboard/api/gateways/<gateway_id>/ports/<port_id>/traffic` | GET | Read traffic samples for a supported range |
| `/wan-dashboard/api/gateways/<gateway_id>/ports/<port_id>/insights` | GET | Read WAN Insights for a supported range |
| `/wan-dashboard/api/gateways/export` | GET | Download the selected gateway rows as CSV |
| `/wan-dashboard/api/gateways/<gateway_id>/ports/<port_id>/hourly/export` | GET | Download the hourly port metrics as CSV |
| `/health` | GET | Liveness probe. Reports that the process runs. Reads no disk. |
| `/ready` | GET | Readiness probe. Tests the data directory, the database, and the Mist session. Returns code 503 and names each failed check. |
| `/api/data/files` | GET | List data files |
| `/api/operations/list` | GET | List available operations |
| `/api/operations/run` | POST | Run an operation |
| `/api/operations/stream` | GET | SSE event stream |
| `/websockets` | GET | WebSockets page |
| `/api/websockets/catalog` | GET | List the channels, the utilities, and the state of each flag |
| `/api/websockets/sessions` | GET | List the sessions and the session limits |
| `/api/websockets/sessions` | POST | Start a session |
| `/api/websockets/sessions/<session_id>/messages` | GET | Read the new messages of a message session |
| `/api/websockets/sessions/<session_id>/terminal` | GET | Read the terminal bytes of a terminal session |
| `/api/websockets/sessions/<session_id>/stop` | POST | Stop a session |
| `/api/websockets/sessions/<session_id>/input` | POST | Send terminal input text to a shell |
| `/api/websockets/sessions/<session_id>/resize` | POST | Send the terminal size to a shell |
| `/api/websockets/sessions/<session_id>` | DELETE | Remove an ended session |
| `/api/websockets/sessions/<session_id>/download` | GET | Download the messages of a session |
| `/api/websockets/sites/<site_id>/devices` | GET | List the devices of a site for a picker |
| `/api/websockets/sites/<site_id>/maps` | GET | List the maps of a site for a picker |
| `/api/websockets/sites/<site_id>/assets` | GET | List the BLE assets of a site for a picker |
| `/api/websockets/sites/<site_id>/maps/<map_id>/sdkclients` | GET | List the SDK clients of a map for a picker |
| `/api/websockets/mxedges` | GET | List the Mist Edges for a picker |
