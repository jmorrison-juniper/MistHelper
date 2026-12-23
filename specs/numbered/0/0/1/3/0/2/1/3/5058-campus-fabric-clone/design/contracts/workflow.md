# Workflow Contracts: Campus Fabric Clone

## Discovery and review

Both interfaces use the same validated selection and immutable plan. A plan includes source and destination names and identifiers, component selections, dependencies, translated addresses, protected connectivity, conflicts, unsupported items, and proposed actions. Discovery sends no writes.

## Isolated read boundary

The CLI and portal must not call the SDK through the application process. Each operator uses an
isolated worker that owns the authenticated Mist session. The worker must silence SDK output before
authentication and before each read. A worker failure must not change the logging of another
operator or disclose SDK output, request URLs, response bodies, or credentials.

The interfaces exchange bounded, validated request and reply records with the worker. They do not
receive the SDK session or a raw Mist response. Each command names an allowlisted read and the
minimum scope it needs. It returns only the fields needed for selection or a safe failure code.
The worker must reject malformed requests, oversized replies, incomplete pages, and unknown commands.
It must not return partial results as a complete inventory.

The worker binds each scoped request to its authenticated operator and selected MSP. Identity and
MSP discovery may run before the MSP selection. Before an organization-specific read, the worker
must verify that the selected MSP grants access to that organization. Before a site-specific read,
it must verify that the selected site belongs to that organization. An organization grant through
a different MSP does not satisfy the selected-MSP check. The worker must repeat these checks for
each scoped read. A validated list does not prove that the server returned an atomic snapshot.

Timeouts, cancellation, and worker termination must prevent a late reply from becoming selection
evidence. The interfaces must show the failure and must not accept a partial selection as a plan.
The selection commands must expose no write operation. Selection and projected reads cannot authorize a write.

The operator process disables SDK output before login and again before each GET request.
Menu 310 and the Operations portal use a private operator session for manual address, EVPN, network, and gateway previews.
The portal requires both CSRF protection and a form proof for the original operator session.
The proof cannot grant access without the live session. It does not contain the browser cookie.
The tab hides the form and results before a page restore or a change to a hidden state.
It checks the proof on return and every 15 seconds while visible. A failed check removes the private content.
The optional JSON accepts `fabric`, the pair `gateways` and `policies`, and `templates` in any combination.
The `templates` object accepts `network_templates` and `gateway_templates` lists and an optional `services` list.
At least one template must contain settings. Reject unsupported fields rather than omit part of a configuration.
Optional `templates.device_pairs` compares source and destination profiles against a supplied template of the same device type.
Reject repeated aliases across both sides, different models or switch roles, and missing template references.
Preserve the pair order. Do not interpret a match as a device assignment.
Each service policy must name supplied services and local network tenants. Preserve the policy order.
These records do not establish the inheritance order, device compatibility, or destination ownership.
Each network reference must match one supplied network. This check does not prove live inventory completeness.
Optional `templates.destination_names` lists existing names by `switch` or `gateway`. Require exactly the proposed families.
Compare normalized names without regard to case. Do not include these lists in the translated settings.
The current SDK-backed selector is not available to operators.
The `worker.campus` reader accepts `op=campus`, one `name`, and one `args` object.
The operator worker does not yet dispatch these commands. They are available only in synthetic tests.

| Name | Exact argument fields | Result fields per row |
| - | - | - |
| `msps` | None | `id`, `name` |
| `organizations` | `msp_id` | `id`, `name` |
| `sites` | `msp_id`, `org_id` | `id`, `name` |
| `devices` | `msp_id`, `org_id`, `site_id` | `id`, `type`, `model` |
| `fabric` | `msp_id`, `org_id`, `site_id` | `id`, `model`, `topology_id`, `role` for each switch |
| `templates` | `msp_id`, `org_id`, `site_id` | `field`, `state`, `id`, `derived_ids` |

The template reply reports `complete=false`. It preserves `missing`, `null`, and `present` for each direct reference.
For gateway, network, and site templates, `derived_ids` lists observed identifiers in response order, not inheritance order.
For a router template, `derived_ids` is null because the reader has no verified lookup.
The reader verifies the operator, MSP, organization, site, and direct references before each derived GET and before release.
A changed reference, access failure, foreign record, duplicate identifier, or inconsistent page invalidates the entire result.
The three lists together must contain at most 2,000 identifiers and fit the reply limit.
No template configuration leaves the worker. These observations cannot authorize a write.

The reader checks the current login and selected MSP before it lists organizations.
Each site page requires a new organization membership check.
Each device page requires a new site list and a matching site detail.
The reader rejects extra arguments, missing identifiers, or a change of identity.
It rejects results above 2,000 rows, labels above 256 characters, or ASCII replies above 60,000 bytes.
It returns no rows after a failed check. The reader does not prove a consistent snapshot.

## Authorization

### Private switch commands

Use `op=campus_switch` with one `name` and one `args` object. Reject extra fields at every level.
Only the worker that owns the login keeps the source evidence and the pending review.
The parent supplies no path, operator identity, template ID, or write body.

