# Data Model: Campus Fabric Clone

## Selection

`Selection.operator` identifies the authenticated operator. `Selection.source` and `Selection.destination` hold distinct organization and site identifiers. `Selection.components`, `Selection.devices`, and `Selection.device_types` record explicit choices. At least one device identifier or supported device type is required. When the operator selects both, the selected devices are the union of the explicit devices and the devices of the selected types. The system must show the resolved device list before confirmation.

The disconnected CLI selection records requested component categories after device selection.
Those requests do not prove component support, dependency coverage, or write authorization.
Cancellation discards the scope, devices, and component requests from the final outcome.
The component and device selectors now use the `cli.requests` package.
This move changes their logger names and the `__module__` values of their classes.

The site template reference projection validates the site and organization identifiers.
It records the gateway, network, router, and site template fields separately.
It distinguishes a missing field from an explicit null and a template identifier.
It does not resolve inherited settings, prove completeness, or authorize a write.
Its default representation omits identifiers. Direct access and serialization expose them.

The service policy reference projection accepts one policy and its organization scope.
It requires the response to include matching policy and organization identifiers.
The caller must verify the HTTP status before it supplies a policy record.
It preserves the order of service, tenant, and path preference references.
It distinguishes missing fields, explicit nulls, and present values.
The projection limits each reference list to 256 values and each value to 1024 characters.
It rejects empty, whitespace-only, and nonprintable reference values.
It does not identify a service name as a service or a group.
It does not resolve references, collect policy configuration, prove completeness, or permit writes.
Its default representation omits identifiers and reference values.
The inventory resource package now holds the network reader and the service policy projection.
The network reader move changes its logger name and its classes' `__module__` values.
The previous network reader module path is no longer available.

## Evidence

`Evidence.scope` identifies the observed organization and site. `Evidence.observed_at` records UTC time. `Evidence.complete` is true only after every required page and dependency is read. `Evidence.fingerprint` binds normalized evidence to the plan.

The current evidence record permits incomplete records only. It stores a digest, not raw content.
The record does not prove inventory completeness or authorize a write.
The digest covers caller-supplied bytes. Treat the digest as sensitive configuration.
The default representation omits the fingerprint. Direct access and serialization still expose it.

## AddressMapping

`AddressMapping.source` and `AddressMapping.destination` identify validated networks or addresses. `AddressMapping.collision_domain` identifies the relevant routing scope. `AddressMapping.provenance` identifies the approved pool and exclusions.

The current record accepts canonical CIDR text, including `/32` and `/128` for host addresses.
It preserves the address family and prefix length and rejects a destination outside the supplied
pool or overlapping a supplied exclusion. Its provenance contains a pool, an explicit exclusion
tuple, and an evidence reference. These are caller-supplied values, not proof of approval,
complete inventory, freshness, or permission to write. A reviewed prefix-length change is not
supported by this record.

The existing address overlap validator can reject proposed destinations in one collision domain
and address family. The caller must supply the full proposed batch. This check does not verify
protected inventory, freshness, complete dependency coverage, or write authorization.
The mapping planner excludes the source prefix when it overlaps the destination pool.
This computed exclusion does not prove that the destination inventory is complete.
The batch planner accepts up to 1000 requests with one pool, collision domain, and inventory.
One operator review can combine an IPv4 batch and an IPv6 batch in the same routing domain.
`LabPools` holds canonical pools and manual protections. Each batch receives only its own family.
The review preserves the input prefix order and host order. Both batches share the limits of the operator form.
It excludes all batch sources and each earlier destination before it plans the next mapping.
It rejects overlapping sources and returns no partial batch when allocation fails.
It uses request order and can report exhaustion when a different order might fit.
The batch does not verify its inventory or authorize a destination write.
Address planning and translation records do not include configuration values in their default
representations. Direct field access and serialization still expose those values.

The terminal and portal use `LabPreview` for operator-supplied addresses in a single lab routing domain.
The result contains ordered prefix pairs and optional host pairs. Its default representation omits both.
The preview does not bind these values to a site, verified inventory, or a reviewed plan.

## Plan

`Plan.selection`, `Plan.evidence`, `Plan.mappings`, and `Plan.actions` form one immutable reviewed plan. `Plan.fingerprint` identifies the exact reviewed content. A change to any input invalidates confirmation.

