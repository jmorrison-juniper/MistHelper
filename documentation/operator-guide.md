# Operator guide

This page holds the day-to-day operator content that the `README.md` file
carried before issue #3428. The README is now the entry point that answers what
MistHelper is and how to start the container. This page tells you what to do
next.

Read [the container deployment page](container-deployment.md) first if the stack
does not start.

## The menu

The tool holds **303 operations**, numbered 1 to 304 with one gap at 152.
Menu 0 is Exit. Read [the menu reference](menu_reference.md) for the full list,
which is generated from the code.

Menu 259 runs no-identifier Mist get and list endpoints from a prompt. Menu
260 runs org-scoped endpoints. Menu 261 runs site-scoped endpoints. Menu 262
runs MSP-scoped endpoints. Together they cover 152 unique simple endpoint
operations from issue #1807.

Menus 263 through 268 run the remaining read-only endpoint families. They group
SLE, map, site detail, org detail, MSP detail, and other endpoints by prompt
flow. Menus 259 through 268 each map to the Mist API endpoint families named in
[the menu API endpoint map](menu-api/README.md).

Menu 270 exports the Marvis Actions of an organization to a CSV file and to the
database. You can filter the actions by category and by subcategory. Mode 1
exports every action. Mode 2 exports the open actions, and mode 4 exports the
closed actions. Each exported row also holds the status, the resolve time, and
the acknowledge values of its Marvis alarm.

Mode 3 marks the open actions of the selected topics as resolved, with a
resolution code and a comment. Mode 3 sends no request until you type `RESOLVE`
and the action count. Read
[the Marvis Actions API endpoint report](marvis-actions-api-endpoints.md)
for every API call that the menu makes.

Menu 271 exports subscription and contract expiry reports. Use it to find
license and support renewal risk.

Menu 272 exports a certificate expiry report. Use it to plan certificate renewal
work across Mist sources.

Menu 273 exports admin and API token hygiene reports. Use it to review broad
admin access and idle tokens.

Menu 274 exports a PSK hygiene report. Use it to find expired, weak, and
unmatched organization PSKs.

Menu 275 audits site variable coverage. Use it to find missing and unused site
variables before a template change.

Menu 276 exports an organization security posture checklist. Use it to compare
key organization settings with recommended values.

Menu 277 exports an organization switch scorecard. Use it to find switch health
and configuration risks across sites.

Menu 278 exports an organization access point scorecard. Use it to review AP
health and version status across sites.

Menu 279 exports an organization WAN Edge scorecard. Use it to review gateway
health, VPN peers, BGP peers, and DHCP pool status.

Menu 282 exports a rogue and PCI evidence pack. Use it to collect rogue AP
detection evidence for a PCI DSS review.

Menu 283 triggers one synthetic test on demand. Use it when you must validate a
site test path before a larger repair.

Menu 284 tests a guest portal SMS provider. Use it to verify external SMS
credentials before you troubleshoot guest access.

Menu 285 validates one NAC identity provider credential. Use it before an
Access Assurance cutover.

Menu 288 shows Session Smart Router registration commands. Use it when you must
onboard a router manually.

Menu 289 exports a site client fingerprint census. Use it to plan NAC policy
groups from observed client attributes.

Menu 290 runs bounded RF diagnostics. Use it to start AP spectrum analysis or a
client RF diagnostic recording.

Menu 280 exports the alert digest handover report. Use it to group recent alarms
for a shift change.

Menu 281 acknowledges recent unacknowledged alarms. It requires typing
`ACK <count>` to confirm, and `--dry-run` previews the acknowledgement request.

Menu 286 runs client CoA, reauthentication, and disconnect actions. It requires
typing the target to confirm, and `--dry-run` previews the client request.

Menu 287 replaces a Mist inventory device for RMA. It requires typing `REPLACE`
to confirm, and `--dry-run` previews the replacement request.

Menu 291 optimizes or resets site RRM with before and after plan capture. It
requires typing `OPTIMIZE` or `RESET` to confirm, and `--dry-run` previews the
RRM request.