| Name | Exact argument fields | Result |
| - | - | - |
| `review` or `pair_review` | `msp`, `source`, `destination`, `name`, `family`, `allocation` | One random reference, the warning, and the complete operator review |
| `apply` | `reference`, `answer` | One status for each approved action |
| `cancel` | `reference` | Confirmation that the worker discarded the review |
| `result` | `msp`, `source`, `destination`, `name`, `family` | The original operator's status or null. Only `unknown` includes `observation`. |

Each site uses `org_id` and `site_id`. The allocation uses `sources`, `pool`, and `protected`.
The review includes the translated settings, not the raw source or the destination inventory.
A new review invalidates the old reference. Each confirmation attempt consumes the reference before any submission.
Never put a reference in a URL or a log. Discard it when the operator session ends.
After a restart, the operator needs no address inputs to check a result. A result never authorizes another submission.

### Direct lab assignments

After the new template detail GET, check both derived lists at the selected lab site.
Compare the protected networks, topology, and management addresses with the review.
If a comparison fails, retain the reservation and report an unknown result. Skip the next action in the pair.

Check the switch and gateway fields on each lab site page. A missing field does not establish the absence of an assignment.
Compare the selected detail with each explicit list value. Reject a reference outside the requested template collection.
If a site assignment changes before submission, block the action. After submission, keep an unknown result and the reservation.
Do not send another site identity to either interface.

### Shared source templates

Each review has a `source_template` object with `identity`, `usage`, and a Boolean `derived_only`.
The first integer in `usage` counts direct sites. Include the selected site only for a direct assignment.
The second counts other sites without the requested field. Reject Boolean values and negative counts.
Require at least one direct site for a direct assignment. Reserve one of the 2,000 site slots for the selected derived-only site.
An explicit null means no direct assignment. A missing field does not prove absence.
Require explicit null in both the list and detail for a derived-only template.
Require one complete derived record with the same owner, identifier, and settings as the organization template.
Read that record before and after the organization detail. Verify the site owner and access again before release.
Require the same `derived_only` value in the selected plan and final review.
Never infer effective device settings or attachment permission from this record.
Keep other site identifiers inside the worker. Reject incomplete pages and changes to assignments before submission.

### Lab management ranges

Read `getSiteSetting` for the selected lab site with the same permission as the device pages.
Require one successful response without a continuation and matching `site_id` and `org_id`.
Reserve `dns_servers` and `ntp_servers` on the site and devices. Include management `dns` addresses.
Reject unresolved server entries and lists above 256 entries. Release no partial inventory.
Compare the complete protected set before and after each submission, including hosts outside the pool.

Use `management_prefixes` with `msp_id`, `org_id`, and `site_id`. Check the grant before each page and after the last page.
Return only the verified site scope, `ok=true`, `complete=false`, and sorted distinct `prefixes`.
Read `ip_config` for access points and switches. Read `oob_ip_config` for switches and gateways, including gateway `node1`.
For switches, read `other_ip_configs`. For gateways, read `ip_configs` and `secondary_ips`.
Check at most 256 named interfaces per device and 256 secondary addresses per interface. Reject larger inputs without truncation.
Use both address families on these named interfaces. Require canonical IPv4 host and prefix notation for secondary addresses.
Reject unknown interface fields and incompatible device types. Never return the interface names or the raw settings.
Require an address and a valid mask for a static setting. Reject ambiguous ownership, families, modes, and masks.
Dynamic settings do not prove a range. Manual protection remains mandatory.
Keep the complete management prefix set in private review evidence. Reject drift even outside the selected pool.

### Operator confirmation

The CLI and portal show the full review before accepting exact `CONFIRM`. Approval belongs to the authenticated operator and exact plan fingerprint. A changed plan, expired evidence, another operator, or a different destination invalidates approval.

For a switch review, compare the returned scope and address inputs with the original request.
Verify the warning and the complete set of reply fields. Recalculate the prefix pairs with the extra exclusions.
Validate the translated switch settings against the destination prefixes. Never display an unchecked worker reply.
Show the MSP, both organization and site names and IDs, the original template, and the new name.
Show the pool, both exclusion lists, address pairs, exact settings, and concurrent write warning.
Do not print the private reference. Send only the reference and the exact decision to the original worker.
Use a terminal for CLI confirmation. Reject browser answers, redirected streams, incomplete lines, and padded text.
End the review on cancellation. Never substitute a default answer.

### Portal switch review

Offer the separate switch form only when the operator service implements `run_campus(token, message)`.
The generic menu executor and the shared Mist account cannot run this operation.
Use the original login and the selected MSP for each list. Require two different organizations and sites.
Show a missing MSP name as unavailable next to its verified ID. Never invent a name.
Use POST with CSRF protection and the login proof for each step. Reject duplicate and unexpected fields.
Bind the decision to the reference from a validated review with a separate server proof.
Never accept a body or a destination on a decision. An incorrect answer cancels the review.
Withhold late results after logout. Treat an unverified submission result as unknown, not as permission to retry.
Use the same login scope and template name to check the latest result without a new submission.

### Authenticated command transport