The draft plan record stores four normalized JSON byte documents and a fingerprint.
The selection is an object. Evidence, mappings, and actions are arrays of objects.
The record rejects duplicate keys, malformed JSON, fractional or non-finite numbers, and invalid document shapes.
The record does not validate the contents, evidence completeness, identity, or permissions.
The record does not screen for secrets. Do not put credentials or secret values in its documents.
It cannot authorize a review or a write. The default representation omits the documents and fingerprint.
Direct field access and serialization still expose this sensitive data.

The EVPN options preview preserves virtual-switch network references from the local Mist schema.
The schema describes these instances for EX9200 switches only. The preview does not verify the
device model or resolve network references. It rejects duplicate network names and unsupported
fields. The preview remains incomplete and cannot authorize a destination write.

The topology detail reader projects supported EVPN options into immutable JSON bytes.
`MemberLinks` holds the inventory ID or null, the role, the optional pod and EVPN ID, and three ordered peer lists.
`FabricDependencies` binds each member list to one topology. Numbers refer to positions in that list, not persistent switch IDs.
The projection identifies relationships, not the physical identity of an unmatched member.
The projection reports `absent`, `unsupported`, or `available`.
An absent field is not an empty configuration. Unsupported fields are not copied.
The projection does not prove that the topology or its dependencies are complete.
It does not authorize a destination write. Its default representation omits the options.
Direct field access and serialization still expose the options.

The switch BGP preview accepts a subset of the documented switch BGP settings. It translates
neighbor addresses and retains explicit AS numbers, BFD intervals, timers, policy names, and network
names. It rejects authentication keys, template variables, and unknown fields. It does not resolve
policy or network references. The caller must validate the complete destination inventory and each
address mapping. The preview is incomplete and does not authorize a write. Its default
representation omits configuration. Direct field access and serialization still expose it.

The gateway BGP preview accepts a subset of the documented gateway BGP settings for `via=lan`.
It translates neighbor addresses and retains explicit BFD settings, AS numbers, timers, and policy
names. It rejects authentication keys, unresolved variables, and unknown fields. It rejects network
entries that contain IP addresses or prefixes because it does not translate those entries.
The preview does not resolve references, prove destination safety, or authorize a write.
Its default representation omits configuration. Direct access and serialization still expose it.

The gateway routing policy preview accepts ordered terms with explicit prefix, network name,
protocol, and decision fields. It translates canonical prefixes and preserves repeated references.
It rejects prefix ranges, overlapping distinct source prefixes, unsupported fields, and conflicting
translated prefixes. It does not resolve network names or verify the destination inventory.
The optional gateway pair uses the same policy preview in the CLI and portal.
It requires each referenced policy in the supplied `policies` object.
It maps both `gateways` keys, their peers, and the policy subnets with the same prefix allocation.
The optional `fabric` object contains `options` and `networks`. At least one must contain data.
The shared preview resolves network names in virtual switches, routed networks, gateways, and policy terms against the supplied records.
The same allocation translates the underlay, loopback, router ID, network subnets, and network gateways.
The optional `templates` object keeps switch network maps and gateway network lists separate.
It resolves BGP and neighbor references against each template's own `routing_policies`.
It translates IPv4 or IPv6 custom service subnets and preserves named applications and categories.
Each ordered gateway service rule requires an explicit action, supplied services, and local network tenants.
The optional network `tenants` map binds each unique name to an ordered `addresses` list.
Keep an empty map distinct from an absent map. Allow up to 256 tenant names and 256 matches per template.
Keep each host or subnet inside the explicit parent subnet of the same family.
Each custom service can include one to 256 `specs` entries with an explicit `protocol`.
Only TCP and UDP accept `port_range`. Accept up to 256 disjoint decimal ports or inclusive ranges per entry.
Each router record can include `tenants` on its static interface networks. The router fingerprint includes match order and explicit empty maps.
Each organization network snapshot stores immutable tenant names and ordered matches. A new projection returns independent lists.