Menu 292 imports PSKs, user MACs, and assets from CSV. It requires typing
`IMPORT <row_count>` to confirm, and `--dry-run` previews the import request.

Menu 293 runs Mist Edge lifecycle actions. It requires typing `CLAIM`, `ASSIGN`,
`UNASSIGN`, `BOUNCE`, or `UPGRADE` to confirm, and `--dry-run` previews the
lifecycle request.

Read [Menu operations 271 to 293](menu-operations-271-293.md) for the output
files, the thresholds, the environment variables, and the typed confirmation
of each operation in that range.

Menus 294 to 304 read the Juniper service APIs. Read
[Menu operations 294 to 304](menu-operations-294-304.md) for the Juniper settings,
the output files, the ticket matching rule, and the troubleshooting steps.

Menu 164 is a destructive operation, and it requires uppercase `APPLY` confirmation. It applies the configuration that menu 150 extracts to other gateway templates.

Menus 213 and 214 export site application lists and site system events. When an output write fails, each menu logs an error that names the endpoint and the output file. It does not claim that the export succeeded.

Menu 254 searches organization inventory. It reports an initial request failure instead of an empty result. It reports a failed output write without claiming that the export succeeded.

Before you run menu 305, read [the organization auto-upgrade policy](org-auto-upgrade-policy.md).

Caution: Menu 305 saves organization firmware versions by model, and it removes every supported local site override. To apply the displayed settings, type `CONFIGURE`.

Before you run menu 306, read [the backup restoration guide](backup-restoration.md).

Menu 306 restores organization and site firmware policies from private backups. Type `RESTORE` exactly to confirm. Preparation verifies the recovery backups before the confirmation controls appear.

Menu 307 exports connected or disconnected APs with reported warning or error codes. Read [the AP warning report](ap-warning-report.md) for the output files.

Menu 308 reviews subscriptions and stock equipment across every authorized organization. Read [the cross-org subscription and stock report](cross-org-subscription-stock.md) for the output files.

## What MistHelper does

| Area | What you get |
|------|--------------|
| Export | Device inventory, site data, client sessions, events, alarms, and statistics |
| Search | Any org-scoped or site-scoped Mist search endpoint, from a prompt |
| Output | CSV files, a SQLite database, or ArangoDB with Redis |
| Devices | SSH command runs, packet captures, and configuration reads |
| Upgrades | A firmware upgrade with a capture of the site state before it and after it |
| Portals | A web portal on port 8055, and an upgrade capture portal on port 8056 |
| Monitoring | A metrics gateway on port 8057 that serves Prometheus and SNMP |

Two rules shape the whole tool. An operation that changes the cloud asks for a
typed confirmation from a person. An automated test pass never runs one.

## Start a container for a test or a debug session

A container that you start for a test, for a debug session, or for an
end-to-end run follows four rules.

1. Start it inside the compose group with `podman compose`. Never start
   a one-off container with a bare `podman run`.
2. Name it for the issue or the pull request that it serves. Use the format
   `misthelper-tmp-<issue|pr><number>-<slug>`.
3. Publish a port in the range 9600 through 9699. Never publish a production
   local port. Read `../compose.yml` for the current production ports.
4. Remove the container, its volume, and its network when the test ends.

Read [the container deployment page](container-deployment.md) for the full
policy and the cleanup commands. The cleanup proof must show no
`misthelper-tmp-` containers or volumes.

## Use

### Open the menu

```powershell
podman exec -it misthelper-app python MistHelper.py
```

Type the number of an operation. The tool asks for anything else that it needs.

### Run one operation

```powershell
podman exec misthelper-app python MistHelper.py -M 11
```

`-M 11` exports the organization inventory. Any menu number works there, which
suits a scheduled job. Read [the command line
reference](cli-reference.md) for every flag.

### Run the global wired client report

Menu 90 builds the global wired client report. It asks for optional MAC and
manufacturer filters. It writes the same matched records to the normal export
path and to `data\GlobalWiredClientReport_summary.json`.