Send only validated `campus` and `campus_switch` messages over the original private worker pipe.
Check the session before and after the exchange. Refuse a busy worker instead of waiting in a queue.
Allow 120 seconds for a directory request and 240 seconds for a switch request.
Give the parent 30 more seconds to receive the result. Refuse approval if the login can expire during this interval.
Discard the pending review on shutdown. If the worker fails during submission, check the saved result after a new login.
Use only the application export directory to locate private storage. Reject a missing or redirected directory.
Menu 310 is destructive. Use `switch`, `gateway`, `pair`, or a verified device comparison for a review.
Use `result` or `gateway-result` for a saved status without a review.

## Execution

The source adapter exposes read operations only. The destination adapter exposes only verified create operations. A destination operation cannot run when object isolation, conflict detection, permission, or address safety is unknown.

Warning: Another client can create a conflicting resource after the final check. Mist does not guarantee an atomic check and create.
The owner accepts this risk. Show the warning before confirmation. Compare the current inventory with the reviewed inventory immediately before each submission.
Disable automatic retries and redirects. Verify a new identifier and an unambiguous name in the destination list.
Read the new resource and compare its supported settings with the reviewed settings. Never delete or repair a conflicting resource automatically.

The first operation copies one verified switch template under the shared source rules.
Compare each supplied derived setting with the organization record before review and again before submission.
Allow an ID-only projection. Reject any added or contradictory setting, including a difference in JSON type.
Require separate source and destination organizations and sites under one selected MSP.
Use a new `lab-` name. Translate only supported fields through the same address planner as the preview.
Read the destination organization networks with fresh MSP and organization checks for each page.
Reject inconsistent pages, foreign networks, proxy errors, and unsupported records.
Add explicit destination subnets that overlap the selected pool to the operator exclusions.
Show the added exclusions in the review. Never replace the operator's protected routes.
Compare the supported network settings before and after submission. A change blocks submission or makes the result uncertain.
Read the destination site's derived switch templates. Require the direct assignment, if present, in that list.
Check up to five distinct template details against the lab organization. Refuse larger lists without truncation.
Require the organization list to confirm each derived template ID and name.
Protect the union of their supported subnets without assuming inheritance order.
Refuse conflicting derived settings, unresolved fields, or an assignment change during discovery.
Compare the template evidence again before and after submission. Never display unrelated template settings.
This check does not discover all routes, management interfaces, site settings, or gateway template assignments.
Do not attach the template or modify any existing site, device, or shared template.
The operator must verify connectivity and address use separately before any later attachment.

An operation failure blocks its dependents. An uncertain result blocks retries and dependents until reconciliation establishes the destination state. Independent actions continue only when their evidence remains valid.

## Reporting

The CLI and portal report each action as created, skipped, blocked, failed, or unknown. Reports show dependency failures and recovery guidance. Reports and logs do not disclose secrets.

Before the switch POST, commit an `unknown` result and verify it with a separate read.
Block another attempt for the same destination organization and normalized switch template name across workers that share the store.
A definite rejection records `failed`. Expiry before submission records `blocked`. Both require a new review.
Never infer failure from a timeout or a restart.
Only the original operator with current MSP access and matching site evidence can inspect the result.
An unavailable store blocks submission. A failed final update leaves the outcome uncertain.
The local record cannot prevent another client from writing to Mist.

## Optional site labels for a manual preview

Use the private operator directory to list organizations available to the MSP account.
The directory combines MSP grants. It does not prove membership in one selected MSP.
Accept two different organizations. Read each site list through the authenticated worker.
Reject incomplete lists, invalid names, duplicate identifiers, or a site outside the selected organization.
Read the lists again before the final display. Check the original login after each worker response.
Keep identifiers in the form body, not the URL. Do not store the selection.
The selection labels a manual address proposal only. Never use it for staging, authorization, or address protection.

## Device and component selection

Use the fixed `devices` read for both sites under one selected MSP. Require distinct organizations and distinct sites.
Show source device IDs and types. Accept the union of individual choices and complete types.
Require one or more component choices from the common list. Do not require a template name or address inputs.
Bind the browser form to the original login, both sites, and both inventories.
Repeat both reads before the report. Reject a changed inventory, duplicate ID, unknown choice, or incomplete reply.
Report each selected ID, requested component, lab count by selected type, and shortage.
Counts do not prove model compatibility, availability, or safe attachment. Do not accept confirmation or submit changes here.

Keep the optional model code from the same device page as the ID and type. Reject an invalid model code.
Represent a missing or null model as unavailable. Never count it as a match, even against another unavailable model.
Compare the exact model and type together. Report the selected source count and the lab count for each model.
Bind this evidence to the original site pair and reject a change before the report. Do not infer an EVPN role.

For `fabric`, return `ok`, `complete=false`, `site_id`, `rows`, `topologies`, and `unmatched`.
Accept up to five site topologies. Reject continuation, conflicting ownership, duplicate members, and unknown role codes.
Keep MAC addresses inside the worker. An unmatched switch has null topology and role fields.
Report the number of topology members without a site switch match. Compare the switch IDs and models with the survey.
Show the selected source switches and lab roles. This evidence cannot establish organization membership or port compatibility.

For switch template staging, require page totals for the lab site EVPN list, including an empty list.
Require administrator access and verified ownership for each read. Reject absent or unsupported topology options.
Exclude overlapping explicit underlay, loopback, and router ID pools. Also reserve the documented defaults for each topology.
The defaults are conservative exclusions, not settings to insert or evidence of active use.
Compare the original site topology evidence before and after the single POST. Never send topology details to the parent.