The policy request binds a selected gateway to the fingerprint of its ordered translated service definitions.
The private snapshot stores the source and lab service IDs in reference order.
An entry with only `service_policy.servicepolicy_id` represents an organization link without overrides.
The review contains the expanded rules and ordered linked names. The private snapshot binds both policy identities and their canonical definitions.
The request contains the verified lab link instead of the expanded rule. Inline rules retain their original positions.
`PolicyPairRequest.members` contains at least one selected source switch ID. Both selections together permit at most 200 distinct IDs.
`PolicyPairRequest.gateways` contains the distinct selected source gateway IDs. Both lists must match the source inventory by type.
`PolicyPairRequest.service_digest` binds the translated definitions in first-reference order. The gateway inherits the same scope and allocation.
For an assigned gateway, `AssignedTemplate.services` holds canonical JSON records in first-reference order.
Only a category service can include `service.app_subcategories`. Require one to 256 distinct literal names in source order.
The optional `service.client_limit_down`, `service.client_limit_up`, `service.service_limit_down`, and `service.service_limit_up` require integers from 0 through 107374182.
Zero means unlimited. The optional `service.sle_enabled` and `service.ssr_relaxed_tcp_state_enforcement` require Boolean values.
If present, `service.failover_policy` must equal `none`, `revertible`, or `non_revertible`. Do not insert default values.
The optional `service_policy.local_routing` requires a Boolean. An explicit `appqoe` requires exactly the Boolean `service_policy_appqoe.enabled`.
Do not infer either value from an absent field.
`ServiceDependencies` checks the same list in the private worker and in the client.
The service list contains no server IDs or timestamps. The preview does not authorize service creation.
`ServiceMatches` binds each proposed service name to its translated settings fingerprint.
`LabServices` checks every returned name, fingerprint, and status in order before either interface displays the results.
The worker removes only server IDs and timestamps from lab definitions. Other fields affect the comparison.

`RouterPair` contains two validated device projections in selection order.
`RouterInterfaces` limits network evidence to the name and subnet for each explicit static interface.
The worker sorts these network records by name. An omitted interface map differs from an empty map.
`StaticRoutes` holds immutable pairs of canonical destinations and next hops for each present address family.
An absent map differs from an empty map. The review checks both versions without retaining raw device settings in history.
`DeviceRouting` verifies both models, both device IDs, and the site and organization before translation.
The translated rows retain separate session and policy names for each device. No device setting enters `SwitchRequest`.
The preview rejects unsupported commands, unresolved variables, service groups, and source resource identifiers.
It cannot determine template inheritance, shared resource usage, or compatibility with a destination device.
It rejects duplicate JSON keys, unsupported fields, and any address outside the supplied source prefixes.
It is incomplete and does not authorize a write.
Its default representation omits configuration. Direct access and serialization still expose it.

The network preview accepts a name, a numeric VLAN, and explicit IPv4 and IPv6 subnet and gateway
fields. It also preserves explicit `isolation` and `disallow_mist_services` Boolean fields.
It preserves a bounded `routed_for_networks` list of network names without resolving those names.
It rejects addresses, prefixes, and unresolved variables in that list.
It preserves `internal_access.enabled` and the `internet_access` Boolean settings without defaults.
It rejects NAT rules and does not resolve service policy dependencies.
It preserves each gateway offset in a disjoint translated subnet. It rejects unresolved
variables and all other fields. It does not check network dependencies, protected addresses,
destination conflicts, or permissions. Its output is incomplete and does not authorize a write.
Its default representation omits configuration. Direct access and serialization still expose it.

The network source projection validates the network and organization UUIDs and the supplied
timestamps. It removes only `id`, `org_id`, `created_time`, and `modified_time` from the preview
fields. It rejects unsupported fields and validator output that changes a field or its type.
The projection freezes the network references and access settings.
It returns fresh lists and objects for each configuration.
Its immutable field tuple does not prove inventory completeness or authorize a write.
Its default representation omits configuration. Direct access and serialization still expose it.

The separate network dependency preview starts with the supplied EVPN virtual-switch network names.
The selected device workflow adds an immutable list of explicit interface network names and secondary router prefixes.
Multiple devices can reference the same network. Each named network still requires an organization record.
Include the names in `bgp_config` network lists and `matching.network` lists from both gateway policy dictionaries.
The build record binds source order, mapped lab members, translated infrastructure, and private inventory evidence.
The build journal retains the hashed lab site and operator scope, the status, and the UTC time. Only an uncertain result reserves the site.
It follows the supplied `routed_for_networks` references, reports missing names, and preserves cyclic links.
It accepts at most 10,000 root references, network records, and network links in each category.
It rejects unsupported fields, invalid names, and duplicate records or links.
The caller supplies the records. The preview does not read Mist or prove inventory completeness.
It does not prove the meaning of the links, destination safety, or write authorization.
Its default representation omits the names. Direct access and serialization still expose them.