Deployment verification for issue #993 ran on 2026-09-14 UTC. The operator
pulled `ghcr.io/jmorrison-juniper/misthelper:latest`, restarted
`misthelper-app` with `podman compose up -d --no-deps misthelper`, and
checked the web readiness endpoint. `podman ps` reported `misthelper-app` as
running from the latest image. `http://127.0.0.1:8055/ready` returned 200.

### Reach the tool over SSH

The container runs an SSH server on port 2200. A connection opens the menu at
once and reaches no shell.

```powershell
ssh -p 2200 misthelper@127.0.0.1
```

Read [the SSH guide](SSH_GUIDE.md) for the setup.

### Open a portal

| Portal | Address | Purpose |
|--------|---------|---------|
| Web portal | <http://127.0.0.1:8055/> | Browse the data that the tool collected, run the safe operations, and watch the live Mist API streams on the WebSockets tab |
| Upgrade capture portal | <http://127.0.0.1:8056/> | Record a site before a firmware upgrade and after it, then read what changed |

In the upgrade capture portal, a capture is one record of site state and not a
packet capture. Read [the portal
guide](upgrade_capture_portal.md).

The upgrade capture portal shows stale runs with a `Stale` badge and a
last-update age. The server owns the stale decision.

Bulk actions start with an authoritative server preview. The preview returns
the visible run list, counts, and required phrase. For cancel, type
`CANCEL <run-count> RUNS`. For retry, type `RETRY <run-count> RUNS`.

Use bulk cancel for pre-cloud runs. Use bulk retry for final failed, stopped,
or cancelled runs. The run page also includes reconciliation for eligible stale
runs. It sends no firmware, stop, or cancel request to Mist.

Read [the portal guide](upgrade_capture_portal.md) for the full
operator flow and deployment rules.

### Use the WebSockets terminal

The WebSockets tab shows an xterm.js terminal panel for a shell session. It
shows a read-only terminal panel for Top and Monitor Traffic. The panel has a
toolbar, a terminal screen, a status line, a time notice, and a gap notice.

Warning: a shell sends each key to a live device. A command can change the
device configuration.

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
`Failed`. The reason names the cause. Use this table to find the next step.

| Reason | Next step |
| - | - |
| The Mist cloud refused the WebSocket connection with HTTP status N. | If N is 401 or 403, check the API token and its role. If N is 500 or more, wait one minute, then start a new session. |
| The Mist cloud did not answer the WebSocket connection in time. | Wait one minute, then start a new session. |
| The TLS check of the Mist cloud connection failed. | Tell the portal administrator. A proxy can replace the Mist certificate. |
| The portal could not find the address of the Mist cloud. | Tell the portal administrator. Check the DNS server of the portal host. |
| The portal could not connect to the Mist cloud. | Check the network path from the portal host to the Mist cloud. |

A stream session tries the connection again before it ends. A refusal with an
HTTP status from 400 through 499 ends the session at once, because a new try
gets the same answer. HTTP status 408 and 429 get a new try.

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

For Ctrl+Shift+V and Shift+Insert, the page reads the clipboard directly. For
Ctrl+V, the page can use the native paste event. The preference
`ctrlVBehavior` controls that behavior.

The right-click menu also has Select all and Clear. Clear removes only the
local terminal screen. It does not stop the session.

The terminal settings are stored in browser local storage under
`misthelper.wsTerminal.prefs`. The visible settings keep copy on select,
multi-line paste confirmation, and font size. The stored settings also keep
`ctrlVBehavior` and `rightClickAction`. The A+ and A- buttons change the font
size from 10 to 28.

Select Download in the terminal toolbar to save the visible terminal history as
a text file. The file contains the xterm.js buffer text and no terminal control
codes.

Set `PORTAL_WS_TERMINAL_HISTORY_KB` to change the server byte history for one
terminal session. The default is `1024`. The range is `256` to `8192`.

### Run a Multi Site WebSocket operation

Open the WebSockets tab, then select **Multi Site**. Choose a catalog operation.
Select all eligible sites or choose a site subset. If the operation supports
devices or clients, choose all eligible resources or select specific resources.