### Template references in the device report

If the operator selects switch or gateway templates, read `templates` once per site after validating the choices.
Show all four families for context. Keep missing fields, null values, and direct identifiers distinct.
Show empty derived lists separately from unavailable router evidence.
Report direct identifiers absent from the derived list without changing either list.
Reject the report if either reply fails validation. Do not treat these observations as a complete configuration or inheritance order.
Other component selections do not request template evidence.

### Organization network comparison

Only the `networks` selection requests both organization inventories.
The `networks` GET command requires `msp_id`, `org_id`, and `site_id`.
Check the site before each page and after the last page. Reject a proxy error or inconsistent pagination.
Return `ok`, `complete` (false), `org_id`, `site_id`, supported `rows`, and `blocked` IDs.
Limit a report to 200 records and 60,000 ASCII bytes per organization. Do not truncate either inventory.
Each row includes the ID, name, and any explicit VLAN, IPv4 and IPv6 prefixes, and `routed_for_networks`.
Reject foreign scopes, repeated IDs, and ambiguous names. Do not return unsupported settings or credentials.
List exact routing references and unresolved names. Compare normalized names, VLANs, and overlapping prefixes before translation.
An organization network does not prove a site assignment. A comparison never permits a write.
For each selection without an inventory reader, identify the unavailable settings.

### Discovered address preview

The optional `fabric_plan` command has the same scope as `fabric`. Require paging evidence for both sites.
Add an `options` object keyed by each listed topology ID. Reject missing, unsupported, or foreign options.
Add `dependencies` with the same topology keys. Never return switch addresses or raw topology records.
When a member reports `pods`, preserve each unique integer from 1 through 255 in order.
When a member reports addresses, include `placement` with a fingerprint and only the reported `router` and `downlinks` fields.
Each position holds a host offset and optional mask, or `unmapped`. Reject invalid and out-of-range positions.
Never pair address positions with peer positions. No placement field grants permission to change a switch.
For `fabric_interfaces`, include `interface_sources` for exactly the selected switches.
Use ordered source labels `device`, `member`, and `topology`. An empty list means that no interface map was reported.
Bind the labels to the comparison. Reject conflicting maps, duplicate normalized keys, and overrides without a member.
Use the verified `interfaces` and `router_plan` records to derive additional network references. Do not accept a caller-supplied list of network names.
The worker must reconstruct the same network set before profile creation. A missing or incompatible record blocks the decision.
The private `router_plan` contains the only accepted device BGP and policy references. Never join policies by name across routers.

`build_review` accepts the MSP, both site scopes, a lab name, pools, protected prefixes, and two ordered switch ID lists.
Compare direct routed and aggregate roles by pair. Return only the status for each lab ID. Reject missing, extra, or invalid results.
The status does not cover inherited assignments or cabling. A difference does not prevent a comparison without storage.
Compare each source member and topology override separately with the direct lab roles. Require both statuses for each lab ID.
If either device or a source port override changes after review, refuse generation. Never submit port data.
Only a single-use `build-` reference and exact `CONFIRM` can authorize generation. The worker sets `overwrite` to Boolean false.
Do not submit member observations, assignments, template settings, tenant networks, or ports. The operator must see this limit before approval.
Use `generated` or `different` only after a fresh lab check. Unverified responses and changed inventories leave the reservation uncertain.
The review uses lab device IDs instead of MACs. Preserve missing, empty, and populated `pod_names` separately.
For `different`, report the first difference as `routing settings`, `pod names`, `membership`, or `addresses`.
The saved result contains only the status. It cannot authorize a new request.

The read-only topology report uses a different member format from `build_review`.
For each member, return `device`, `role`, `pod`, `evpn_id`, and `peers`. Use null for an unmatched device.
Use three peer lists in this order: uplinks, downlinks, ESI-LAG. Preserve null and empty lists separately.
Use one-based member numbers within the same topology. Reject self links, repeated peers in a list, and unresolved peers.
Verify the device IDs, roles, topology assignments, and unmatched count against the separate role inventory.
Include the projection in the source fingerprint. Do not treat the report as proof of physical connections.
For both network reports, include explicit network gateways to preserve host offsets.
The operator supplies one lab pool and at least one protected prefix per source address family.
Separate IPv4 and IPv6 pools with a comma. Reject a missing, repeated, or unused pool family.
An observed address cannot replace an operator protection. Never return a partial map when one family fails.
Require Fabric topology and Networks together for a discovered fabric preview.
Each selected switch must have one known role on the same topology. Require at least one selected switch.
Reject blocked inventory records, unresolved reachable references, duplicate source ranges, and mixed address families.
Retain explicit routing references. Do not copy unrelated organization networks. Do not infer site use from a name alone.
Show the translated address fields, not an executable plan. The session gains no approval or reservation.

For a pool request only, read `template_prefixes` for the selected lab MSP, organization, and site.
Require a current direct assignment check before the derived list, before each detail, and after the last read.
Require any direct ID in the derived list. Verify at most five records per family and reject conflicting settings.
Discard both lists if any assignment changes. Include explicit gateway router IDs as host prefixes.
Return only `ok`, `complete: false`, `org_id`, `site_id`, and distinct canonical `prefixes`.
Reject a missing or invalid reply. Never interpret failed discovery as an empty list.
Read access suffices for a preview. Staging still requires the selected MSP administrator grant.

