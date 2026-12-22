# Preview a selected campus topology

Use this procedure to reproduce an addressing problem in a lab without changing Mist.
The preview does not create a topology, assign a device, or authorize a change.

1. In **Operations**, open the campus fabric page. Sign in with an MSP account.
2. Select one MSP, the production organization and site, and a different lab organization and site.
3. Read the device lists. Select source switches with assigned EVPN roles on one site topology.
4. Select **Fabric topology** and **Networks**.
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
It also excludes subnets from up to five direct or inherited lab switch templates, even without **Switch templates**.
For example, an inherited `172.20.1.128/25` blocks the entire `172.20.1.0/24` allocation.
The proposed users gateway then becomes `172.20.2.9`. The underlay becomes `172.20.3.0/24`.
The report counts distinct switch subnets across both address families. It does not show the lab template settings.
If a template has unsupported settings or the assignment changes, the preview stops. Compare without a pool to inspect template IDs.
It uses only explicit source prefixes. It preserves prefix lengths, gateway offsets, and supported EVPN settings.

Use one address family and up to 32 source prefixes. The combined protected list can contain up to 128 entries.
If a reachable reference is missing, check the exact network name and routing references.
If a record is unsupported, compare the inventories without a pool to identify the record.
If a switch has no verified role, check its membership. Do not infer a role from the model.
If the pool has no space, select a larger pool. Keep all protected routes.

## Review a separate switch template

The topology preview cannot create a template. Start a separate switch review with the selected source and lab sites.
In **Source prefixes**, enter `auto` to read the assigned switch template subnets.
Supply the lab pool and protected routes. Check the new mappings before confirmation.
The switch review uses its own allocation. Do not assume that its addresses match the topology preview.
If a peer needs another subnet, enter the complete source list instead.
Only `CONFIRM` creates one new, unattached switch template. No site or device assignment changes.