Select **Preview targets** before you start the operation. The portal loads all
pages, validates each target, and shows every target in the review panel. Check
the operation, parameters, target list, exclusions, and output limits. The
portal does not start work from a partial target list.

Read-only operations need no typed confirmation. A change operation or shell
batch requires the exact phrase shown in the preview, such as
`RUN 12 TARGETS`. A shell batch accepts a finite command list before review.
It does not accept interactive input after it starts.

Select a combined or grouped output layout. Set the grouping field when you
choose grouped output. Channel operations use one connection. Utility and shell
operations use bounded concurrency from one to five targets.

Select **Start batch** to create one parent session. The progress panel shows
the target counts and each target state. Select **Stop batch** to stop queued
work and close active targets. Completed results remain available.

Download the parent JSONL file for combined results. Download the ZIP file for
the selected output layout. The portal redacts secrets before it saves results.
Batch files follow the session retention policy.

### Collect EX chassis hardware as XML or JSON

In the WebSockets tab, select **Multi Site**, then choose **Collect EX hardware
inventory**. The preset covers every site in the configured organization and
online EX switches only. The preview displays each fixed read-only command and
the exact typed confirmation phrase. It does not expose an editable command field.

Choose **XML (.xml)**, **JSON (.json)**, or **XML and JSON**. XML is the
default. XML runs `show chassis hardware detail | display xml | no-more`.
JSON runs `show chassis hardware detail | display json | no-more`.
BOTH runs the XML command, then the JSON command. Each selected command runs once.
The collector waits for a stable CLI prompt before each command.
JSON preserves native Junos output. The portal does not convert XML into JSON.

Preview and confirm the organization-wide target list before starting. The
portal uses the existing shell confirmation, bounded concurrency, timeout,
and cancellation controls. When the run ends, download the archive for the
selected format. The archive contains only successful per-device files and a
manifest with each target and format outcome. The preview excludes offline and
unknown-status devices with separate counts. Dispatch checks current Mist running status again.
A device that becomes offline or unknown receives a skipped outcome, not a command failure.
Malformed, truncated, oversized, or secret-bearing output does not produce a success file.
A format failure does not remove another format's valid file.
Credential checks preserve public namespace URLs and slash-separated hardware descriptions without changing native document text.

The progress display gives the unique run directory under `data/websocket-streams/`.
Its `hardware/` directory holds the native files, and `manifest.json` records partial outcomes.
These files survive session expiry, session deletion, and portal restart.
After session expiry, access the files through the mounted `data/` directory.
The portal download requires a retained session.
Automatic cleanup does not remove hardware runs. Review disk usage and archive retained runs through your storage process.

### Collect EX chassis hardware as one CSV report or one XML file

In the WebSockets tab, select **Multi Site**, choose **Collect EX hardware
inventory**, and choose one of the combined outputs:

| Output | Files that the run publishes |
|--------|------------------------------|
| **One combined CSV report (.csv)** | `hardware/inventory.csv` |
| **One combined XML file (.xml)** | `hardware/inventory.xml` |
| **Combined CSV and XML (.csv + .xml)** | Both files, together |

The action runs only
`show chassis hardware detail | display xml | no-more` on each connected EX
switch. The portal keeps the saved XML replies and compiles them into the file
or files that you chose.

The action opens one shell on each switch, so the portal must unlock shells. Set
`PORTAL_WS_ENABLE_SHELL=true` in `.env`, then restart the portal. A container
reads `.env` only when it starts, so recreate the application container:

```powershell
podman rm -f misthelper-app
.\scripts\compose.ps1 up -d --no-deps misthelper
```

The default is `false`. With the default, **Preview targets** shows `This stream
is locked by the portal settings.` The portal answers HTTP 403, opens no shell,
and writes no file. Menu 309 in the CLI needs no setting, because you type the
confirmation phrase at the terminal.