### Selected gateway routing

`router_plan` accepts `msp_id`, `org_id`, `site_id`, `first`, and `second`. The last two fields must identify different gateways.
Validate every device page and repeat the site access check before the reply.
Return the two selected IDs, models, and explicit `router_id`, `bgp_config`, and `routing_policies` settings.
Keep supported static route tables. If `ip_configs` exists, include its checked settings and only the referenced device network names and subnets.
Require an exact match with the translated fabric subnet for each name. Reject a different mask even within a larger mapped subnet.
Include this projection in the source fingerprint. Never submit device settings with a template.
Bind the response to the organization and site. Reject duplicate router IDs, changed models, and unsupported nested fields.
Check each policy reference on the same router. Check network references against the reachable fabric networks.
Translate each router and peer address and each policy prefix with the fabric map. Keep the result separate from template creation.

## Gateway application dependencies

For a gateway rule with only `servicepolicy_id`, require one complete organization policy page and one resolved site list.
Check ownership, unique identifiers, unique normalized names, exact spelling, and complete definitions. Reject overrides and nested links.
Expand the source rule in place for comparison. Return ordered linked names without either policy ID.
During a policy review, require the same rule in the lab with a different ID. Keep inline rules in place.
Repeat all policy checks before submission and after creation. A late change gives an unknown result.
Use only the lab ID in the link. Compare the actual submitted settings during verification and recovery.
Never create an organization policy or attach a dependent template.

Include `services` in each template plan reply. Use an empty list for a template without service references.
Only a gateway template with service policies requires an organization service read.
Use `listOrgServices` for the verified source organization. Require one complete page of at most 1000 entries.
Validate each owner and identifier. Reject duplicate identifiers and ambiguous names.
Keep only exact referenced names in first-use order. Remove server identifiers and timestamps.
Require exactly the referenced services on both sides of the private channel.
Resolve each tenant against one gateway network name or one explicit tenant on a local network.
Keep service policies in the comparison except for `policy_review` with `1,4,5,7` or `policy_pair_review` with `1,3,4,5,7`.
Require the selected gateway IDs, source evidence, and the fingerprint of all translated service definitions in reference order.
Check each selected ID against the current source gateway inventory before review and before submission.
Require one exact organization and derived record per name in each scope. Reject changed IDs, incomplete pages, and different settings.
Repeat these checks before the one template submission and after the independent detail read. A late mismatch leaves the result unknown.
Show the translated service definitions before `CONFIRM`. Never submit these definitions or attach the template.
Verify each tenant address in the gateway template before and after creation.
Keep a missing custom service `specs` list absent. If present, preserve the ordered list and each explicit port string.
Compare ordered `app_subcategories` only on category services. Never put these definitions in a gateway request body.
Preserve explicit limits, measurement flags, TCP state settings, and failover choices in the service comparison.
If any value changes or disappears, reject the pending submission. If discovery fails after submission, report an unknown result.
Preserve explicit Boolean `local_routing` and `appqoe.enabled` in each inline rule. Reject missing or additional keys inside `appqoe`.
Reject a change to a rule or service before its submission. A later difference makes the result unknown.
Treat a different protocol, port, or list order as a different lab service. Never display the lab definition.
Keep device tenants separate from template tenants. Require a static interface of the matching family on the same source network.
Compare the tenant maps again before each gateway profile submission and during the independent lab read.
Include validated `tenants` in the private network comparison. Show translated source matches only for reachable networks.
The lab parent prefix protects every validated tenant match. Never add a tenant to a switch profile.
Keep application and category names unchanged. Translate custom subnets only within the existing source map.
Reject unresolved groups, implicit actions, and unsupported fields. Never submit a dependent template from this preview.

`service_check` accepts a lab scope and `matches`, an ordered list of one to 256 unique name and SHA-256 pairs.
Use canonical sorted JSON for each translated service. Reject normalized duplicate names, invalid fingerprints, and excess data before the first GET.
The reply binds the scope and exact ordered pairs to one status per service.
`missing` means no normalized name exists. `ambiguous` means a spelling difference or multiple matches.
`matching` requires identical settings. All other settings give `different`.
The worker never returns lab settings. A missing or invalid observation cannot establish a match or permit a change.

For an explicit application policy comparison with both templates, keep the complete signed comparison and address map.
Require a selected switch and gateway, a standalone gateway template, and a complete service report.
When all organization service matches agree, offer the policy pair. Check the derived records before a decision.
Use one switch request with selected `members`, `gateways`, and `service_digest`. Reject a second scope, site, or profile.
Verify both inventories before the first submission. Recheck service identities before and after gateway creation.
If the derived check fails, cancel the pair without converting the approval to a switch decision.
When lab service matches remain unresolved, offer a separate review for the independent switch.
Repeat the comparison before review. Reject changes to either template, the service report, or the original choices.
Display the blocked gateway before the switch decision. Require exact `CONFIRM` for the single switch action.
For the switch alone, do not submit services, policies, or the gateway. Do not convert a paired review to a switch review.

