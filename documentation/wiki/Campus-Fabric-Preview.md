# Campus fabric lab tools

In **Operations**, select **Campus fabric lab tools**.
Use HTTPS or a local loopback connection. Enable JavaScript.
Shared environment mode cannot provide a private operator session.
If the portal requests an MSP account, open the sign-in link in a new tab.
Return to the original tab. Select **Check MSP access**.

The portal hides the form and results when you leave the tab.
It checks the original MSP session when you return and every 15 seconds while the tab stays visible.
If the session changes, expires, or fails verification, the portal removes the form and results.
Open a new preview from **Operations**.

Select **Compare devices, review templates or a new lab site, or check a result**.
If the private service lacks campus commands, use only the [manual preview](#preview-supplied-addresses).

## Preview a selected campus topology

Use this procedure to reproduce an addressing problem in a lab without changing Mist.
The preview does not create a topology, assign a device, or authorize a change.

1. Select the MSP that manages both organizations. If the name is unavailable, use its identifier.
2. Select **Read organizations**. Select different source and lab organizations.
3. Select **Read sites**. Select one site in each organization.
4. Leave the template and address fields empty. Select **Read both device lists**.
5. Select source devices, device types, or both. Include switches with assigned EVPN roles on one site topology.
6. Select **Fabric topology** and **Networks**. Optionally select **Switch templates** or **Gateway templates**, or both.
7. For comparison only, leave both address fields empty.
8. For a translation, enter one **Lab pool** and at least one **Protected prefix** per source IP family.
9. Select **Check both lists again and compare devices**.

Include all management, transit, inherited, and organization-wide fabric routes in the protected list.
The preview cannot verify connectivity. It does not read every route or infer addresses from device models.

## Map devices without changes

After step 4 above, leave the checkboxes and address fields empty.
Under **Map devices without changes**, use the source numbers above and the lab numbers below.
Enter pairs such as `1:2,2:1` and select **Map devices and EVPN links**.
Check each proposed lab switch role and the lab IDs for its uplinks, downlinks, and ESI-LAG links.
This report has no approval button. It does not prove that ports are free or that links operate.
See [device pairing rules and limits](../cli-reference.md#map-devices-and-evpn-links).

## Generate EVPN infrastructure without storage

Use an MSP administrator login. Select a lab site without a site topology.
Leave the device, type, and component checkboxes empty.
Enter a lab pool and protected prefixes for each address family.
Map 2 to 100 switches from one complete topology. Enter a new `lab-` name.
Select **Review EVPN generation**. Check both sites, the switches, the translated pools, and the links.
Check **Direct fabric port roles** for each switch pair. For example, a direct uplink instead of a downlink gives `different`.
`matching` compares direct routed and aggregate roles only. It does not prove that cables or inherited settings match.
Read **Source overrides against direct lab roles** for each pair. The review compares the member and topology maps separately.
For example, a member uplink can match the lab while a topology downlink differs. The review does not select either override.
If a source port map changes after review, the worker stops before generation. Request a new review.
`none reported` means both maps lack fabric roles. `unavailable` means a map is absent. `unsupported` includes port ranges and dynamic usage.
The generation result excludes this comparison. The worker never assigns ports.
To request a comparison, type `CONFIRM` and select **Generate without storage**.
This action requests `overwrite=false`. It does not activate EVPN or verify connectivity.

Warning: If the result is unknown, do not repeat the request. Inspect the lab for unexpected changes.
Select the same scope and enter the same name. Select **Check EVPN build result**.
See [the generation limits and results](../cli-reference.md#generate-evpn-infrastructure-without-storage).

## Read the comparison

For a device comparison without a topology, select at least one component and omit the pool.
Check shortages by type and model. Equal quantities can hide different models.
If a model changes before comparison, read both lists again. `unavailable` means Mist did not supply a model.
The report does not infer device pairs or prove that a lab switch is free.
**Fabric topology** compares selected source switch roles with all lab switch roles.
The worker checks up to five topologies per site. It does not send switch MAC addresses to the browser.
For a role, `none` is a reported value. `unavailable` means the worker could not verify membership.
Neither means an assigned role.
The template comparison checks direct and derived identifiers at both sites. It does not determine inheritance order.
See [the device comparison limits](../cli-reference.md#compare-devices).

The worker verifies the selected MSP, organization, and site for each network page.
It reads up to 200 organization networks per side. If either read fails, it withholds both reports.
The comparison identifies matching names, explicit VLANs, and overlapping IPv4 or IPv6 prefixes before translation.
The report lists routing references and unresolved names. It identifies unsupported records by ID without their settings.
An organization network does not establish a site or device assignment.
The report identifies unavailable settings separately from a device count of zero.

## Continue to a template review

With a pool, the preview includes the selected templates in the fabric address map.
Each template needs one derived record. A direct assignment must match that record.
For `derived only`, the site list and detail must explicitly report a null direct assignment.
The worker reads the derived record twice. All settings must match the organization template.
This check does not prove which settings a device uses.
The template preview includes supported routing policies, BGP peers, and BFD settings.
Check the switch term names and order. Switch policies can match `evpn`. Gateway policies can match `aggregate` instead.
Both families preserve literal AS paths, repeated AS numbers, standard communities, and local preferences.
The review translates policy prefixes. It does not prove that a device accepts or advertises a route.
If the templates and reachable networks share a subnet, they share one lab range.
An overlap with an EVPN infrastructure range stops the preview.

The address preview lists all members of the selected topology. It distinguishes selected switches, other switches, and unmatched members.
Read each uplink, downlink, and ESI-LAG reference as a member number in that topology.
An unavailable list does not mean that the switch has no links. The preview does not add suggested or reverse links.
Check the reported pods and links before approval. A change to this evidence stops the next selected template creation.
The `pod` number and the ordered `pods` list are separate. An omitted list differs from `pods none`.
The lab address estimate uses the explicit router ID pool or underlay of that topology.
Each estimate keeps the host offset and any mask. `unmapped` means that no explicit pool covers the full range.
`unavailable` means that Mist omitted the field. Do not match addresses to peers by list position.
The worker does not submit these estimates to Mist.

To preview additional static switch interfaces, select **Device configuration**, **Fabric topology**, and **Networks** with a lab pool.
Select switches on one topology. Check each proposed address and the optional EVPN anycast setting.
Check **Interface sources** for each switch. `device` identifies device settings. `member` identifies EVPN member settings.
`topology` identifies an override for that switch in the topology. All reported interface maps must agree.
If the source changes, repeat the comparison. The worker never copies physical ports into a profile.
The address pool excludes lab override networks, static interface subnets, and router IDs in both EVPN scopes.
The switch network must match a reachable fabric network by name, VLAN, and each configured subnet.
Selected static switch and gateway interfaces can identify networks even if Mist reports no virtual switches.
Each selected gateway can also reference a network in a BGP session or a routing policy.
The worker follows their routing references. A missing organization network stops the comparison.
Gateway profiles include the translated tenants of these networks. A conflicting device tenant map stops the review.
The worker protects the entire lab subnet. The report does not show lab tenant names or matches.
For a switch with both static address families on one VLAN, enter both pools and both sets of protected prefixes.
Check both translated hosts before confirmation. A change to either host stops the submission.
An absent interface map does not prove that the switch has no inherited addresses.
The worker checks these settings again before each selected template creation. It never changes a switch.

**Create separate switch profiles.** Select only the three components above and one to five switches with additional static interfaces.
With an MSP administrator login, enter a new `lab-` base name of at most 61 characters.
Select the profile review button. Check each source switch, numbered name, translated address, and VLAN.
Type `CONFIRM` to create the unattached profiles. No device receives a profile. No port or EVPN setting changes.
If a result is unknown, the worker stops. Select **Check profile result** for each full name, including its numbered suffix.

To see device routing, select exactly two gateways in addition to switches on the selected topology.
Compare the tenant addresses on each static interface network. The two gateway profiles keep separate matches even for the same tenant name.
The profiles exclude tenants on other device networks. A change to a reviewed match stops the next submission.
Select **Routing, BGP, and BFD** and **Routing policies** with **Fabric topology**, **Networks**, and the lab pool.
The report shows explicit LAN sessions and local policies separately for each gateway.
It also translates static device interfaces when the device and the reachable fabric specify the same network name and subnet.
The report does not apply these addresses to lab devices.
The report also shows explicit static routes. A change to either gateway route map stops a selected template creation after review.
See the [static route rules](../cli-reference.md#campus-static-routes) for the supported fields and lab exclusions.
It uses the same map for router IDs, peers, and policy prefixes. It does not merge device settings with template defaults.
For one external IPv4 LAN group per router, the report compares settings with the Juniper MX example.
This comparison does not change the proposed settings. It cannot verify active routes or live peer state.
If a local policy or a reachable network is missing, the preview stops.

**Create two unattached gateway profiles.** Use an MSP administrator login. Select only the four components above.
Enter a new `lab-` base name of at most 61 characters. Select **Review two unattached gateway profiles**.
Check the source gateway for each `-1` and `-2` name. Check both organizations, both sites, and the translated settings.
Type `CONFIRM` only for the displayed pair. To keep only the report, leave the review without confirmation.

Warning: Another client can create a conflict after each check. One profile can succeed without the other.
The worker checks all three profile types and verifies each creation separately. It does not assign a profile to a device.
Each profile contains explicit routing and local Layer 3 network dependencies, not organization access policies.
To read each saved result, select the same scopes and enter the full profile name, including its suffix.
Leave the address fields empty. Select **Check profile result**. Do not retry an uncertain submission.

**Create both profile types together.** Select one to five switches on one topology and exactly two gateways.
Each switch needs an additional static interface. Select **Fabric topology**, **Device configuration**, **Networks**, **Routing**, and **Routing policies**.
Supply the lab pools and protected ranges. Enter a new `lab-` base name of at most 61 characters.
Review the shared address map, the numbered switches, and then both gateways.
Type `CONFIRM` only for the displayed profiles. The worker does not assign devices or deploy the topology.
After a definite rejection, the worker keeps the original numbers and continues with independent profiles.
An uncertain result stops later submissions. Use **Check profile result** for each full name.

**Include both templates and a new site.** Use the same device selection and add **Switch templates** and **Gateway templates**.
The source needs both templates, a standalone gateway template, and no unresolved service dependencies.
Enter a new `lab-` base name of at most 61 characters.
Select the review button that lists the profiles, both templates, and a new site.
The other buttons do not include profiles.

Check the protected site and the separate new site. Verify the shared map and the settings for every target.
Type `CONFIRM` once to approve all six to ten actions.
The worker creates the numbered switch profiles first, then the two gateway profiles, then both templates.
It creates the site last with only the two verified new template IDs. The profiles remain unattached. EVPN remains inactive.
A definite rejection permits independent actions. A failed check or uncertain result stops later submissions. Successful creations remain.
Use **Check profile result** for each numbered name.
Use **Check switch result**, **Check gateway result**, and **Check site result** with the base name.

For application policies, select **Gateway templates**, **Application policies**, **Fabric topology**, and **Networks** with a lab pool.
The preview resolves the service names in the assigned gateway template, even without a separate application selection.
Check the named tenants under each gateway network. Each host and subnet must stay inside its parent network after translation.
For example, `10.0.0.9` and `10.0.0.64/26` become `172.20.1.9` and `172.20.1.64/26` when `10.0.0.0/24` becomes `172.20.1.0/24`.
The comparison accepts a local network name or a unique tenant name from that network.
An address change after review stops creation. A change in the returned settings leaves the result unknown.
It preserves policy order, actions, application names, and categories.
Check the subcategory order in each category service. A change to that order prevents a match.
Check the client and service limits in both directions. For example, `client_limit_down: 0` allows unlimited downloads.
If the lab omits that limit, the definitions do not match.
Check `failover_policy`, `sle_enabled`, and `ssr_relaxed_tcp_state_enforcement` when present. The worker does not add default values.
In the gateway rules, `local_routing` controls access within the same VRF. `appqoe.enabled` controls application quality of experience.
The review distinguishes an explicit false value from an absent option. Neither option activates a policy during creation.
For example, a custom match of `10.0.0.64/26` becomes `172.20.1.64/26` when `10.0.0.0/24` maps to `172.20.1.0/24`.
Missing source services, ambiguous source names, unsupported settings, and unmapped ranges stop translation.
The worker compares each translated service with the lab service list. It does not display lab settings.
Check the order of custom service protocols and ports. A different port or rule order gives a `different` result.
`matching` means the settings match exactly. `different` means the same name has different settings.
`ambiguous` means a spelling conflict or multiple matches. `missing` means the lab has no matching name.
The comparison cannot rule out service groups or user tenants with the same names.
The worker stops a source rule that names a service with no organization record, such as a service group.
It also stops a rule tenant that is not a template network, such as a user tenant, and a linked policy with an override.
Each case shows its own cause. The Mist contract does not define these dependencies, so the worker cannot prove equivalence.

**Store gateway rules without activation.** Select a source gateway and only the four components above.
If each service shows `matching`, enter a new `lab-` name. Select **Review selected gateway template**.
The worker compares each organization service with its site record. The ID and complete settings must match within each organization.
Check the rule order, local tenants, translated source addresses, protocols, and ports before you type `CONFIRM`.
This decision creates only an unattached standalone gateway template. It does not create services or policies or change traffic.
Before submission, a changed service ID or definition blocks creation. After submission, a failed check leaves the result unknown.
Use **Check gateway result** with the same name. A matching template alone does not verify its dependencies.
Caution: Do not attach the template without an independent policy review. A name conflict can change traffic handling.

### Check linked organization policies

In either gateway policy review, check **Verified lab policy links in rule order**.
For example, if `first` appears in that list, the review shows the full rule but the new template references the matching lab policy.
The worker keeps inline rules in their original positions. It does not copy a production policy ID.
Each organization policy must match its resolved site record. Both organizations must supply the same rule under the same name.
An override, a missing record, or a spelling conflict stops the review.
If the lab policy changes before submission, repeat the comparison. If it changes during submission, check the saved result before any other action.

### Review both templates with application policies

Select a switch and a gateway.
Select **Fabric topology**, **Networks**, **Switch templates**, **Gateway templates**, and **Application policies**.
Supply the lab pool and protected prefixes. Check the service comparison.
If all services match, select **Review selected switch and gateway templates**.
Verify both unattached templates, the shared address map, the rule order, and the translated services before you type `CONFIRM`.
The worker checks both templates before the first submission. It checks the services again before and after gateway creation.
This decision cannot create a site or change a service. A failed service check does not authorize a smaller decision.
If the switch result is unknown, the gateway stays skipped. A definite switch rejection permits the independent gateway.
Check each saved result separately.

If lab service matches remain unresolved, verify the blocked gateway message.
Only a complete comparison with a standalone gateway can offer this separate review.
Enter a new `lab-` name. Select **Review selected switch template**.
The portal repeats the comparison. If a policy or service changes, repeat the selection.
Check the original address map. Type `CONFIRM` only to create the unattached switch template.
Cancellation creates nothing. No gateway, service, application policy, device, or EVPN topology changes.

Select a source device of each requested template type. For a gateway review, the assigned template must have type `standalone`.
Enter a new `lab-` name below the comparison. Select the review button for the selected templates.
The portal repeats the comparison and checks the settings and map again. If they change, repeat the selection.
Before each creation, the worker checks the source device list, organization networks, site EVPN, and any selected gateway routing again.
If a source check fails, the worker blocks that creation. It keeps any template that it already created.
Check both saved results before you repeat the comparison.
Review the exact settings before you type `CONFIRM`. To stop without a change, select **Cancel review**.
This action creates only unattached templates. It does not create organization networks, attach devices, or deploy the topology.

## Create a separate lab site

Warning: Another client can create a conflict after the last check. The new site can inherit organization defaults.

1. Select the source and the existing lab site. The existing site supplies protection only.
2. Enter a new `lab-` name and the address inputs. Select **Review new site and both templates**.
3. Alternatively, after a device comparison, enter the name and select **Review a new site with the selected templates**.
4. Check the source, protected site, new site, full address map, and both translated templates.
5. Type `CONFIRM`. Select **Create both templates and the new site**.

Only an eligible switch and standalone gateway pair permits a site review.
The worker checks the source and lab again before each request. All three resources use the same new name.
The site requires both template IDs from this review. The worker never selects existing templates by name.
If a check fails, the worker keeps each successful template. No device moves. The worker does not deploy EVPN or test connectivity.

For recovery, use the same account, MSP, organizations, original sites, and lab name. Leave the address fields empty.
Select **Check site result**. Check both template results separately.
If the site result is unknown, inspect the lab and both assignments. Do not submit again.

## Address example

The source topology uses `10.1.0.0/24` for the underlay. Its virtual switch references the `users` network.
That network uses `10.0.0.0/24` and gateway `10.0.0.9`.
The lab pool is `172.20.0.0/22`. The operator protects `172.20.0.0/24`.
With no other overlapping exclusions, the preview gives these results.

| Setting | Source | Lab proposal |
| - | - | - |
| Users | `10.0.0.0/24` | `172.20.1.0/24` |
| Gateway | `10.0.0.9` | `172.20.1.9` |
| Underlay | `10.1.0.0/24` | `172.20.2.0/24` |

The preview follows routing references from the selected topology. It excludes unrelated networks from the translated settings.
The allocator protects reported lab organization subnets, organization and site EVPN pools, possible EVPN defaults, and your protected prefixes.
The comparison shows the number of distinct EVPN prefixes for both lab scopes. It does not reveal organization topology names or members.
The allocator protects explicit router IDs and downlink addresses, even outside automatic pools.
If a downlink has a mask, the allocator excludes its entire subnet. A bare address protects one host.
The worker checks up to five organization topologies and five topologies at the selected lab site.
If either list is incomplete or larger, the worker refuses allocation. Protect routes from other sites separately.
It also excludes direct and inherited lab switch and gateway template subnets, even without a template comparison.
The worker checks up to five templates of each type. Each explicit gateway router ID protects one host address.
For example, an inherited `172.20.1.128/25` blocks the entire `172.20.1.0/24` allocation.
The proposed users gateway then becomes `172.20.2.9`. The underlay becomes `172.20.3.0/24`.
The report counts distinct template prefixes across both address families. It does not show the lab template settings.
**Lab device interface and static route prefixes checked** counts distinct interface subnets, specific route destinations, and next hops at the lab site.
The check covers AP and switch management interfaces, switch out-of-band interfaces, and both gateway out-of-band interfaces.
The prefix count includes explicit DNS and NTP addresses from the lab site and its devices.
It also includes upstream DHCP relay addresses from lab gateways.
The worker protects management DNS addresses even when the global DNS list differs.
If a server list contains a name instead of an IP address, the worker stops the allocation.
It also covers explicit IPv4 and IPv6 subnets on additional switch interfaces and gateway network interfaces.
Gateway secondary IPv4 addresses require a prefix length. The report omits the network names and interface settings.
For example, `172.20.1.77` with mask `255.255.255.0` reserves `172.20.1.0/24`, not only one address.
An incomplete static setting or an unresolved static management network stops the preview.
The worker repeats the check before each creation and during verification.
If the result is unknown, check the saved result before any further action.
Include DHCP, automatic IPv6, and unreported routes in your protected list. The count does not prove live connectivity.
If a template has unsupported settings or the assignment changes, the preview stops. Compare without a pool to inspect template IDs.
It uses only explicit source prefixes. It preserves prefix lengths, gateway offsets, and supported EVPN settings.

Use up to 32 source prefixes across IPv4 and IPv6. The combined protected list can contain up to 128 entries.
For example, enter `172.20.0.0/22,fd00::/62` in **Lab pool** and `172.20.0.0/24,fd00::/64` in **Protected prefixes**.
If either family lacks a pool, a protected prefix, or available space, the portal cannot offer a partial review.
If a reachable reference is missing, check the exact network name and routing references.
If a record is unsupported, compare the inventories without a pool to identify the record.
If a switch has no verified role, check its membership. Do not infer a role from the model.
If the pool has no space, select a larger pool. Keep all protected routes.

## Review switch and standalone gateway templates

The topology preview cannot create a template. Select the source and lab sites for a separate review.
Enter a new template name that starts with `lab-`.
In **Source prefixes**, enter `auto` to read the assigned template subnets.
Supply the lab pool and protected routes. Check the new mappings before confirmation.
Select **Review switch template** or **Review gateway template**.
To use one address map for both templates, select **Review both templates**.
Both templates use the same new name in separate lists.
Enter `auto` to combine both subnet lists. Each shared subnet receives one lab range.
The review rejects partial overlaps and duplicate subnets within one template.
Check both source identifiers and both sets of exact settings before approval.
Each review uses its own allocation. Do not assume that its addresses match the topology preview.
The worker excludes known lab switch and gateway subnets, gateway router IDs, organization networks, and organization and site EVPN pools.
Include all other management and transit routes in the protected prefixes.
If a peer needs another subnet, enter the complete source list instead.
For a switch, check the native network, voice network, and ordered trunk list under `port_usages`.
Each network must belong to that template. A missing network or unsupported profile stops the review.
The worker copies the profiles into the new template. It does not assign physical ports.

For switch DHCP snooping, compare `enabled` and the ordered `networks` list under `dhcp_snooping`.
The list must contain 1 to 256 distinct local network names. The worker requires `all_networks: false`.
Check the optional ARP inspection and IP source guard flags. The worker preserves false values and does not add missing flags.
The worker does not copy live DHCP bindings. A change to inherited lab controls stops creation.
The worker cannot verify the VLAN and uplink for switch client isolation. It refuses that template rather than omit the control.

For virtual routing and forwarding (VRF), check the enablement flag and the ordered networks under each `vrf_instances` entry.
For a switch instance, check the translated route destinations and next hops.
For each aggregate route, verify the translated prefix, discard flag, metric, and preference.
An aggregate cannot span separate address mappings. Lab switch aggregates also protect the address pool.
Check each explicit switch VRF loopback pool against the address map.
For example, a source pool of `10.2.0.0/26` needs a separate `/26` range in the lab.
If a loopback pool overlaps a network or another pool, the worker stops the review.
The worker reserves inherited lab pools and does not assign a loopback address to a device.
For example, a default route keeps `0.0.0.0/0`. Its next hop changes from `10.0.0.9` to `172.20.1.9` in the address example.
See the [routing instance limits](../cli-reference.md#campus-routing-instances).

Check the translated DNS and NTP server addresses and the order of the DNS search suffixes.
For gateway DHCP relay, check `dhcpd_config.enabled` and the exact local network names.
The worker rejects wildcard characters and names that match the `enabled` flag.
Use explicit `type` and `type6` modes. Specify `relay` for each active family and `none` for the other family.
Check the ordered IPv4 `servers` and IPv6 `serversv6` lists. Each relay list accepts 1 to 32 distinct addresses.
The IPv4 relay can include `server_id_override`. The portal does not copy local DHCP service, client bindings, or custom options.
For a gateway, also check `dnsOverride` and `ntpOverride`. The worker does not add default values.
The server lists require IP addresses within the source ranges. A server name or an unmapped address prevents approval.
The worker protects inherited lab server addresses. It does not check whether the servers respond.

For a gateway, check the router ID, network gateways, LAN BGP peers, BFD settings, and routing policies.
Check the translated `ip_configs` addresses against each named gateway network.
For a dual-stack network, check both static hosts and masks in the gateway template and in each selected router profile.
If either family lacks a matching subnet, the worker refuses the interface. Secondary hosts require a primary IPv4 address.
Each static address keeps its offset and mask. Secondary IPv4 addresses can use separate subnets.
Use `auto` or include each complete secondary subnet in the source list. The review keeps the original address order.
The address map includes explicit secondary subnets from both selected routers. The worker does not change the routers.
An unknown network, a different mask, or a dynamic template interface stops the review.
The worker rejects unsupported settings. It does not copy a router template or create application services.

If the portal reports `port_usages`, check the access or trunk mode and the local VLAN names.
The worker cannot copy `switch_matching` rules or `additional_config_cmds`. It does not display private settings in an error.
If the destination name is in use, select a new `lab-` name. For a pair, check both template collections.
An incomplete inventory does not prove a name conflict. A failed replacement review cancels the previous approval.
Start a new review. Do not change the production template to remove a warning.

Warning: Another client can create a conflict after the last check. The review does not verify connectivity.
Missing page totals or topology options block the review.
Check both site identifiers, exclusions, translations, and exact settings. To stop, select **Cancel review**.
Check the direct source site count for each template. It excludes the selected site for `derived only`.
The review counts other sites with a missing assignment field separately. An explicit null is not a missing field.
The site list does not show inherited use at other sites.
The worker checks reported direct switch and gateway assignments across the lab organization.
A missing field does not prove that a lab site uses no template.
After the worker reads the new template, it checks both inherited template lists and protected addresses at the selected lab site.
If an assignment or a protected address changes during verification, the result stays unknown. Do not submit again.
If a site assignment changes, repeat the review even if the counts stay the same.

To proceed, type `CONFIRM`. Select **Create one unattached template** or **Create two unattached templates**.
Only `CONFIRM` permits creation of the displayed templates. No site or device assignment changes.
The worker checks both requests before the first creation. It checks the gateway again before the second creation.
If Mist rejects the switch, the independent gateway can still succeed.
The portal names the pending request and prevents a second submission while it waits.
The message describes the request, not a verified result. Do not refresh the page to repeat the request.
If the switch result is unknown or a check fails, the worker skips the gateway.
Check each result separately. The worker never removes a successful template.
If the result is unknown, do not submit again.
Use the same login, MSP, sites, and template name. Leave all three address fields empty.
Select **Check switch result** or **Check gateway result**. Check the lab inventory before further action.
The saved results distinguish a blocked check from a skipped gateway, even after a worker restart.
For an unknown result, the portal compares the current lab settings with the approved settings when possible.
Neither a match nor an absent name resolves the uncertainty. The name stays reserved.
If the comparison is unavailable, check your access and inspect the lab inventory.

## Preview supplied addresses

Use this form to check your own entries without a creation request.
To add labels, select **Select organizations and sites** before you enter addresses.
Select different organizations. Select **Read sites**. Select one site from each list.
To remove the labels, select **Cancel site selection**.
The directory combines MSP grants. It accepts up to 200 organizations and one complete page of up to 100 sites per organization.
The portal checks the names and identifiers again before display.
This does not verify a common MSP, read site settings, or authorize a change.

Enter source prefixes, one lab pool per IP family, and protected lab prefixes. Include management and transit routes.
Separate entries with commas. For router addresses, use the host field.
For optional JSON, expand the example below the field. Do not enter credentials, keys, or complete device exports.
You can combine `fabric`, `gateways`, `policies`, and `templates` in one object.

- For `fabric`, supply EVPN options and each referenced network once.
- For two gateways, supply both addresses, BGP settings, and all referenced routing policies.
- For each template, supply its own networks and routing policies.
- For application policies, supply named services and network tenants. The preview preserves the order of allow and deny rules.
- Under `templates`, use `device_pairs` with unique device aliases. Match the type, model, and switch role.
  For gateways, omit the role and select a gateway template.

For name checks, replace the `destination_names` examples with current lab names for each selected template type.
Use an empty list only for a type with no existing templates.
If the switch list includes `FLOOR`, the portal rejects `floor`. If you omit `destination_names`, the portal skips name checks.
Warning: Another client can use a proposed name after the check. The preview does not reserve names.

Select **Calculate address pairs**. The preview preserves prefix sizes, host offsets, explicit BFD settings, and policy term order.
One map covers EVPN, network gateways, BGP neighbors, template router IDs, custom service subnets, and supported policy prefixes.
For two external IPv4 LAN gateway groups, **Reference design comparison** uses the Juniper Layer 3 eBGP MX example.
It checks the local AS, group hold time, and BFD multiplier. It reports unavailable values separately without changing the proposal.
An unresolved network reference prevents a partial result. If the session expires during calculation, the portal discards the result.
The manual preview cannot verify inventory, device compatibility, inherited settings, or peer reachability. It does not assign templates or change Mist.