The network inventory reader requires consistent page headers and an SDK continuation marker.
It reads bounded pages through injected functions and does not follow the continuation URL.
It returns supported projections and the identifiers of records that the projector rejects.
Each supported projection supplies a fresh configuration for the network preview.
A malformed identity, an inconsistent page, or a read failure rejects the full result.
The local network response contract does not document these headers. The composition uses the
SDK network GET with explicit page parameters. It is not connected to the operator worker.
Its result does not prove a consistent snapshot, complete dependencies, or write safety.
The default representation omits network identifiers. Direct access and serialization expose them.

## Switch interface profile

Each action contains a new name, `type: switch`, `networks`, and `other_ip_configs`.
Key both maps by the exact local network name. Retain the VLAN and the translated subnet for each configured static family.
Keep the ordered source IDs outside the submitted body. Use a separate reservation for each name.

## Direct fabric port roles

The optional `device_switch.port_config` contains at most 256 direct selectors for this comparison.
Use literal `ge`, `xe`, or `et` ports with three numeric components. Do not expand ranges or dynamic usage.
Each component has one to three decimal digits. Usage names have 1 to 128 ASCII letters, digits, underscores, periods, or hyphens.
An aggregate requires a nonnegative integer index. Reject Boolean indices, non-Boolean flags, and combined aggregate and routed roles.
Compare routed EVPN usage and explicit aggregates by selector, usage, aggregate index, and ESI-LAG flag.
The `build.port_roles` map requires one status per selected lab ID: `matching`, `different`, `none reported`, `unavailable`, or `unsupported`.
Only two explicit maps without fabric roles give `none reported`. An absent field gives `unavailable`. Unsupported evidence takes priority.

The optional `evpn_topology_switch_config.port_config` uses the same selector and role limits at each origin.
The `build.port_overrides` map requires exactly one entry per selected lab ID. Each entry requires `member` and `topology`.
Use the direct comparison statuses for each origin. An absent source override gives `unavailable`.
Keep a private fingerprint of each supplied map. A changed field invalidates approval even if the status stays the same.

## Inventory device map

`DeviceMap` holds an ordered tuple of source and lab device pairs from a `DeviceSurvey`.
The portal signs the survey, not the choices. Each pair requires the same known model and device type.
Only switch pairs enter the EVPN lookup. Each source member number resolves to one mapped lab switch ID.
The report retains link direction and order. It cannot serve as an approval or an assignment.

## Supplied device pairs

`templates.device_pairs` contains 1 to 256 ordered records when present. Each record has `source`, `destination`, and `template`.
Each device profile has a unique alias in `name`, a `type`, and a `model`.
Switches also require a known EVPN `role` other than `none`. Gateways cannot supply a switch role.
The two profiles must match on type, model, and role. The template name must exist in the corresponding template family.
The comparison does not prove device identity, port compatibility, live assignment, or access to a destination site.

## Approval

`Approval.operator`, `Approval.destination`, and `Approval.plan_fingerprint` bind the authorization to one plan. `Approval.confirmation` must equal `CONFIRM`. Approval is single use.

The rehearsal uses a synthetic `Observation`, not live `Evidence`. It binds the MSP, operator, sites,
selection, observation, mappings, and ordered actions to the plan fingerprint. It rejects overlapping
source and destination blocks in the same routing domain. Each action must follow its prerequisites.
The review checks the observation time before confirmation and again before it consumes the approval.
Only the review that issued the approval can consume it. An invalid attempt ends that review.
The review does not verify a live session or permit a Mist write.

## Private template review

`PendingReview` holds the single-use reference and its review for one login.
The command lock protects both the reference and the private snapshot. A failed replacement removes both.
`TemplateRefusal` carries one fixed reason code. It contains no settings, identifier, or prior approval.
Only a verified intersection of the proposal and a valid inventory produces `TemplateNameConflict`.
An invalid inventory does not prove that the proposed name is in use.