### Site and profile decision

`site_profiles_review` accepts the combined profile inputs, not a site ID for creation or any settings body.
`campus-N-` binds three to seven profiles and three additional actions. Show both translated templates without the private site directory.
Return `statuses` for profiles and `switch`, `gateway`, and `site` for the remaining actions.
After an uncertain result or a failed check, mark all later actions as skipped.
After a definite profile rejection, continue with independent actions. If either template fails, skip the new site.

### Combined device profiles

The `profile_review` request carries both `switches` and `router_plan` in the source evidence.
The ordered switch identifiers must match `members`. Neither gateway can be a switch member.
The reference starts with `combined-N-`. The total count `N` ranges from three through seven.
The `statuses` array lists the switches in selection order, then both gateways in router order.
Never use a switch-only or gateway-only reference for a combined approval.
Each numbered name supports `profile-result` after a restart.

### Switch interface profiles

For `profile_review`, require the exact ordered `members` in the switch evidence and no router evidence.
Accept one to five switches with nonempty static interface maps. Use `switches-N-` before the random reference, where N is the count.
Use the base name and the suffixes `-1` through `-N`. Review each body before exact `CONFIRM`.
Return an ordered `statuses` array. Reject missing or extra results and any action after an unknown, blocked, or skipped result.
One definite rejection permits the next independent action. Require a new decision after a stopped run.

### Device map

`map` accepts 1 to 200 comma-separated `source:lab` pairs. Numbers start at 1 in each displayed inventory.
Use only switches and gateways. Reject duplicate numbers on either side and unknown or different models.
For switches, require one complete source topology. Reject lab members and unresolved lab membership.
Translate peer numbers to lab device IDs. Keep an omitted list distinct from an empty list.
Do not accept component choices, settings, or creation fields with this request. Do not send a creation command.

`fabric_targets` requires the MSP, lab organization, lab site, and a nonempty list of distinct switch IDs.
The worker checks the site list with page metadata and reads the organization topologies separately.
Reject a selected switch without a unique MAC or with an organization membership.
Return the site roles, the lab organization ID, and the exact selected IDs in order. Do not return MAC addresses.
Reject any unmatched site member. Do not count unrelated organization members as missing site devices.
The interfaces compare both ordered device lists again before they release the report.

### Gateway profiles

`profile_review` accepts the scope, base name, topology, selected switch IDs, and allocation with source evidence.
It accepts no device settings. Each switch must have a verified role in the selected topology.
Send the switch IDs as a nonempty array. These IDs do not request switch interface settings.
Check one complete page of at most 1,000 profiles for each type: AP, switch, and gateway.
The gateway page must have space for both new profiles.
Return both bodies and the address map with a `profiles-` reference. Consume it on the first decision.
Only `CONFIRM` permits `createOrgDeviceProfile`. Verify both the returned record and the independent detail.
Check the first verified profile again before the second submission. Reject a settings change even if the name and ID match.
If evidence changes during verification, keep the result unknown. Skip the next submission.
Check each saved result by its complete profile name. A lookup never submits a request.

### New lab site

`site_review` uses the switch request and returns both template bodies with a distinct `site-` reference.
After a comparison, `selected_site_review` requires an eligible pair and the original signed evidence.
The CLI accepts `new-site` instead of a template name and then requests the shared name.
The site decision requires a new confirmation. A comparison never authorizes a submission.
Only this reference authorizes the dependent site after exact `CONFIRM`. Never accept template identifiers from either client.
The worker sends `name`, `networktemplate_id`, and `gatewaytemplate_id` to `createOrgSite` once.
The reply reports switch, gateway, and site outcomes separately. A site result lookup uses the original scope and name.
If verification fails after submission, retain the unknown reservation. Never retry or change the selected site.

### Routing policy terms

Require one to 128 ordered, named terms for each switch policy. Reject ambiguous names.
Only switches accept `evpn`. Only gateways accept `aggregate`, network matches, `next_policy`, and `next_term`.
Keep explicit decisions and missing fields distinct. Preserve literal AS paths, communities, local preference, and repeated AS numbers.
Compare all term fields before submission and after creation. Never infer session health from stored configuration.

### Automatic switch source prefixes

Only `campus_switch` review accepts `auto` in `allocation.sources`. Keep the original request in the review.
Use explicit `subnet` and `subnet6` values from the verified source switch networks. Do not infer a range from a host.
Reject empty, duplicate, overlapping, mixed-family, or excessive lists. Retain the 32-prefix limit.
The client repeats the allocation and reverses the proposed body. Require the resulting source blocks to match the displayed list.
Repeat source discovery before the single submission. A changed mapping or template invalidates the approval.

### DNS and NTP in templates

Accept up to 256 strings in each of `dns_servers`, `ntp_servers`, and `dns_suffix`.
Require canonical unscoped server addresses and a unique mapping for each address. Do not infer a source subnet.
Preserve ordered ASCII search domains, empty lists, and omitted fields.
Only gateway templates can contain `dnsOverride` and `ntpOverride`. Require Booleans.
Include each inherited lab server as a host exclusion and compare the entire template before and after creation.

### Switch VRF loopback ranges

