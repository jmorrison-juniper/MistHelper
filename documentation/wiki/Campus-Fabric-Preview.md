# Preview a selected campus topology

Use this procedure to reproduce an addressing problem in a lab without changing Mist.
The preview does not create a topology, assign a device, or authorize a change.

1. In **Operations**, open the campus fabric page. Sign in with an MSP account.
2. Select one MSP, the production organization and site, and a different lab organization and site.
3. Read the device lists. Select source switches with assigned EVPN roles on one site topology.
4. Select **Fabric topology** and **Networks**. Optionally select **Switch templates** or **Gateway templates**, or both.
5. For comparison only, leave both address fields empty.
6. For a translation, enter one **Lab pool** and a comma-separated list of **Protected prefixes**.
7. Select **Check both lists again and compare devices**.

Include all management, transit, inherited, and organization-wide fabric routes in the protected list.
The preview cannot verify connectivity. It does not read every route or infer addresses from device models.

## Read the comparison

The worker verifies the selected MSP, organization, and site for each network page.
It reads up to 200 organization networks per side. If either read fails, it withholds both reports.
The comparison identifies matching names, explicit VLANs, and overlapping IPv4 or IPv6 prefixes before translation.
The report lists routing references and unresolved names. It identifies unsupported records by ID without their settings.
An organization network does not establish a site or device assignment.
The report identifies unavailable settings separately from a device count of zero.

## Continue to a template review

With a pool, the preview includes the selected templates in the fabric address map.
Each template needs one direct assignment and one matching derived record.
The template preview includes supported routing policies, BGP peers, and BFD settings.
If the templates and reachable networks share a subnet, they share one lab range.
An overlap with an EVPN infrastructure range stops the preview.

The address preview lists all members of the selected topology. It distinguishes selected switches, other switches, and unmatched members.
Read each uplink, downlink, and ESI-LAG reference as a member number in that topology.
An unavailable list does not mean that the switch has no links. The preview does not add suggested or reverse links.
Check the reported pods and links before approval. A change to this evidence stops the next selected template creation.

To preview additional static switch interfaces, select **Device configuration**, **Fabric topology**, and **Networks** with a lab pool.
Select switches on one topology. Check each proposed address and the optional EVPN anycast setting.
The switch network must match a reachable fabric network by name, VLAN, and subnet.
An absent interface map does not prove that the switch has no inherited addresses.
The worker checks these settings again before each selected template creation. It never changes a switch.

To see device routing, select exactly two gateways in addition to switches on the selected topology.
Select **Routing, BGP, and BFD** and **Routing policies** with **Fabric topology**, **Networks**, and the lab pool.
The report shows explicit LAN sessions and local policies separately for each gateway.
It also translates static device interfaces when the device and the reachable fabric specify the same network name and subnet.
The report does not apply these addresses to lab devices.
The report also shows explicit static routes. A change to either gateway route map stops a selected template creation after review.
See the [static route rules](../cli-reference.md#campus-static-routes) for the supported fields and lab exclusions.
It uses the same map for router IDs, peers, and policy prefixes. It does not merge device settings with template defaults.
For one external IPv4 LAN group per router, the report compares settings with the Juniper MX example.
This comparison does not change the proposed settings. It cannot verify active routes or live peer state.
If a local policy or a reachable network is missing, the preview stops. No device settings enter a creation request.

For application policies, select **Gateway templates**, **Application policies**, **Fabric topology**, and **Networks** with a lab pool.
The preview resolves the service names in the assigned gateway template, even without a separate application selection.
It preserves policy order, actions, application names, and categories.
For example, a custom match of `10.0.0.64/26` becomes `172.20.1.64/26` when `10.0.0.0/24` maps to `172.20.1.0/24`.
Missing source services, ambiguous source names, unsupported settings, and unmapped ranges stop translation.
The worker compares each translated service with the lab service list. It does not display lab settings.
`matching` means the settings match exactly. `different` means the same name has different settings.
`ambiguous` means a spelling conflict or multiple matches. `missing` means the lab has no matching name.
The comparison cannot rule out service groups or user tenants with the same names.
A template that requires services has no creation button, even if all service settings match.

Select a source device of each requested template type. For a gateway review, the assigned template must have type `standalone`.
Enter a new `lab-` name below the comparison. Select the review button for the selected templates.
The portal repeats the comparison and checks the settings and map again. If they change, repeat the selection.
Before each creation, the worker checks the source device list, organization networks, site EVPN, and any selected gateway routing again.
If a source check fails, the worker blocks that creation. It keeps any template that it already created.
Check both saved results before you repeat the comparison.
Review the exact settings before you type `CONFIRM`. To stop without a change, select **Cancel review**.
This action creates only unattached templates. It does not create organization networks, attach devices, or deploy the topology.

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
The allocator protects reported lab organization subnets, lab site EVPN pools, possible lab EVPN defaults, and your protected prefixes.
It also excludes direct and inherited lab switch and gateway template subnets, even without a template comparison.
The worker checks up to five templates of each type. Each explicit gateway router ID protects one host address.
For example, an inherited `172.20.1.128/25` blocks the entire `172.20.1.0/24` allocation.
The proposed users gateway then becomes `172.20.2.9`. The underlay becomes `172.20.3.0/24`.
The report counts distinct template prefixes across both address families. It does not show the lab template settings.
**Lab device interface and static route prefixes checked** counts distinct interface subnets, specific route destinations, and next hops at the lab site.
The check covers AP and switch management interfaces, switch out-of-band interfaces, and both gateway out-of-band interfaces.
It also covers explicit IPv4 and IPv6 subnets on additional switch interfaces and gateway network interfaces.
Gateway secondary IPv4 addresses require a prefix length. The report omits the network names and interface settings.
For example, `172.20.1.77` with mask `255.255.255.0` reserves `172.20.1.0/24`, not only one address.
An incomplete static setting or an unresolved static management network stops the preview.
The worker repeats the check before each creation and during verification.
If the result is unknown, check the saved result before any further action.
Include DHCP, automatic IPv6, and unreported routes in your protected list. The count does not prove live connectivity.
If a template has unsupported settings or the assignment changes, the preview stops. Compare without a pool to inspect template IDs.
It uses only explicit source prefixes. It preserves prefix lengths, gateway offsets, and supported EVPN settings.

Use one address family and up to 32 source prefixes. The combined protected list can contain up to 128 entries.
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
The worker excludes known lab switch and gateway subnets, gateway router IDs, organization networks, and site EVPN pools.
Include all other management and transit routes in the protected prefixes.
If a peer needs another subnet, enter the complete source list instead.
For a switch, check the native network, voice network, and ordered trunk list under `port_usages`.
Each network must belong to that template. A missing network or unsupported profile stops the review.
The worker copies the profiles into the new template. It does not assign physical ports.

For a gateway, check the router ID, network gateways, LAN BGP peers, BFD settings, and routing policies.
Check the translated `ip_configs` addresses against each named gateway network.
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