`SwitchRequest` binds one MSP, two different organizations and sites, a new `lab-` name, and the operator's address inputs.
The required `family` selects `switch` or `gateway` for both review and result lookup.
The worker and client use `network_templates` for switch maps and `gateway_templates` for gateway lists.
Only an explicit `standalone` gateway qualifies for creation. The decision cannot change the family or supply settings.
`Allocation.sources` retains `auto` for an automatic review. The worker derives a temporary list for each allocation.
The displayed prefix pairs must reproduce the exact subnets of the reverse translation in automatic allocation order.
The worker reads the assigned source template. It rejects unresolved inheritance and empty settings.
`SwitchReview` contains the request, organization and site names, source template identity, prefix pairs, and exact translated settings.
Its `exclusions` list names the additional destination subnets that overlap the operator pool.
The private command returns one random reference. A decision contains only the reference and the exact operator answer.
The worker consumes the reference once. Cancellation or sign-out removes the pending review.
`Snapshot` also retains the original settings, destination template names and IDs, and all four destination assignment states.
It retains the destination network IDs and their supported settings for comparison, not for the operator report.
The private `templates` tuple records each derived lab switch template ID, name, and canonical settings in response order.
The `gateways` tuple records the corresponding gateway evidence. Each family can contribute up to five templates.
The worker excludes explicit IPv4 and IPv6 subnets and each explicit gateway router ID as a host prefix.
The worker compares the private records even if a change does not affect the selected pool.
`LabEvidence` groups organization networks, both template families, site EVPN details, and the additional exclusions.
Only the private worker compares the complete records, including normalized member addresses.
The operator sees the overlapping prefixes, not the private membership records.
The worker checks up to two pages of 1,000 networks each. The combined exclusion list cannot exceed 128 prefixes.
The assignment distinguishes a missing field from an explicit null and an assigned ID.
The worker compares the full snapshot before submission. Only the same worker can consume the original review within 300 seconds.
The pending review does not survive a restart. The review never authorizes a site or device assignment.

`PairedReview` binds two `SwitchReview` records with identical scopes, labels, lab names, exclusions, and prefix pairs.
The second request changes only the family. The worker requires equal lab evidence and assignment states across the two snapshots.
`Snapshot.peer_prefixes` stores the other template's explicit automatic ranges. Manual reviews use an empty tuple.
The worker checks both originals before the first submission. Each preflight uses the same reviewed ranges from the other template.
One reference consumes both snapshots. The pair has one deadline and separate durable results for each submission.
An unattempted action has no new submission record. A skipped gateway does not replace a previous result.

## Discovered network and address evidence

`NetworkObservation` holds an ID, name, optional VLAN, explicit prefixes, and immutable settings for a comparison.
The settings include reported gateways and routing references. They exclude access rules and server metadata.
`NetworkReport` separates checked observations from blocked IDs. Each organization can supply up to 200 records.
`NetworkIndex` compares normalized names, explicit VLANs, and same-family prefix intersections. Routing names retain their exact spelling.

Only a `fabric_plan` request adds validated options for each listed topology to `FabricReport`.
`FabricSettings` requires the selected switches to share one assigned topology.
`SitePrefixes` binds each template or management prefix report to the verified lab organization and site.
`ManagementIndex` collects distinct subnets from validated device pages. It retains no host settings.
`NamedInterfaces` checks secondary IPv4 prefixes and explicit switch and gateway network interfaces.
`GatewayInterface` binds one network name to one or two static hosts. Each host retains its prefix and explicit mask.
Only an IPv4 primary permits an ordered list of secondary hosts.
An absent list differs from an empty list. The primary address uses the matching translated network.
`SecondaryAddresses` retains each IPv4 host and its own prefix. The allocation uses each distinct subnet once.
`InterfaceRanges` validates static addresses and masks for the supported address families.
`LabEvidence.infrastructure` holds topology details and the full device prefix set, including ranges outside the pool.
The prefix set includes management interfaces, named interfaces, specific static route destinations, and static next hops.
The worker compares this evidence before each creation and during independent verification.

The template report combines switch and gateway prefixes.
The set includes explicit gateway router IDs. A subnet that occurs in both template families contributes one prefix.
`LabTemplates` retains the records for staging. Only distinct prefixes and scope evidence enter the address preview.
`FabricPool` holds the lab pool and operator protections. It uses reachable network settings and explicit EVPN prefixes.
The result is a read-only `LabPreview`. It contains no approval, template reservation, or device assignment.