Require a specific canonical range of the documented family. Preserve its prefix length and instance.
Reject a range that overlaps another pool or a reported endpoint subnet, even across the paired templates.
Apply the combined limits of 32 source prefixes and 128 protected prefixes. Verify translated fields before and after creation.

### Switch VRF aggregate routes

Accept up to 256 specific canonical prefixes per family. Each destination must fit one reviewed address mapping.
Reject a default aggregate, an unknown attribute, a numeric Boolean substitute, or an invalid family.
Retain explicit null metrics and preferences. Do not supply omitted defaults.
Exclude aggregate destinations in inherited lab templates and lab switches, including switch VRFs.
Protect nested lab switch static routes and reported VRF loopback subnets as well.

### Organization EVPN exclusions

The `fabric_prefixes` command uses the selected MSP, lab organization, and site. It returns the site prefix envelope for both scopes.
Include one host prefix for each explicit router ID and bare downlink address. For a downlink with a mask, protect the entire subnet.
Do not return the association between a member and its addresses.
Require one complete page with a verified total and at most five unique organization topologies.
Reject site entries in the organization list, missing scope flags on list records, other owners, continuations, and unsupported options.
Verify access before each GET and after the last GET. During creation checks, require administrator access each time.
Protect reported ranges and possible defaults. A change outside the pool also invalidates the private review.

### Template routing instances

Accept only an explicit Boolean `enabled` in `vrf_config` when present.
Accept up to 256 entries in `vrf_instances`. Require unique, unambiguous names and nonempty local membership in each entry.
A switch key must name a member network. A gateway key names the instance.
Reject repeated network assignments. Preserve the enablement value without inferring a default.
Translate switch static routes with the same map as the template. Preserve default selectors and translate their next hops.
Include membership and route settings in the source and lab checks and the final detail comparison.

### Selected switch interfaces

`fabric_interfaces` requires the three site scope fields and `switches`, an array of 1 to 200 distinct canonical switch IDs.
Use the same site device pages and EVPN checks as `fabric_plan`. Add `interfaces` only to this response.
Require an entry for every requested switch and no other device. A null entry means that Mist omitted the map.
An empty list means that Mist reported an empty map. Each item contains `name`, `vlan_id`, and `settings`.
Require `subnet` for `ip` and `subnet6` for `ip6`. Reject an extra or missing subnet.
Check each static family against the local network. Preserve mask presence and optional Boolean `evpn_anycast`.
Do not return other network fields or credentials. A rejected projection cannot yield a partial comparison.
Only the source comparison requests these fields. Repeat the same selection before each template creation.

### Template refusal

The worker can return `{"ok":false,"reason":"source_switch_profiles"}` instead of a review or a selected source template.
Only an exact Boolean failure with one known reason can select a local message.
The source codes are `source_commands`, `source_matching`, `source_switch_profiles`, `source_switch_fields`, and `source_gateway_fields`.
The worker also returns `source_switch_loopbacks` for invalid switch VRF pools or overlaps within the source template.
Only a creation review can return `destination_switch_name` or `destination_gateway_name`.
Require the requested family. A pair permits both families. A selected comparison never proves a destination conflict.
Identify the source template family, unsupported command or matching fields, invalid port profiles, or a destination name conflict.
Do not return untrusted field names, settings, exception text, partial reviews, or approval references.
An access failure or an invalid reply cannot establish a conflict. An apply reply never uses these messages.

### Gateway DHCP relay

For `dhcpd_config`, require Boolean `enabled` and 1 to 256 named local networks.
Reject wildcard selectors, duplicate normalized names, and aliases of the global `enabled` flag.
Require explicit `type` and `type6`. Allow `relay` and `none` only.
Each network needs at least one relay family and a local subnet for that family.
Require 1 to 32 distinct canonical addresses in `servers` for IPv4 relay or `serversv6` for IPv6 relay.
Reject a server list for a disabled family. Allow a Boolean `server_id_override` only for IPv4 relay.
Keep the global flag, server order, and explicit override. Never supply a missing override.
Reject local service, unknown fields, custom options, and fixed bindings even when the global flag is false.
Protect every reported gateway relay host in the lab. Never infer a source subnet from a server.

### Switch DHCP snooping

Reject a switch network with `isolation` other than false or absent. Reject `isolation_vlan_id` until the planner can verify the uplink.

Only a switch template can contain `dhcp_snooping`. Require Boolean `enabled` and literal `all_networks: false`.
Require 1 to 256 distinct names in `networks`. Each name must match one local network and one distinct VLAN.
Preserve the list order. Preserve each optional Boolean `enable_arp_spoof_check` and `enable_ip_source_guard` without adding defaults.
Reject unknown fields, ambiguous names, and unresolved references, even when `enabled` is false.
Do not assign ports or copy DHCP bindings.

### Switch port profiles

Only a switch template can contain `port_usages`. Preserve an empty map separately from an absent map.
Accept up to 256 named profiles. Reject ambiguous names, duplicate VLAN IDs, system profiles, and external network references.
Access mode requires `port_network` and permits an explicit `voip_network`. Trunk mode requires an ordered, nonempty `networks` list.
Allow an explicit trunk native network. Reject implicit membership through `all_networks: true`.
Preserve supported Boolean settings without adding defaults. Reject unknown fields, dynamic rules, authentication, and EVPN topology IDs.
One invalid profile blocks the whole template. The worker creates no port assignments.

