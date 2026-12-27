# Command Line Reference

MistHelper runs in two ways. With no `-M` flag it opens the interactive menu.
With `-M` it runs one operation and exits, which suits a scheduled job.

## Flags

| Flag | Purpose |
|------|---------|
| `-O, --org` | Organization ID |
| `-M, --menu <id>` | Execute a single menu action non-interactively |
| `-S, --site` | Human-readable site name |
| `-D, --device` | Human-readable device name |
| `-P, --port` | Port ID |
| `--output-format {csv,sqlite}` | Select output backend (default csv) |
| `--test` | Run systematic safe-operation test suite |
| `--fast` | Enable fast mode heuristics (threading and reduced retries) |
| `--skip-deps` | Skip dependency auto-install and upgrade phase |
| `--debug` | Enable debug output (includes detailed table data in logs) |
| `--delay <seconds>` | Fixed delay between loop iterations (in seconds) |
| `--address-check` | Enable external address validation using Nominatim API |
| `--ui-geocode` | Request browser geocoding for `--menu 195` only. See [Menu 195](#menu-195). |
| `--skip-ssl-verify` | Skip SSL certificate verification for external API calls |
| `--no-env` | Disable .env file loading for SSH operations |
| `--dry-run` | Preview destructive operations without making changes |
| `--live-run` | Explicitly permit a destructive operation after its typed confirmation |
| `--tui` | Launch Terminal User Interface mode for visual API navigation |
| `--login` | Use interactive login (email and password) instead of API token. The terminal asks for the cloud, the email, the password, and the 2FA code when the account requires one. A login with an MSP grant enables MSP-level API access. |
| `--web-portal` | Launch the web portal interface on port 8055 (or WEB_PORT env var). The portal needs an organization. It uses `org_id` from the environment or `.env`, or it asks you to choose one at start. The page has no sign-in form. Add `--login` to sign in at the terminal first. |
| `--capture-portal` | Launch the upgrade capture portal on port 8056 (or CAPTURE_PORT env var). Same as menu 239. |
| `--metrics-gateway` | Serve Mist Cloud health to a monitoring system on port 8057 (or METRICS_PORT env var). Same as menu 241. |
| `--metrics-snmp` | Answer Net-SNMP `pass_persist` requests on standard input. Start this from `snmpd.conf`, not by hand. |
| `--mib-generate` | Generate `documentation/mibs/MISTHELPER-MIB.mib` from the Mist OpenAPI file and the metric catalog. Same as menu 243. |
| `--mib-dry-run` | Print the generated MIB to standard output and write nothing to disk. |
| `--mib-output <path>` | Write the generated MIB to this path instead of `documentation/mibs/MISTHELPER-MIB.mib`. |
| `--mib-report` | List the Mist fields that the metric catalog does not yet serve. |
| `--mib-check` | Exit with status 1 when the stored MIB differs from the Mist file or the metric catalog. |
| `--testinteractive` | Run systematic test of read-only interactive menu options |
| `--standalone` | Force CSV-only mode and disable ArangoDB and Redis connections. |

Warning: `--skip-ssl-verify` turns off certificate checking. An attacker on the
network path can then read your Mist API token. Use the flag on a laboratory
network alone, and never with a production token.

## Menu 195

Run `python MistHelper.py --menu 195` to audit addresses without browser geocoding on an unconfigured system.
To request browser geocoding for this audit, add `--ui-geocode`.
The interactive menu and the portal still select automatic mode when no mode is configured.

`ADDRESS_AUDIT_GEOCODE` takes precedence over the flag.
Use `off` to prohibit browser access. The values `0`, `no`, `false`, `none`, and `disabled` also prohibit access.
Use `auto`, `attach`, or `launch` to request that connection mode even without the flag.
An empty or unrecognized setting uses the default for that invocation.

If the browser cannot connect or find the search field, the audit still uses internal data and Nominatim.
The audit releases browser resources after resolution, even if the audit stops early.
`UI_GEOCODE_TIMEOUT_SECONDS` limits each lookup. `UI_GEOCODE_MAX_LOOKUPS` limits the number of lookups per audit.
The audit stores browser results separately so a previous lookup without a browser cannot prevent a later browser lookup.
The first run after this change refreshes old cache entries as needed.
The flag does not authorize a site correction.

The terminal shows the comparison table before the save prompt.
Enter `1` to save all columns in `data/`, or enter `q` to quit without a file.
The terminal and portal show valid rows, skipped rows, cache hits, external lookups, and final classifications.
Each Nominatim validation counts once, even if it makes several HTTP requests.
Each browser search counts separately. A cache hit skips these lookups, not the Mist inventory and settings reads.
To review full addresses in the portal, select the CSV report before the run.
If `data/` has no CSV or TSV file, the portal refuses the run. Add an address file before you retry.
The portal retains the selected file names while the audit waits, even if it selects a single file automatically.
If a selected file disappears, refresh the file list and submit the audit again.
If the portal cannot read either file, check the file permissions and UTF-8 encoding before you retry.
If Mist cannot return the full inventory and site list, all rows remain `UNMATCHED`.
Check your access and repeat the audit before you use those results.
An empty inventory can still permit an address match. A known device without a site cannot use an address match.
If Mist cannot return valid site settings, the audit continues without that SNMP location.
The matching messages omit serials, site IDs, and addresses. The CSV contains the full comparison.
The audit does not send the table or correction values to diagnostic logs or redirected output.
If a browser or cache request fails, use the operation name and exception type to identify the cause.
The audit omits the query and raw exception from these messages.

**Warning:** An approved correction changes the address of a Mist site.
After a save, the CLI requires separate approval for the batch and each site.
Use an interactive terminal to review the old and new values. The portal does not permit corrections.
After approval, the terminal reads the site again. If the ID or address differs, it sends no update.
If the read fails or the address changes, repeat the audit before you approve a new correction.
Keep the correction report private. It contains site identifiers and the old and new addresses.
For a request exception, the report shows the HTTP error code or the exception type without the request details.

## Campus fabric address preview

Run `python MistHelper.py --menu 310` from the repository root.
This command uses a private MSP login instead of the shared account.
If the MSP login times out, start a new login. No clone action starts before login succeeds.
It ignores `--org`, `--site`, and `--device`. Neither test mode starts this preview.
You can also select menu 310 in an existing session or run `python -m src.interfaces.campus_clone.cli`.
For the browser procedure, see [Campus fabric lab tools](wiki/Campus-Fabric-Preview.md).

### Map devices and EVPN links

1. At the first prefix prompt, enter `map`.
2. Select one MSP, different source and lab organizations, and one site in each organization.
3. Check both numbered device lists. Each list starts at 1.
4. Enter 1 to 200 `source:lab` pairs. For example, `1:2,2:1` maps source device 1 to lab device 2 and source device 2 to lab device 1.

Use each switch or gateway only once. Each pair must have the same type and exact model code.
For switches, include every member of one source site topology. Each member needs a role.
The worker checks lab switch identities and membership in site and organization topologies.
If a list changes or a lab switch already belongs to a topology, the map stops.

The report shows proposed lab roles, pods, EVPN IDs, and ordered lab peer IDs.
`unavailable` means Mist omitted a link list. `none` means Mist returned an empty list.
The map does not create a topology or assign devices. Check port use, cabling, and management connectivity separately.

### Generate EVPN infrastructure without storage

The `build` command requests a Mist comparison. It does not deploy a topology.
Use an MSP administrator login. Select an isolated lab site without a site topology.
The worker also checks organization topologies for the same name or switches.

1. Enter `build` instead of `map` in menu 310 or the standalone CLI.
2. Select the MSP, source organization, lab organization, and both sites.
3. Map all switches of one source site topology. Supply 2 to 100 pairs with matching models.
4. Enter a new name that starts with `lab-`.
5. Enter one lab pool and at least one protected prefix per address family. Include management and transit routes.
6. Check both sites, switch pairs, roles, pod names, ordered links, and address translations.
7. To request one comparison, type `CONFIRM`. Any other answer cancels the review.

The source needs an explicit routing tier, underlay subnet and base AS, overlay AS, and router ID pool.
The build rejects virtual switch instances and enabled in-band management or provisioning.
The request excludes ports, member overrides, tenant networks, application policies, and device assignments.
Mist generates member addresses. The worker compares these addresses with reported source offsets, not with physical cabling.

Check **Direct fabric port roles** for each switch pair. The worker compares explicit EVPN uplinks, downlinks, and aggregate ports by port name.
It checks the aggregate index, usage name, and ESI-LAG flag. It does not compare inherited settings, cable connections, or profile contents.
Check **Source overrides against direct lab roles** for the same pair. Each comparison uses the direct lab settings.
`member` refers to the source switch entry. `topology` refers to the separate source map for that switch.
If the statuses differ, inspect both sources in Mist. The review does not select a winning setting.
If an override changes after review, request a new review. The worker sends no port settings.
`matching` and `different` describe only these direct roles. `none reported` means both explicit maps lack these roles.
`unavailable` means a device omitted the map. `unsupported` identifies a map the worker cannot compare, such as a port range.
The generation result excludes this comparison. If a device changes after review, request a new review.

The worker repeats the checks before and after one lab request with `overwrite=false`.
The `--dry-run` option discards the review without this request. The `map` command still uses reads only.
`generated` means the infrastructure comparison matched. `different` means Mist returned different settings or member addresses.
The immediate report identifies the first difference in routing settings, pod names, membership, or addresses.
The saved result contains only the status.
Neither result proves connectivity. `failed` indicates a definite rejection. `blocked` indicates a failed check before submission.

Warning: Another client can change the lab after a check. If the result is unknown, do not repeat the request.
Enter `build-result` with the same login, MSP, sites, and name. Inspect the lab before further work.
An unknown result reserves the lab site across logins, even for a different name.

### Compare devices

1. At the first prefix prompt, enter `devices`.
2. Select one MSP, two different organizations, and one site in each organization.
3. Enter source device numbers, types, or both. For example, `1,type:gateway` selects device 1 and all gateways.
4. Enter component numbers. For example, `3,6` requests switch templates and routing. To cancel either selection, enter `q`.

The worker reads all device types at both sites. Each list must fit the 200-device limit.
The worker checks both lists again before the report. If either list changes, repeat the selection.
The report counts each selected device once and shows shortages by type.
Compare the model rows even if the type counts match. Each row uses the exact model code that Mist reports.
For example, one lab EX4100-48P satisfies the switch count but does not match a selected EX4400-48P.
`unavailable` means Mist omitted the model or returned null. The report does not count an unknown model as a match.
If a device model changes during selection, read both inventories again.
Lab counts do not prove availability, model compatibility, or connectivity.

Select **Fabric topology** to compare the selected source switch roles with the lab switch roles.
The worker checks up to five site EVPN topologies per site for switch roles.
For address allocation, it also checks up to five organization EVPN topologies in the lab.
The allocator protects pools, explicit router IDs, and downlink addresses in both lab scopes.
If a downlink has a mask, the allocator excludes its entire subnet. A bare address protects one host.
The organization check does not assign site roles.
The report shows `none` when Mist reports that role. It shows `unavailable` when the worker cannot match a switch.
Neither value counts as an assigned role. Unmatched members are topology entries without a matching site switch.
If either read fails or the switch list changes, repeat the comparison. The report does not assign devices.
The report does not copy settings or authorize a change.

Select **Networks** (component `5`) to compare both organization inventories before translation.
The worker verifies the MSP and site before each page and after the last page.
Each organization can have up to two pages of 100 networks. A failed read prevents both reports.
The report compares normalized names, explicit VLANs, and overlapping IPv4 and IPv6 prefixes.
It lists exact routing references, unresolved names, and the IDs of unsupported records.
An organization network does not prove site use. A missing conflict does not prove that a resource is free.
The report identifies selected components that lack a settings reader.

For an address preview, select switches from one site topology. Enter `1,5` for **Fabric topology** and **Networks**.
At the lab pool prompt, enter `-` for comparison only. Otherwise, enter one lab pool per source IP family.
Enter at least one protected prefix per family. Separate the pools with a comma.
Include management, transit, inherited, and organization-wide fabric routes. Use commas between protected prefixes.
The preview excludes known lab switch and gateway template subnets and explicit gateway router IDs, even without a template comparison.
If the worker cannot verify those subnets, the preview stops. Use `-` to compare without a pool.
The preview follows explicit virtual switch references, selected static interface networks, and their routing references.
The switch and gateway interfaces can identify networks without `vs_instances`. The worker does not add a virtual switch.
For two gateways, the worker also checks the network names in each BGP session and routing policy.
Each referenced network needs an exact source organization record. The worker does not translate unrelated organization networks.
Gateway profiles include tenants from the selected organization networks, including networks that only BGP or a routing policy names.
If the device and organization both specify tenants on one network, the maps and address order must agree.
The worker checks up to 256 address matches per gateway profile. It does not copy tenant maps to switch profiles.
See [the address example and limits](wiki/Campus-Fabric-Preview.md#address-example).

For additional static switch interfaces, select source switches and enter `1,2,5`.
Supply a lab pool and protected prefixes. The report shows translated addresses for the selected switches only.
Check **Interface sources** for each switch. `device` identifies device settings. `member` identifies the EVPN member configuration.
`topology` identifies a switch override in `switch_configs`. If the maps disagree, the worker stops.
If the source changes after review, repeat the comparison even if the addresses did not change.
Lab protection includes override networks, static interface subnets, and router IDs in site and organization topologies.
Each `other_ip_configs` entry can use static IPv4, static IPv6, or both on one local switch network.
The exact name, numeric VLAN, and each subnet must match a reachable fabric network.
For both families, supply one lab pool and at least one protected prefix per family.
If either address fails verification, the worker refuses the entire profile.
If Mist omits the mask, the worker uses the local subnet and leaves the mask absent.
The report preserves an explicit `evpn_anycast` value. It distinguishes a missing interface map from an empty map.
The worker does not infer inherited addresses or change a switch.

**Create separate switch profiles.** With an MSP administrator login, select only one to five switches from one topology.
Use `1,2,5`. Each switch needs at least one additional static interface.
Enter a new `lab-` base name of at most 61 characters. The worker adds `-1`, `-2`, and subsequent numbers in source order.
Check each source ID, new name, translated interface, and local VLAN before you type `CONFIRM`.
The worker checks all three profile lists and each previous success before each submission.
A definite rejection permits the next independent profile. An unknown result stops later submissions.
Use `profile-result` with each full name, such as `lab-core-1`.
The profiles do not include management addresses, physical ports, or EVPN settings. No device receives a profile.

To include both assigned templates in the address preview, select source switches and gateways. Enter `1,3,4,5`.
Component `3` selects switch templates. Component `4` selects gateway templates.
The preview uses one map for EVPN, reachable networks, and the selected templates.
It numbers the members of the selected topology in response order. Each number applies only to that topology.
Check the pod, EVPN ID, uplinks, downlinks, and ESI-LAG links for each member.
The separate `pods` list keeps the reported order. An empty list shows `pods none`.
Check each proposed lab router ID and downlink address against its explicit infrastructure pool.
`unmapped` means that the pool is absent or does not contain the entire address range.
`unavailable` means that Mist did not report the field. Mist controls the actual assignments.
`not selected` identifies another inventory switch. `unmatched` means the worker cannot identify the member in the site inventory.
`none` means an empty link list. `unavailable` means Mist did not report a list.
The worker ignores suggested links. It rejects a repeated peer in one list, a self link, or a peer outside the topology.
If the reported links or pod change after review, start a new comparison.
The preview translates supported template routing policies and LAN BGP peers. It preserves BFD settings.
For a switch, give each routing term a unique name. Switches accept `evpn` matches. Gateways accept `aggregate` matches instead.
Check the original term order, translated prefixes, AS paths, communities, and local preferences before confirmation.
Use literal AS numbers and decimal or `number:number` communities. The planner rejects variables and unsupported policy actions.
Without a pool, the template comparison shows template IDs only.

To compare device routing, select one or more switches on one topology and exactly two gateways.
For each static interface network, check the translated tenant hosts and subnets on each gateway separately.
The same tenant name can have different matches on the two gateways.
Each match requires a static interface of the same address family and a matching fabric subnet.
The profile excludes tenants on device networks without a selected static interface.
Enter `1,5,6,8` and supply the lab pool and protected prefixes.
The CLI checks explicit router IDs, named LAN sessions, BFD settings, and routing policies on both gateways.
The report translates each gateway's explicit static `ip_configs` separately.
The device must define the same network name and each active subnet as the reachable fabric.
For a dual-stack interface, verify both translated hosts on each router. A change to either router requires a new review.
If the device omits an interface, the report does not infer it from a template.
If a selected interface changes after review, the worker blocks the next template submission.
The same policy name can have different terms on the two gateways. Each router keeps its own terms.
The preview uses the fabric map for peers and policy prefixes. It does not merge template and device settings.
Missing local policies, unknown network references, and addresses outside the map stop the routing preview.
The separate MX example comparison does not change settings. The worker never writes to either gateway.

**Create two unattached gateway profiles.** Use an MSP administrator login and select `devices`.
Select at least one switch on one topology and exactly two gateways. Select only `1,5,6,8`.
Supply one pool and protected prefixes per address family. To finish after the report, enter `-`.
Otherwise, enter a `lab-` base name of at most 61 characters.
The worker adds `-1` and `-2` in the displayed gateway order.
Check both source IDs, the lab, the address map, and both profiles before you type `CONFIRM`.
With `--dry-run`, the worker discards the review without a submission.

The worker checks AP, switch, and gateway names before each submission. Each list must fit one page of 1,000 profiles.
The gateway page must have space for both profiles. Each profile keeps its own policies and translated Layer 3 network dependencies.
The worker does not create organization networks, copy access rules, assign devices, or verify active routing.

Warning: Another client can create a conflict after the last check. A successful profile remains if the other action fails.
After a definite first rejection, the worker can still create the second profile.
An uncertain first result stops the second submission. Do not retry an uncertain submission.
For each saved result, select `profile-result` with the original scopes and the full name, such as `lab-edge-2`.

**Create switch and gateway profiles together.** Use `devices` and select `1,2,5,6,8`.
Select one to five switches from one topology and exactly two gateways. Each switch needs an additional static interface.
Use one pool and protected prefixes per address family. Enter one new `lab-` base name of at most 61 characters.
The worker maps all networks together, including the secondary router subnets.
For example, one switch and two gateways become `lab-edge-1`, `lab-edge-2`, and `lab-edge-3`, respectively.
Check each source, target, and translated address before you type `CONFIRM`.
The worker creates only unattached profiles. A definite refusal does not change the later numbers.
An uncertain result stops later submissions. Use `profile-result` for each full name.

**Create a site with templates and profiles.** In `devices`, select `1,2,3,4,5,6,8` for the same switch and gateway selection.
The source needs a switch template and a standalone gateway template without unresolved service dependencies.
Enter `site-profiles`, then a new `lab-` base name of at most 61 characters.
The existing lab site supplies protection only. The worker uses the base name for both new templates and the new site.
Check both organizations, both sites, the shared address map, and each proposed setting.
Type `CONFIRM` once for all six to ten actions. Use `--dry-run` to discard the review without a submission.

The worker records every action before it creates the numbered switch profiles, then the two gateway profiles.
It checks the saved profiles before each template and the site. Only the two verified new template IDs permit site creation.
A definite rejection permits independent actions. A failed check or uncertain result stops all later submissions.
Successful creations remain. No device receives a profile. The worker does not activate EVPN.
Use `profile-result` for each numbered name. Use `result`, `gateway-result`, and `site-result` with the base name.

For gateway application policies, select `1,4,5,7` and supply the pool and protected prefixes.
The preview includes services that the assigned gateway template references, even if you omit component `7`.
It preserves rule order, explicit allow and deny actions, application names, and application categories.
Check the order of application subcategories in the service definitions.
Check the upload and download limits for each client and service. Zero means unlimited. An absent limit does not mean zero.
The review also compares explicit failover behavior, SLE measurement, and the SSR TCP state setting. It does not change the lab services.
Check each rule for explicit access within the same VRF (`local_routing`) and application quality of experience (`appqoe`).
The worker keeps explicit false values and does not insert missing options.
It translates each custom service subnet inside the address map. An unmapped subnet stops the preview.
The worker requires one complete source service list of up to 1000 entries and at most 256 referenced services.
The preview does not include unrelated organization policies or services.
For a rule with only `servicepolicy_id`, the worker shows the organization rule in its original position.
In the final review, check **Verified lab policy links in rule order**. Each listed rule keeps a link instead of an inline copy.
The worker checks the policy name, action, service order, tenants, and options against the lab and both resolved site lists.
It submits only the verified lab policy ID for that rule. A missing match, ambiguous name, or override blocks the gateway review.
This operation does not create or change an organization policy.
The comparison checks the translated settings against the lab service list. It does not display lab settings.
For each name, the CLI reports `matching`, `missing`, `different`, or `ambiguous`.
If all services match, select exactly `1,4,5,7` with a gateway for a separate template review.
Enter a new `lab-` name. The worker checks each service ID and definition against the derived records at each site.
Review the ordered rules and the translated source services. Type `CONFIRM` to create one unattached standalone gateway template.
The worker checks the dependencies again before submission and after creation. It never creates or edits a service.
If the final check fails, use `gateway-result`. A matching template alone does not verify its dependencies.
Caution: Do not attach the template without an independent policy review. A name conflict can change traffic handling.
The service list cannot verify group names or user tenants. See [the service comparison](wiki/Campus-Fabric-Preview.md).
If a source rule names a service group, a user tenant, or a linked policy override, the CLI shows that cause and stops.

For both templates, select a switch and a gateway with components `1,3,4,5,7`.
The comparison must include both templates, a standalone gateway, and the complete service report.
If all lab services match, review both unattached templates and the translated services on one address map.
Type `CONFIRM` to permit only these two creations. A policy pair cannot create a site.
The worker checks both templates before the switch submission. It checks service identities again before and after gateway creation.
If the switch result is unknown, the worker skips the gateway. A definite switch rejection permits the independent gateway.
Check `result` and `gateway-result` separately.
If lab services do not match, the independent switch review excludes the gateway and its policies but keeps the address map.
If the comparison changes before review, repeat the selection.
Only `CONFIRM` creates the new unattached switch template. No device or EVPN topology changes.

To finish after the preview, enter `-` at the name prompt.
For templates without a site, enter a new name that starts with `lab-`.
If both templates qualify, enter `new-site` instead to review a separate site with both templates.
Then enter one new `lab-` name for all three resources.
The CLI repeats the comparison and checks the proposed templates against the address map.
Before each creation from this comparison, the worker checks source devices, networks, and EVPN again.
If the comparison includes gateway routing, the worker also checks the two routing reports.
If a check fails after the first creation, the first template remains in the lab. Check both saved results.
If the comparison changes, repeat the selection. If you use `--dry-run`, the CLI cancels after the review.
Only `CONFIRM` after the review permits creation. A switch review alone cannot create a site.

The review counts source sites with a direct assignment to each template.
The count excludes the selected site if the review shows `derived only`.
The second count shows other sites where the site list omits the assignment field.
An explicit null means no direct assignment. Neither count proves inherited use at other sites.

The worker also compares reported switch and gateway assignments across lab sites.
It checks each reported ID of the requested type against the lab template list.
A change before submission blocks the action. A change during verification leaves the result unknown.
After the independent template read, the worker checks inherited templates and protected addresses at the selected lab site.
If the result is unknown, inspect the lab assignments and addresses. Do not submit again.
If an assignment changes, start a new review. A replacement site can change the result without changing the count.

If you select switch or gateway templates, the report shows four template families at both sites.
It lists direct and derived IDs separately for gateway, switch, router, and site templates.
`missing` means the site response omitted the field. `null` means Mist returned an explicit null.
`none` means the derived list was empty. `unavailable` means the worker cannot verify derived router IDs.
The report identifies direct IDs absent from a derived list. The list does not show inheritance order.
If either site read fails, check your MSP access before you repeat the comparison.

### Create a separate lab site

Warning: Another client can create a conflict after the last check. The new site can inherit organization defaults.

1. At the first prefix prompt, enter `new-site`. Alternatively, use `new-site` after the device comparison.
2. For a direct review, select the source and the existing lab site. Enter the new `lab-` name and address inputs.
3. Check the protected site, new site name, source, prefix map, and both translated templates.
4. To create all three resources, type `CONFIRM`. With `--dry-run`, the CLI cancels the review.
5. Check each result. If the connection ends, do not repeat the request.

The existing lab site supplies protection only. The worker checks the site list and assignments before each creation.
It uses only the two template IDs that it verifies during this review. A name match cannot replace an ID.
If either template fails verification, the worker skips the site. It never removes a successful template.
The worker verifies the new site and both assignments independently. It does not move devices, deploy EVPN, or test connectivity.

For recovery, use the same login, MSP, organizations, original sites, and `lab-` name.
Enter `result`, `gateway-result`, or `site-result` for the switch, gateway, or site.
If the site result is unknown, inspect the lab and both assignments. Do not submit again.

### Copy switch and standalone gateway templates

For a review without creation, run `python MistHelper.py --menu 310 --dry-run`.
The standalone module also accepts `--dry-run`. A dry run discards the review without a confirmation prompt.

1. Sign in as an administrator of the MSP that manages both organizations.
2. At the first prefix prompt, enter `switch`, `gateway`, or `pair` for both.
3. Select the MSP, source organization, and lab organization. Check each identifier.
4. Select a source site and a different lab site.
5. Enter a new template name that starts with `lab-`.
6. Enter `auto` or the source prefixes. Enter the lab pool and protected prefixes. Include all management and transit routes.
7. Check each source template, destination, excluded subnet, prefix translation, and proposed setting.
8. To create the reviewed templates without assignments, type `CONFIRM` at the terminal. Any other answer cancels the review.

For `pair`, the two templates use the same new name in separate lists. They share one address map.
Enter `auto` to combine the explicit subnets from both templates. The map includes each shared subnet once.
The worker rejects partial overlaps and duplicate subnets within one template.
For manual allocation, enter each source subnet once.
For example, enter `10.0.0.0/24,10.1.0.0/24` if only the switch uses the second subnet.
The worker checks both templates before the first submission. It checks the gateway again before the second submission.
If Mist rejects the switch request, the independent gateway request can still proceed.
If a switch check fails or the result is unknown, the worker skips the gateway.
The worker reports each result separately. It never removes a successful template if the other creation fails.

The source site must have one derived template of the selected type.
If the site has a direct assignment, its ID must match the derived template.
For `derived only`, the site list and site detail must both report a null direct assignment.
The worker checks all derived settings against the organization template before and after the detail request.
This comparison verifies a template copy, not the effective configuration on a device.
For a switch, check `port_usages` in the exact settings. The worker copies up to 256 access and trunk profiles.
Each access profile needs a native `port_network` and can specify a `voip_network`.
Each trunk needs an explicit `networks` list. It can specify a native network and `all_networks: false`.
Use exact network names from the same template. Each VLAN ID must be unique.
With profiles, the template supports up to 256 networks. The worker preserves VLAN IDs and trunk order.
Supported Boolean fields are `disabled`, `poe_disabled`, `stp_edge`, `stp_no_root_port`, `stp_p2p`, and `enable_qos`.
Do not use `ap`, `iot`, `uplink`, `default`, or `dynamic` as profile names.
One dynamic profile, authentication setting, topology ID, or unsupported field blocks the entire template.
A changed source or inherited lab profile stops creation. The worker does not assign ports.

For `dhcp_snooping`, check the `enabled` flag and the network order in the switch review.
The worker requires `all_networks: false` and 1 to 256 distinct local network names.
It preserves `enable_arp_spoof_check` and `enable_ip_source_guard` only when present. It does not copy DHCP bindings.
The worker refuses switch client isolation because it cannot verify the extra VLAN and the lab uplink.
Do not disable a production control to obtain a lab copy.

For a gateway, Mist must report `standalone`. A router template does not qualify.
The gateway review translates network lists, gateways, the router ID, LAN BGP peers, and supported routing policy prefixes.
It preserves AS numbers, BFD settings, and policy order.
The worker translates static gateway `ip_configs` only when each name matches one network in that template.
Supply `type`, `ip`, and `netmask` for IPv4. Supply `type6`, `ip6`, and `netmask6` for IPv6.
For a dual-stack interface, supply both sets on the same named network. Secondary addresses require an IPv4 primary.
The type must be `static`. The address must belong to that network, and the mask must match its prefix length.
Give each `secondary_ips` entry an IPv4 address and a prefix length. The worker keeps the order and each host offset.
The `auto` option includes each distinct secondary subnet once. For a manual list, include each complete subnet.
The worker rejects repeated hosts, partial overlaps, and subnets that belong to another interface on the same gateway.
For example, `10.0.0.7` and `10.0.0.8/24` become `172.20.1.7` and `172.20.1.8/24` when the map assigns `172.20.1.0/24`.
If the map also assigns `10.2.0.0/26` to `172.20.2.0/26`, `10.2.0.17/26` becomes `172.20.2.17/26`.
The worker rejects dynamic template interfaces, external service references, management settings, tunnels, and extra commands.
For a manual comparison without device discovery, use the supplied preview for a gateway pair or application policies.

If the review stops, use the message to identify the failed check.
The worker cannot copy `additional_config_cmds` or `switch_matching`. It does not discard those fields to continue.
For `port_usages`, check the profile mode and the local VLAN references. Do not change production settings for a lab copy.
For other unsupported settings, the message identifies the template type without private field names or values.
If the destination name is in use, choose a unique `lab-` name. A paired review needs that name free in both collections.
If the worker cannot verify access or inventory, it does not claim that the name is in use.
A failed replacement review cancels the previous approval. Start a new review before confirmation.

Enter `auto` to read up to 32 explicit source subnets from the assigned template.
The worker allocates larger blocks first. It does not infer a subnet from a gateway, peer, or policy.
If routing needs a range outside the template subnets, supply the full source list manually.
Both modes support IPv4 and IPv6 together. Review every source and lab pair before confirmation.
The worker compares each supplied derived setting with the source organization template before review and before creation.
If the settings disagree or the source evidence changes, the worker stops without a submission.
The worker checks destination organization networks and up to five lab site templates of each type.
It excludes switch and gateway subnets and explicit gateway router IDs. Unsupported lab template settings block creation.
It excludes overlapping underlay, loopback, and router ID pools from the lab organization and the selected site.
Each list must have a verified total of five or fewer. Missing details or unsupported options prevent review.
The worker checks both lists and their details before and after each creation. It does not inspect other sites.
The exclusions include possible Mist defaults, even when Mist reports a different range.
If Mist omits the page totals or topology options, the worker refuses the review.
If the evidence changes before submission, the worker blocks creation. A change during verification gives an unknown result.
The fabric preview and template review check all devices at the lab site, not only the selected types.
They exclude configured AP and switch management subnets and out-of-band subnets for switches and both gateway nodes.
They also exclude explicit IPv4 and IPv6 subnets on additional switch interfaces and gateway network interfaces.
The check accepts up to 256 named interfaces per device and 256 secondary IPv4 addresses per gateway interface.
Each secondary address needs a prefix length, such as `172.20.1.77/24`. This example protects all of `172.20.1.0/24`.
If a static interface lacks a mask, the check stops. It does not guess a mask from the network name.
IPv4 accepts a dotted netmask or a prefix length such as `24` or `/24`. AP IPv6 accepts a length such as `/64`.
An incomplete static address, a conflicting mode, or an unresolved static management network stops allocation.

#### Campus DNS and time servers

Check `dns_servers`, `ntp_servers`, and `dns_suffix` in each switch or gateway template.
The worker preserves the order, spelling of search domains, and explicit empty lists.
Gateway templates also retain the Boolean `dnsOverride` and `ntpOverride` settings. The worker does not add omitted settings.

Use literal IPv4 or IPv6 server addresses. Each server needs a source range in the address map.

For gateway DHCP relay, check `dhcpd_config.enabled` and each local network name.
Use literal names without wildcard characters. Do not use `enabled` as a network name.
Specify `type` for IPv4 and `type6` for IPv6. Use `relay` for at least one family and `none` for an unused family.
Each relay family needs a matching local subnet and 1 to 32 distinct server addresses.
Use `servers` for IPv4 and `serversv6` for IPv6. Only IPv4 relay supports `server_id_override`.
The worker preserves server order and excludes lab gateway relay hosts, even when DHCP is disabled.
Local DHCP servers, fixed bindings, and custom options prevent review.
For example, `10.0.0.53` becomes `172.20.1.53` when `10.0.0.0/24` maps to `172.20.1.0/24`.
With `auto`, a server outside the selected ranges prevents review. The worker does not guess a network from one host.
Each list accepts up to 256 entries. Unresolved variables, server names, and invalid search domains prevent review.
The worker protects each inherited lab server address. The review does not verify service availability or effective device settings.
The worker also reads the selected lab site settings and all device pages.
It protects explicit site and device DNS and NTP hosts, including management DNS addresses.
If a lab server list contains a name or an invalid address, the worker stops the allocation.
The worker checks the complete host set again before and after creation, including addresses outside the pool.

#### Campus routing instances

Check each virtual routing and forwarding (VRF) instance under `vrf_instances` before confirmation.
Each instance lists its local networks in source order. Each network can belong to only one instance in the template.
A switch instance key must name a member network. A gateway instance key names the instance.
The worker preserves an explicit `vrf_config.enabled` value. It does not enable VRF when the setting is absent.
The review accepts up to 256 instances. Ambiguous names or missing local networks stop the review.

Switch instances can contain `extra_routes` and `extra_routes6` with a single `via` per route.
The [static route rules](#campus-static-routes) also apply inside each instance.
Include the source ranges for every specific destination and next hop. A route does not define an allocation range.
The worker excludes specific destinations and next hops from inherited lab templates.
For a switch VRF, the worker also translates `aggregate_routes` and `aggregate_routes6`.
Each map can contain up to 256 specific destinations. Each destination must fit one source range.
For example, `10.0.0.128/25` becomes `172.20.1.128/25` when the map pairs `10.0.0.0/24` with `172.20.1.0/24`.
The worker preserves a Boolean `discard` and a `metric` or `preference` from 0 through 4294967295.
It keeps null values for `metric` and `preference`. It does not add missing attributes.
Default aggregates and multicast settings in source instances prevent review.
Switch instances can specify `evpn_auto_loopback_subnet` for IPv4 or `evpn_auto_loopback_subnet6` for IPv6.
With `auto`, the worker reserves each explicit loopback pool separately.
With manual ranges, include the entire loopback pool. Do not reuse a network, underlay, or another loopback pool.
The worker excludes inherited lab loopback pools. It does not add an omitted pool.
The lab check protects aggregate destinations on switches and in inherited switch templates.
It also protects explicit switch VRF loopback pools, static destinations, and static next hops on lab devices.
These fields stop the review. No template review changes a device or verifies forwarding.

#### Campus static routes

The preview and the new templates support `extra_routes` for IPv4 and `extra_routes6` for IPv6.
Each map accepts up to 256 destination prefixes. Each prefix must have exactly one `via` address of the same family.
For example, `10.0.0.64/26` through `10.0.0.17` becomes `172.20.1.64/26` through `172.20.1.17` when `10.0.0.0/24` maps to `172.20.1.0/24`.
The default destinations `0.0.0.0/0` and `::/0` stay unchanged. The planner translates their next hops.
The planner does not use a route to infer a source subnet.
Names, variables, missing mappings, and additional route settings stop the affected review.

The planner excludes specific static destinations and all static next hops on lab devices and inherited templates.
A default route does not reserve the entire address family. Protect dynamic routes and unreported transit ranges separately.
The two selected gateway devices contribute routes to the report only. The worker never changes a device.
The worker checks these ranges again before creation and during verification.
If a range changes before creation, the worker blocks the request. A change during verification makes the result unknown.

Supply management, transit, inherited, and organization-wide fabric prefixes separately.
DHCP and automatic IPv6 settings do not identify a subnet. The site checks cannot verify live connectivity.
It refuses unsupported settings, unverified ownership, name conflicts, and changes to the reviewed inventory.
The review expires five minutes after the first check starts. The operation does not assign a template or change existing resources.

Warning: Another client can create a conflict after the final check. This operation does not verify connectivity.
The CLI reports the pending decision before it waits for the worker. For a pair, the switch runs first.
Only the final result confirms creation. A dry run sends a cancellation instead of a creation request.
If the result is unknown or the connection ends after confirmation, do not repeat the submission.
Sign in again with the same account. Enter `result` for a switch or `gateway-result` for a gateway.
The two template types have separate results, even for the same lab name.
Select the same MSP, organizations, and sites. Enter the original lab template name.
Check the saved result and the lab inventory. A missing result does not prove that no creation occurred.

After confirmation, the worker records both actions before the first check. A blocked action did not pass a check.
A skipped gateway did not start. Check the switch result first.
For an unknown result, the worker compares the approved settings with the current lab template.
It reports a match, different settings, no matching name, or an unavailable comparison.
Earlier records can lack the settings fingerprint. A match does not prove who created the template.
An absent name does not prove that the request failed. The worker keeps the reservation and never repeats the request.

### Preview supplied settings

1. Select the Mist cloud.
2. Enter your MSP email address and password at the prompts.
3. If your account requires a verification code, enter the code.
4. To label the preview, enter `sites` at the first prefix prompt.
5. If you entered `sites`, select two different organizations and one site from each list.
6. Enter up to 32 source prefixes in allocation order.
7. Enter one lab pool per source IP family in CIDR notation.
8. Enter at least one protected prefix per family. Include management and transit routes. The combined list permits 128 entries.
9. Enter up to 128 hosts, `fabric`, `bgp`, `templates`, or `-` for prefixes only.

The optional directory combines MSP grants. It accepts up to 200 organizations and one complete page of up to 100 sites per organization.
The preview checks the selected identifiers again before it shows the organization and site names with the result.
The selection does not verify a common MSP, read site settings, or authorize a change.

Separate entries with commas. Use one routing domain per preview.
For a dual-stack example, enter `172.20.0.0/22,fd00::/62` as the pools and `172.20.0.0/24,fd00::/64` as the protected prefixes.
The planner checks each IP family separately. If either pool lacks space, the planner returns no proposal.
Use canonical network prefixes. Each field accepts up to 8192 characters.
An empty required answer cancels the preview. The terminal closes its private session on exit.

For example, use these values:

| Input | Value |
| --- | --- |
| Source prefixes | `10.1.0.0/24,10.2.0.0/24` |
| Lab pool | `172.20.0.0/22` |
| Protected lab prefixes | `172.20.0.0/24` |
| Router addresses | `10.1.0.1,10.2.0.2` |

The preview proposes `172.20.1.1` and `172.20.2.2` for the routers.
It excludes all source prefixes, protected routes, and previous proposals in this request.
It selects the lowest available block of the same size for each prefix.
If a prefix does not fit, the preview returns no address pairs.
Try the largest prefixes first or select a larger pool.

Caution: a missing protected route can cause an address conflict if you manually use a proposal.
Check each proposal against the current lab inventory.
The preview does not read site configuration, reserve addresses, or authorize a clone.

### Preview EVPN and networks

At the router prompt, enter `fabric`. Use the example prefixes, pool, and protected route above.
Enter one JSON line of at most 8192 characters.

Caution: the terminal displays your input. Do not enter credentials, keys, or complete device exports.

```json
{"fabric":{"options":{"underlay":{"subnet":"10.2.0.128/25","as_base":64512},"vs_instances":{"blue":{"networks":["users"]}}},"networks":[{"name":"users","vlan_id":40,"subnet":"10.1.0.0/24","gateway":"10.1.0.1"}]}}
```

The underlay becomes `172.20.2.128/25`. The `users` gateway becomes `172.20.1.1`. VLAN 40 and AS 64512 stay unchanged.
Include both `options` and `networks`. One can be empty.
Include one record for each network that a virtual switch, routed network, gateway, or policy references.
The preview checks names against your records, not against Mist.

### Preview two LAN gateways

At the router prompt, enter `bgp`. Enter one JSON line of at most 8192 characters.
Use the source prefixes, pool, and protected route from the example above.

Caution: the terminal displays your input. Do not enter credentials, authentication keys, or complete device exports.

```json
{"gateways":{"10.1.0.1":{"via":"lan","type":"external","local_as":65001,"bfd_multiplier":3,"import_policy":"lab-in","neighbors":{"10.2.0.2":{"neighbor_as":65002}}},"10.2.0.2":{"via":"lan","type":"external","local_as":65002,"neighbors":{"10.1.0.1":{"neighbor_as":65001}}}},"policies":{"lab-in":{"terms":[{"matching":{"prefix":["10.2.0.128/25"]},"actions":{"accept":true}}]}}}
```

The preview translates the two gateway addresses and their neighbors to `172.20.1.1` and `172.20.2.2`.
The policy prefix becomes `172.20.2.128/25`. The BFD multiplier stays `3` on the first gateway only.
The preview preserves policy order and explicit settings. It does not add missing settings.
Include each referenced routing policy by name. If neither gateway references a policy, use `"policies":{}`.
An unsupported field, duplicate key, missing policy, or unmapped address stops the preview.
To preview both groups, put `fabric`, `gateways`, and `policies` in the same JSON object.
All sections use the same allocation.
The preview does not verify template inheritance, peer reachability, or lab connectivity.

### Compare Layer 3 eBGP settings

Menu 310 and the Operations portal show a separate comparison after translation.
The reference is the MX example in Juniper's *Campus Fabric WAN Router Integration* (May 22, 2026).
For two external IPv4 LAN gateway groups, the preview compares three settings:

| Gateway field | MX example |
| - | - |
| `local_as` | A private AS from 64512 through 64999 |
| `hold_time` | 90 seconds for the group |
| `bfd_multiplier` | 3 with BFD enabled |

In the example above, both local AS numbers differ from the reference range.
Neither group supplies a hold time. The second group supplies no BFD multiplier.
The report distinguishes missing values from explicit differences. It never changes the proposal.
Other inputs show that the comparison is unavailable.
This report does not identify the hardware or verify the BGP peer state, negotiated timers, or active routes.

### Preview templates and application policies

At the router prompt, enter `templates`. Use the example prefixes, pool, and protected route above.
Enter one JSON line. You can include `fabric` and the gateway pair in the same object.

Caution: the terminal displays your input. Do not enter credentials, keys, or complete exports.

```json
{"templates":{"network_templates":[{"name":"floor","networks":{"users":{"vlan_id":40,"subnet":"10.1.0.0/24","gateway":"10.1.0.1"}}}],"gateway_templates":[{"name":"branch","router_id":"10.2.0.2","networks":[{"name":"users","subnet":"10.1.0.0/24"}],"service_policies":[{"name":"lab","action":"allow","services":["tools"],"tenants":["users"]}]}],"services":[{"name":"tools","type":"custom","addresses":["10.2.0.64/26"]}]}}
```

The switch gateway becomes `172.20.1.1`. The router ID becomes `172.20.2.2`.
The `tools` service matches `172.20.2.64/26`. The rule still permits `users` to access `tools`.

Supply at least one switch or gateway template. For a switch, use `network_templates` with a network name map and numeric VLANs.
For a gateway, use `gateway_templates` with a network list.
Each template can contain named `bgp_config` sessions and `routing_policies`.
Include each referenced network and routing policy in the same template.
The preview does not combine templates or assign one to a device.

To check names, add `"destination_names":{"switch":["existing-switch"],"gateway":[]}` inside `templates` in the example.
Supply one list for each template type in your proposal. Use `[]` for a type with no existing names.
The preview compares names without regard to case. If you supply `FLOOR` in the switch list, the preview rejects `floor`.
The result excludes the supplied lab lists. If you omit `destination_names`, the preview does not check existing names.

Warning: Another client can use a proposed name after the check. The preview does not reserve names or write to Mist.

For gateway application policies, supply `services` with `custom` subnets, `apps`, or `app_categories`.
Only `app_categories` accepts `app_subcategories`, such as `["Video", "Audio"]`. Use one to 256 distinct names.
An inline rule can include `"local_routing": false` and `"appqoe": {"enabled": true}`. Use Boolean values, not numbers or strings.
Custom services can include an ordered `specs` list, such as `[{"protocol":"tcp","port_range":"8080,8443"},{"protocol":"udp","port_range":"5000-5010"}]`.
Use `https`, `tcp`, `udp`, `icmp`, `gre`, `any`, or a protocol number from `:1` through `:254`.
Only TCP and UDP accept ports. Use distinct ports from 1 through 65535 or inclusive ranges without overlap.
The comparison accepts up to 256 rules and 256 port entries per rule. It does not insert missing rules.
Each rule needs a unique name, an `allow` or `deny` action, service names, and local network or tenant names in `tenants`.
For a named tenant, the gateway network can supply `"tenants": {"printers": {"addresses": ["10.1.0.9", "10.1.0.64/26"]}}`.
The worker preserves the address order and translates each host and subnet within the parent network.
Use up to 256 matches across the template. Use distinct network and tenant names.
Both IP families require an explicit parent subnet. The review rejects variables and matches outside that subnet.
This manual preview cannot authorize creation. Use `devices` with `1,4,5,7` for a separate review of existing service references.
The preview preserves rule order. It does not resolve service groups, user tenants, path preferences, or variables.
Unsupported fields or missing references stop the preview. The preview does not change Mist.

### Compare devices for a template

At the router prompt, enter `templates`. Use the same prefixes, pool, and protected route as above.
Add `device_pairs` to the `templates` object. Use a unique alias for each device, not an address or a Mist identifier.

```json
{"templates":{"network_templates":[{"name":"floor","networks":{"users":{"vlan_id":40,"subnet":"10.1.0.0/24"}}}],"device_pairs":[{"template":"floor","source":{"name":"live-access","type":"switch","model":"EX4400-48P","role":"access"},"destination":{"name":"lab-access","type":"switch","model":"EX4400-48P","role":"access"}}]}}
```

The preview keeps the `floor` reference and both aliases. The `users` subnet becomes `172.20.1.0/24`.
Use the same type and model on both sides. For switches, supply the same EVPN role.
For gateways, use `type` value `gateway` and a name from `gateway_templates`. Omit `role` for gateways.
You can reference the same template in multiple pairs. You cannot reuse a device alias, even with different capitalization.
The preview checks only the supplied values. It does not verify ports, hardware compatibility, site ownership, or live assignments.

## Examples

```powershell
python .\MistHelper.py -M 11 --output-format sqlite
python .\MistHelper.py -M 13 --output-format sqlite --fast
python .\MistHelper.py --test --output-format sqlite --debug
python .\MistHelper.py -M 11 --debug
python .\MistHelper.py -M 16 --fast
python .\MistHelper.py --mib-check
```

## The two test modes

| Mode | What it runs |
|------|--------------|
| `--test` | Every operation that the registry names `safe` |
| `--testinteractive` | The `safe` set, and every operation that the registry names `interactive_safe` |

`src/foundation/support/utils/operation_registry.py` decides. The classifier fails closed, so an
operation that the registry does not name never runs in an automated pass. That
rule keeps every destructive operation out of both modes.

## Output files

MistHelper writes every output under `data/`.

| Output | Place |
|--------|-------|
| CSV files | `data/` |
| SQLite database | `data/mist_data.db` |
| Runtime log | `data/script.log` |
| Per-host SSH logs | `data/per-host-logs/` |
| Packet captures of menu 197 | `data/packet_captures/<mac>/vlan_<id>/` |
| Weekly inventory | `CombinedInventory_ByWeek/` |