## Template submission history

The local SQLite record uses the destination organization and case-insensitive template name for each reservation.
Only gateway keys append `gateway` before hashing. Existing switch reservations remain valid after an upgrade.
The owner key includes the operator ID, MSP, source organization, source site, and destination site.
The database stores both keys as fingerprints. It stores no address, credential, template body, or raw identifier from Mist.
Each attempt has a random ID, a UTC time, and a status. The worker commits `unknown` before the POST.
Only a verified creation changes the status to `created`. A definite rejection or expiry before submission permits a new review.
An interruption leaves the name reserved. A new worker can inspect the status after it verifies the original operator and both sites.
Other names remain available. The reservation does not cover a different data directory or an external Mist client.

For each confirmed action, `review_evidence` stores the attempt ID, a settings fingerprint, and a deferred flag.
The worker creates the evidence and blocked attempt rows together. A deferred gateway reports `skipped` until its own checks start.
An active reservation takes precedence over a later blocked attempt. Existing records without evidence retain their original status.
Only a transition from `blocked` to `unknown` can reserve a name. A lookup never releases a reservation.

## Direct lab assignment evidence

`LabAssignments` holds the selected site detail and a private set of site IDs with switch and gateway references.
Field names separate the two families. Missing, null, and present states remain distinct.
The set ignores row order and site names. Neither the review nor the result database contains the set.

## Shared source template evidence

The worker keeps one immutable set of site identifiers and reference states for each source template family.
Each reference is missing, null, or an explicit template identifier. List order and unrelated site labels do not affect equality.
The selected site detail supplies the direct assignment if the list omits the field.
For a derived-only source, both the list and the detail must explicitly report null.
`derived_only` distinguishes this origin from a direct assignment even when another site uses the same template directly.
The signed selection and private approval retain this distinction. The creation body contains no origin fields.
The review contains counts, not the set. The result database retains neither the set nor other site labels.

## Template servers

`GatewayRelays` stores the global enable flag and immutable `RelayNetwork` records.
Each record keeps the exact network name, ordered IPv4 and IPv6 hosts, and the optional IPv4 server identifier override.
Only explicit `none` permits an absent server list. An empty list does not indicate `none`.
The lab device projection returns host routes only. It does not disclose the device relay map.

The management inventory adds site and device server hosts to its immutable set of exclusions.
Order and duplicates do not change a protected set. Preserve the ordered values only for templates that the operator wants to copy.
Keep unrelated site fields and device identifiers outside this evidence.

`TemplateServers` stores immutable ordered values for each supplied list and each gateway override.
Server addresses retain their family and offset. Search suffixes retain their spelling.
The lab uses `/32` or `/128` host exclusions. A server reference does not establish the size of a source network.

## Switch VRF loopback ranges

Each instance retains immutable pairs of field names and canonical address ranges.
An explicit range adds one infrastructure claim. An absent field adds no claim.
The lab inventory protects explicit pools in both device and inherited switch settings.

## Switch aggregate route tables

Each table retains its family, canonical destination prefixes, and immutable pairs of attribute names and values.
An empty table differs from an absent table. A null metric differs from an omitted metric.
Lab device observations release only protected ranges. Device routing never enters a template request.

## Organization EVPN exclusions

The private worker retains immutable organization topology details beside the lab site details in `LabEvidence`.
Each detail identifies its scope. The comparison receives the combined site and organization prefixes without names or members.
Each private switch record retains its optional IPv4 router ID and ordered IPv4 or IPv6 downlink addresses.
An absent list differs from an empty list. An explicit null is invalid.
The member report distinguishes `pod` from the ordered `pods` list. Address offsets refer only to the selected topology.
The source fingerprint includes unmapped values so that a change still invalidates a selected review.
Private override evidence separates member `config` from topology `switch_configs`.
Keep only the router ID, named network fields, and additional interface settings. Do not retain port data.
Preserve the distinction between no interface map and an empty map.
The operator must still protect unreported routes and other sites.

## Site and profile review

`SiteProfileRequest` requires the combined device evidence. Its template request uses the same name, sites, and address inputs.
`ProfileReview` can include the paired template evidence. Only the worker keeps the site directory and the verified creation IDs.
Each action keeps its original resource key. One transaction records six to ten attempts.

## Combined device profiles