### Standalone gateway template review

The private review and result commands require `family` equal to `switch` or `gateway`.
The decision still takes only a reference and an answer. Only the original worker can choose the submission endpoint.
For `gateway`, apply the shared source rules to `gatewaytemplate_id`. Do not use `routertemplate_id`.
Require explicit `standalone` type. Reject external service references, missing network or policy definitions, unresolved addresses, and unsupported settings.
Allow `ip_configs` only for explicit local template networks. Accept static IPv4, static IPv6, or both on one interface.
Require an explicit type, address, and mask for each family. Accept secondary addresses only with an IPv4 primary.
For each router, retain one local network record per interface. Include only the subnets with verified primary hosts.
Reject ambiguous network names, different masks, missing subnets, duplicate addresses, and unsupported settings.
Keep up to 256 distinct `secondary_ips` entries per interface in source order. Require canonical IPv4 host and prefix notation.
Map each distinct additional subnet once. Reject missing mappings, conflicting masks, and partial overlaps.
Do not assign the same subnet to two different interfaces on one gateway.
Verify the same named subnet during reverse translation. The submitted body must match the independent detail response.
Read the destination gateway and switch assignments and their derived addresses. Protect explicit gateway router IDs as individual hosts.
The last GET lists the target family. Require a complete page, a free name, and unchanged evidence.
After `CONFIRM`, submit once. Check the new ID, owner, inventory, site assignments, and exact settings.
The CLI uses `gateway` and `gateway-result`. The browser uses separate gateway review and result buttons.

### Paired template review

`pair_review` accepts the switch request. The worker derives the standalone gateway request by changing only the family.
The worker returns both checked bodies with one `pair-` reference. Both clients validate each body and the shared map.
`apply` and `cancel` accept the same decision fields as a single review. The worker never accepts a replacement list.
`apply` returns a status for each family. A missing or inconsistent reply requires inspection of both results.
`auto` combines explicit subnets from both templates. It shares exact matches across templates only.
Reject duplicate claims within a template and partial overlaps. Verify the combined list from both reversed bodies.
An unknown switch result stops the pair. A definite rejection permits the independently verified gateway.

### Recovery after confirmation

Record nothing for a cancellation, an incorrect answer, or a stale reference.
Record both actions before any submission. A storage failure must stop submission.
Allow `skipped` only for a saved gateway result or the second action in a stopped pair.
If the worker cannot start the gateway action, keep `skipped` even after a verified switch creation.
If the independent reservation read fails, report `unknown` without a submission. Keep the name reserved.
For an uncertain action, the result lookup can report a matching template, a different template, or no matching name.
Require fresh administrator access and complete destination evidence. An unavailable observation leaves the result unknown.
Do not store raw settings. Do not retry, release the reservation, or claim a successful creation from a name or settings match.

### Selected template preview

The read commands `switch_plan` and `gateway_plan` require the selected MSP, organization, and site.
Each reply includes `complete: false`, both owner IDs, the verified template ID, its collection, and supported settings.
The worker checks access before each derived or detail request and after the last response.
The client verifies the direct and derived IDs. Both interfaces show one translated document without a decision reference.

### Review from a comparison

`selected_review` accepts the original selections, pool, protections, inventory proof, comparison proof, and a new lab name.
The portal binds the comparison proof to the login, scope, refreshed inventories, choices, and complete comparison.
Neither client accepts a replacement family, address map, template body, or approval in this step.
The existing review command receives the ordered source ranges and original pool inputs.
The allocation also carries `evidence`. Direct template requests use `null`.
Selected requests carry fingerprints for `devices`, `networks`, and `fabric_plan`.
For `router_plan`, include the two distinct source IDs and the fingerprint of the ordered reply. Otherwise use `null`.
The worker constructs each GET from the authenticated scope. It accepts no path or replacement settings.
Reject a device page with a proxy error, an unexpected continuation on the last page, or a conflicting organization ID.
Repeat the reads before review and before each submission. Reject changed or unavailable evidence before reserving a name.
Keep the last GET for the destination name check. Never include these fingerprints in operator output or saved results.
Only the template bodies can enter the decision. Devices, organization networks, and the EVPN topology remain read-only.
Never create a service, attach a device, or modify an existing template in this workflow.

## Static routes in the selected settings

`extra_routes` accepts IPv4 and `extra_routes6` accepts IPv6. Each field holds at most 256 explicit destination prefixes.
Each value must contain only `via` with one canonical next hop of the same family.
Keep a default destination unchanged. Map each other destination and each next hop through the existing allocation.
Reject names, variables, unmapped addresses, collisions, and unsupported route options. Never remove an unsupported field to permit creation.
The private worker checks both device route maps before release. A device route change invalidates the original selected review.

## Pending requests

Show the request before the operator waits. Do not report creation until verification succeeds.
Only the apply button with exact `CONFIRM` shows a pending creation check. All other review decisions cancel.
Keep the named button in the first request. Block further submissions from the page while the request is pending.
Remove pending details when the login expires. Never reactivate a submitted decision from browser history.
After an interruption, read the saved result for each family. Do not repeat the submission.