Warning: the same setting also unlocks the free-form **Remote shell** utility of
EX switches and SRX gateways. The portal has no user login, so every caller who
reaches the port can use that shell while the value is `true`. Unlock shells only
when an operator needs them, and set `PORTAL_ALLOWED_IPS` to limit who reaches
the port. Issue #4939 asks whether the action needs a narrower unlock.

The preview shows a scope line before you confirm. In one-organization scope,
the line says so. In MSP scope, the line gives the number of organizations that
the login can reach, and the number that Mist could not read. The portal uses
the same scope rules as menu 309.

The Targets card stays on the page when you choose this action. Keep **All
eligible sites** to cover the whole organization. To run on some sites, choose
**Selected sites**, then select one or more sites in the list. The preview says
how many sites you chose, for example `One organization; 1 selected site`. The
page refuses an empty choice, and the server refuses a site that is not in the
scope. In MSP scope, the list shows the sites of the configured organization,
and **All eligible sites** covers every organization.

Follow these steps, in this order. The Review card shows them too.

1. Choose the action, the output, and the sites.
2. Click **Preview targets**. Nothing runs yet. The portal reads Mist and
   shows the exact list of switches.
3. Review the list. The page shows the confirmation word, `RUN <count>
   TARGETS`, in the label of the box, in the box, and in the line above **Start
   batch**. Type the word.
4. Click **Start batch**.

**Start batch** stays off until you finish step 2 and type the word. A change
of the choices after the preview clears the preview, so you click **Preview
targets** again. The line above **Start batch** always tells you the next step.

Type the confirmation phrase, then select **Start batch**. The progress panel
shows **Download CSV report** when the report is complete, and **Download
combined XML** when the XML file is complete. The report file is
`hardware/inventory.csv` in the run directory, and the XML file is
`hardware/inventory.xml`. The archive holds both. The portal publishes the two
files together, so you never see one without the other. If a file fails, the
portal publishes none of them, the XML files of the switches stay, and the
progress panel shows the output state `failed`.

The combined XML file is one XML document for the whole run. It holds the reply
of each switch that collected, grouped by organization and site. A switch that
returned no valid reply, and an organization that Mist could not read, appear as
elements with a status and a reason, so no target is missing. Other programs can
read the file as standard XML 1.0 with namespaces. The tool checks the file
before it publishes it, and it publishes no file that fails a check. The
reference page `documentation/ex-hardware-master-xml.md` describes the structure
and shows how to check the file with common tools.

When the report is complete, the progress panel also shows it as a table. The
table appears for the outputs that hold the CSV report. The table lists the columns and the rows of the file, in the same order as the file.
The line above the table gives the rows that you see, for example `Rows 1 to 297
of 297.` Type text in **Filter rows** to find a row. The filter looks in every
cell of the whole report, and it ignores case. The table shows up to 1000 rows
at one time. If the report has more rows, use **Previous rows** and **Next
rows**. The table cuts a cell at 1000 characters, and the line above the table
says when it does. The download has the full text. If the report is too large
to show, the panel says so, and **Download CSV report** still works.

Set `PORTAL_WS_HARDWARE_CONCURRENCY` to limit the shells that open at the same
time. The range is 1 through 5, and the default is 3. The page takes its default
from this setting. A value outside the range gives the default and one warning
in the log.

### Collect EX hardware inventory from the command line (menu 309)

Run `python MistHelper.py --menu 309`, or choose 309 in the menu. The menu
works in four steps.