`ProfileDevices` holds the verified switch interfaces, the router pair, or both.
Both projections use the same immutable prefix map. Each action has a type, a numbered name, and a canonical body.
The reservation key excludes the device type because all profile types share the name check.

## Gateway profile pair

Bind the base name, source topology, ordered gateway evidence, address inputs, and two sites to the login.
Append `-1` and `-2` to the base name. Keep the two policy dictionaries separate even when their keys match.
Use each complete name in the profile reservation namespace. Store only the fingerprint of each body and its private result.

## New lab site

`SelectedPlan.site_eligible` requires an ordered switch and gateway pair without any external service references.
`ReviewOffer` binds that choice to the original login, both device lists, selections, translated settings, and complete prefix map.
The offer cannot authorize creation. Only the separate `site-` decision can do that.

The protected site remains the destination scope for inventory and recovery. The new name identifies the separate site.
Keep the original site list and verified template identifiers private. Store a separate site reservation and the plan fingerprint.
Keep the existing switch and gateway keys unchanged. The site depends on both verified template results.

## Routing policy attributes

Each switch policy has one to 128 ordered terms. Use normalized names only for collision checks.
Retain the original names and literal values in the review. Gateway terms have no name.
Match AS paths use integer lists. Prepend actions use lists of space-separated AS numbers.
Communities use decimal text or two decimal 16-bit fields. Only `prefix` uses the address map.

## Template routing instances

`RoutingInstances` retains the optional Boolean and a separate ordered sequence of instance names, network names, and `StaticRoutes` records.
Absent maps remain absent. Explicit empty maps remain empty. An instance cannot borrow a network from another template.
Route destinations and next hops contribute exclusions in the lab. They do not define source allocation boundaries.

## Selected template review

`SourceEvidence.switches` contains the ordered switch IDs for the interface comparison or an empty tuple.
The fabric fingerprint includes the interface projection when this tuple is not empty.
The projection preserves the difference between missing, empty, and configured interface maps.
The translated report never adds a device interface to a template.

`DeviceChoices` holds the original device request, component keys, and optional pool.
`AssignedTemplate` keeps the source ID, collection, validated settings, and explicit ranges.
`SwitchProfiles` checks profile names and local VLAN references before serialization.
The template body retains the original map and each ordered trunk list. No separate profile ID enters the plan.
`SelectedPlan` binds both sites, the pool, the complete preview, the ordered templates, and `SourceEvidence`.
For a separate switch offer, `SelectedPlan.blocked_gateway` retains the original gateway, assignment origin, and service definitions.
The signed plan keeps the complete preview. Only the switch remains in `templates` for the new review.
`SwitchDisplay.gateway_blocked` explains the exclusion. It does not authorize a write.
The private worker receives the complete prefix allocation and the switch request, not the blocked gateway settings.
`SourceEvidence` contains fingerprints of the device inventory, organization networks, and site EVPN projection.
Optional `RouterEvidence` adds two gateway IDs and the fingerprint of their ordered routing projection.
The worker compares canonical JSON with sorted object keys. It preserves list order and distinguishes numbers from Boolean values.
The comparison cannot establish live connectivity or authorize creation. The worker does not save these fingerprints in history.
The portal signs the choices, inventories, report, and plan for one login. This proof cannot authorize a submission.
The CLI retains those values in memory. Both interfaces repeat the comparison before a separate administrator review.
The worker must reproduce the ordered map, source identities, and translated settings. Only the destination name can differ.

## Action and Result

`Action.scope` identifies the destination. `Action.dependencies` names prerequisite actions. `Action.kind` names a verified create-only operation. `Result.status` is planned, blocked, created, skipped, failed, or unknown. Unknown outcomes block dependent work.

The simulator accepts candidate network, switch template, gateway template, routing policy, and fabric actions.
It checks the inventory and reserves each resource key under one lock. A key with an unknown outcome
stays unavailable for the life of that simulated lab. Only a creation in the same run satisfies a prerequisite.
No state survives a process restart. The simulator cannot establish the Mist guarantees in issue #5065.

## State Transitions

Draft becomes reviewed only after complete evidence and validation. Reviewed becomes approved only after exact confirmation. Approved becomes executing only after fresh evidence and an exclusive execution claim. Execution ends as completed, partial, blocked, or unknown. A changed plan requires a new review.