1. **Check the credential.** The menu reads the profile of the credential and
   chooses the scope. An organization token uses one organization. A credential
   with an MSP grant and a working MSP list uses every organization that it can
   reach. If the MSP list is denied, the menu says so once and uses one
   organization. The menu prints the credential, the scope, and the number of
   organizations. [Sign in for an MSP run](#sign-in-for-an-msp-run) tells how to
   sign in, with two-factor authentication.
2. **Find the connected EX switches.** The menu gives the number of connected EX
   switches in each organization. It also gives the number that it left out,
   with the reason: offline, unknown status, other device types, or a repeated
   chassis.
3. **Confirm.** The menu shows the one read-only command and the number of shells
   that open at the same time. Type `RUN <count> TARGETS` to start. Press Enter to
   cancel. An empty answer, end of input, or Ctrl+C cancels the run.
4. **Collect.** The menu runs one organization at a time and prints the result of
   each one.

If the credential grants several organizations and you are not in MSP scope, set
`org_id` to the one to use. The menu stops with a plain sentence when the choice
is not clear. Each organization runs as one batch of 1000 switches or fewer.

The menu writes two files for each run. The first is
`data/ExHardwareInventory_<UTC time>.csv`. The file
holds one row for each hardware item of each switch that returned a valid reply.
A switch that returned no valid reply gives one outcome row with the status
(`failed`, `skipped`, or `cancelled`) and the reason. An organization that Mist
could not read gives one outcome row with empty site and switch columns. Press
Ctrl+C during the run to stop it. The file then marks the unfinished switches
`cancelled`, and the run status is `partial`.

The second file is `data/ExHardwareInventory_<UTC time>.xml`, next to the CSV
report. It is one XML document that holds the reply of each switch that
collected, and one element for each other switch and for each organization that
Mist could not read. The menu prints one line for it, `Master XML: <path> (<count>
devices)`. The menu reads the file back from the disk and checks it again. It
removes a file that fails a check, says so in one sentence, and keeps the CSV
report. The two files are independent. The structure of the XML file and a way
to check it with other tools are in `documentation/ex-hardware-master-xml.md`.

A text value can start with `=`, `+`, `-`, `@`, a tab, or a carriage return.
The menu adds a leading apostrophe, so a spreadsheet does not run the value as a
formula. The menu reads the file back after it writes it. It removes a file that
does not match its rows. The rows also go to the configured database backends, with the
key `org_id`, `device_id`, and `item_path`. The saved XML replies stay under
`data/websocket-streams/<run id>/`.

The menu is a `resource_intensive` operation. The `--test` and `--testinteractive`
sweeps skip it. A large MSP run is slow, because each site costs about three
reads, and the shared limit is 5000 requests an hour for each credential.

The credential must have a role that can open a switch shell. In a live test, an
organization token with the read-only role found 15 connected EX switches, and
Mist refused the shell of each one with HTTP 403 and the detail `shell access not
allowed for this user`. The menu then gave one `failed` outcome row for each
switch and no hardware row. The menu prints a note at step 1 when every grant of
the credential has the read-only role. Each failed switch has the detail `The
shell could not collect this switch. See the log for the cause.` The log holds
the HTTP status. The Multi Site action of the portal opens the same shells, so it
needs the same role.

A switch can also show the detail `The reply could not be saved.` The shell
worked, but the run folder refused the file. On Windows, a sync client such as
OneDrive or a virus scanner can hold a file for a short time. The run waits and
tries again, up to five times and 0.75 second in total, so a short lock does not
fail a switch. If the detail stays, run the menu again. You can also keep the
`data` folder outside a synced folder.

### Sign in for an MSP run

This section describes launcher sessions for legacy operations. Licensing pages
have a separate [browser sign-in](licensing-comparison.md#sign-in).

Menu 309 and the Multi Site action do not ask for a password. They use the Mist
session that the launcher builds at startup. The credential of that session
decides the scope. A credential with an MSP grant gives MSP scope. An
organization token gives one organization.

| Front end | Start command | How the session signs in |
|-----------|---------------|--------------------------|
| CLI with a login | `python MistHelper.py --login --menu 309` | The terminal asks for the cloud, the email, the password, and the 2FA code. |
| CLI with a token | `python MistHelper.py --menu 309` | No sign-in prompt. The token comes from `.env`. |
| Portal on your computer with a login | `python MistHelper.py --login --web-portal` | The terminal that starts the portal asks the same questions. The browser page has no sign-in form. |
| Portal on your computer with a token | `python MistHelper.py --web-portal` | No sign-in prompt. The token comes from `.env`. |
| Portal in a container | `podman compose up -d` | The token comes from the container environment. A container has no keyboard for a 2FA code. |

The portal also needs one organization. Set `org_id`, or choose one when the
terminal asks. In MSP scope, **All eligible sites** still covers every
organization of the account.

With `--login`, the terminal shows these prompts in this order: the choice of
the Mist cloud, `Email:`, `Password:` (the characters stay hidden), and
`Enter 2FA code:`. The last prompt appears only when the account requires
two-factor authentication. Type the current code from your authenticator
application. A wrong or empty code ends the login, so start the command again.

After the login, MistHelper prints `+ Login successful!`. It then prints
`+ MSP access detected: <n> MSP(s) available` and one line for each MSP with its
role. If the account has no MSP grant, it prints `- No MSP privileges detected
(org-level access only)`, and the run covers one organization.

If the log shows `MSP profile lookup failed`, the login message does not confirm the account scope.
If the grant list is empty, menu 13 checks the profile again.
Only a successful check with no MSP grants starts the single-organization inventory.
If the check fails, verify account access before you repeat the operation.
If the check finds MSP grants, restart MistHelper to load them.

Step 1 of menu 309 confirms the result. For a login, it prints `Credential:
interactive login (user account)`, `Scope: MSP`, and `Organizations in scope:
<n>`. Check these lines before you type the confirmation phrase. The Multi Site
preview shows the same scope.

The scope comes from the grants in the profile of the account
(`GET /api/v1/self`).

| Grant scope | Effect on the run |
|-------------|-------------------|
| `msp` | Adds every organization that `listMspOrgs` returns for that MSP. The call has no `limit` parameter, so the tool follows each page. |
| `org` | Adds that organization. The tool joins the direct grants and the MSP lists, and it removes repeats. |
| `orggroup`, `site`, `sitegroup` | Adds nothing. |

An account that has only an `orggroup`, `site`, or `sitegroup` grant has no
organization in scope. The menu then stops with a plain sentence and opens no
shell. Use an account with an MSP grant or an organization grant.

A token that you create under your own account carries the privileges of that
account, including an MSP grant. See
`documentation/api/self/POST_self_apitokens.md`. An organization token carries
one organization and no MSP grant. A token never asks for a 2FA code. Use a token
for a scheduled job or for a container.

Caution: a login session ends after the lifetime that Mist sets for the account.
The profile field `session_expiry` gives that lifetime in minutes. After that
time, Mist refuses the requests of the session, and the organizations that
remain do not finish. Use a token for a long run.

The upgrade capture portal on port 8056 has its own browser sign-in with a page
for the 2FA code. It serves the firmware upgrade flow, and it has no WebSockets
tab. Licensing pages on port 8055 have their own account session.
Issue #4936 also tracks the broader operations-portal sign-in work.

### Sign in for a license history export

Open **Operations**, then follow the licensing link. Sign in directly in the browser.
Never send a password or second-factor code through chat.

The [licensing guide](licensing-comparison.md) gives the cloud selection,
second-factor step, organization exclusions, three export formats, and background progress.
It also explains logout, expiry, server settings, and the CLI distinction.

If a request fails, use the [message reference](licensing-comparison.md#sign-in-messages).
It gives each reason, its cause, and the required action.

### Watch the network from a monitoring system

Menu 241 starts a metrics gateway on port 8057. The gateway reads your
organization on a timer and holds the last reading, so a monitoring system polls
the gateway and never polls Mist Cloud. Your Mist token stays in `.env`.

```powershell
podman exec misthelper-app python MistHelper.py --metrics-gateway
```

The gateway serves the same reading two ways.

| Path | Address | Reads |
|------|---------|-------|
| Prometheus | <http://127.0.0.1:8057/metrics> | Prometheus, Grafana, Zabbix, LibreNMS, Icinga |
| SNMP | Net-SNMP `pass_persist` | Any SNMP poller |

Prometheus is the path to choose. It needs no MIB and no registered enterprise
number, and it binds an unprivileged port.

The container starts Net-SNMP on UDP port 1161. Choose a community string and
set `SNMP_COMMUNITY` in `.env`. Choose a base OID under an enterprise number
that you own.

```powershell
podman compose up -d
snmpwalk -v2c -c <community> -On 127.0.0.1:1161 .1.3.6.1.4.1.8072.9999.9999
```

| Setting | Default | Meaning |
|---------|---------|---------|
| `METRICS_ORG_ID` | unset | The organization to report. The menu asks when this is unset |
| `METRICS_PORT` | `8057` | The listen port |
| `METRICS_HOST` | `127.0.0.1` | The bind address. A container takes every address |
| `METRICS_REFRESH_SECONDS` | `900` | The age at which a reading becomes stale. The floor is 60 |
| `METRICS_SITE_IDS` | unset | A comma list of sites. Unset reports every site |
| `METRICS_SNMP_BASE_OID` | `.1.3.6.1.4.1.8072.9999.9999` | The base OID for `snmpd.conf` and the responder |
| `SNMP_PORT` | `1161` | The UDP listen port |
| `SNMP_COMMUNITY` | `misthelper` | The read-only SNMP community |

Set `METRICS_SNMP_BASE_OID` to change the SNMP route and the responder tree
together.

Warning: The gateway asks for no password. Keep the default loopback bind unless
a reverse proxy holds the access control.

Read `mist_scrape_success` and `mist_scrape_age_seconds` in your alarm rules.
A failed read of Mist Cloud keeps the last good reading. Those two values show
the difference between stale data and a real outage.

#### Read the metrics by name

The file `mibs/MISTHELPER-MIB.mib` gives every number a name. Load
it into your monitoring system to see `mistOrgSites` in place of
`.1.3.6.1.4.1.8072.9999.9999.1.2.0`.

The MIB describes four groups.

| Group | OID below the base | Source endpoint |
|-------|--------------------|-----------------|
| Organization scalars | `.1.<column>.0` | `getOrgStats` |
| Site table | `.2.1.<column>.<row>` | `listOrgSiteStats` |
| Device table | `.3.1.<column>.<row>` | `listOrgDevicesStats` |
| Expectation table | `.4.1.<column>.<row>` | The `sle` array of `getOrgStats` |

Column 99 of each table repeats the row identity. Read it to learn which site,
device, or expectation a row describes.

Warning: a row number is a position, not a permanent key. The gateway sorts the
rows on every read of Mist Cloud. An alarm that names a row number can move to
another device. Match on column 99 instead.

Caution: the default branch `.1.3.6.1.4.1.8072.9999.9999` sits below the
Net-SNMP experimental number. Request a registered branch before you use this
MIB outside your own network.

#### Add the gateway to Observium

Observium is an SNMP monitoring system. The compose file carries it behind a
profile, so it starts only when you ask for it.

```powershell
podman compose --profile monitoring up -d
```

The command starts Observium on <http://127.0.0.1:8668>. Sign in with the user
`observium` and the password `observium`, then change that password. The compose
file mounts the MIB into the container, so no operator copies a file.

Add the gateway as a device in the Observium web interface.

| Field | Value |
|-------|-------|
| Hostname | `misthelper-app` |
| Port | `1161` |
| Transport | `udp` |
| SNMP version | `v2c` |
| Community | The value of `SNMP_COMMUNITY` |

Turn on **Skip ICMP**, because the container answers no ping.

Confirm the reading first, if the device does not add:

```powershell
podman exec misthelper-observium snmpget -v2c -c misthelper -t 20 misthelper-app:1161 .1.3.6.1.4.1.8072.9999.9999.1.2.0
```

The first read returns `No Such Instance`. `snmpd` starts the responder when it
routes that first request, and the responder then reads Mist Cloud in the
background. It answers at once and never makes a poller wait. Read again about
one minute after the first read.

If every read times out, the container cannot reach Mist Cloud. Read the
container log for the line that starts with `[DNS]`.

### Find your output

The tool writes every file under `data/`, which the container shares with your
machine.

| Output | Place |
|--------|-------|
| CSV files | `data/` |
| SQLite database | `data/mist_data.db` |
| Runtime log | `data/script.log` |
