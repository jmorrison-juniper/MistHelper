# Implementation Plan: Campus Fabric Clone

**Branch**: `jmorrison-juniper-campus-fabric-cloning` | **Date**: 2026-12-16 | **Spec**: [spec.md](spec.md)

## Summary

Build a shared, schema-driven clone workflow for the CLI and web portal. Separate discovery, mapping, review, authorization, execution, and reporting. Allow destination creates only after all safety contracts for that resource are proven. Reject unsupported and ambiguous operations.

## Technical Context

**Language/Version**: Python 3.15 or newer.

**Primary Dependencies**: The repository's supported `mistapi` SDK and existing portal libraries. Do not add a dependency without a compatibility review.

The [menu 310 SDK table](../../../../../../../../../../../documentation/menu-api/destructive.md#menu-310) lists the approved methods and paths.
Use the five POST methods only for the decisions in the workflow contract. All source operations use GET.

**Storage**: Store switch creation results in private SQLite storage under `data/operator_exports/.campus`.
Use a separate directory from temporary login exports. Verify private access before use.
Keep only fingerprints, a random attempt ID, UTC times, and fixed states. Do not expire unresolved attempts.
Retain completed attempts for operator inspection. Do not remove them when a session ends.

**Testing**: Use simulated Mist responses for unit, integration, contract, and browser tests. For a live change, use the reviewed lab target and exact `CONFIRM`.

**Target Platform**: Windows, macOS, Linux, and the existing Podman deployment.

**Project Type**: CLI and web application.

**Performance Goals**: Do not invent a throughput target. Enforce bounded concurrency and the Mist rate limits.

**Constraints**: Source requests are read only. Existing destination resources are immutable. Exact `CONFIRM` is required. Unsafe or unknown actions fail closed.

**Scale/Scope**: Campus fabric, selected devices, dependent templates, network and routing policies, BGP, and BFD. Resource support is conditional on verified schemas and write safety.

## Constitution Check

- The feature uses the managed numeric route and a unique changelog fragment.
- Existing oversized source and process directories are technical debt. Do not add a direct child to a noncompliant source directory. Track incremental remediation separately.
- Use typed contracts between components. Inject existing behavior at composition boundaries rather than add cross-feature imports.
- Keep each function and module within the repository limits. Use clear names and repository logging and secret-redaction rules.
- Use `mistapi` for Mist REST operations. [Research](design/research.md) records candidate calls and unverified contracts.
- Do not use an owned WebSocket transport.
- No source write or unverified destination write is permitted. Preserve the existing destructive-operation registry and portal gate.
- Place product output under `data/` and test evidence under `test-artifacts/`.
- Use a Conventional Commit subject. The remote CI check is part of the requested delivery.
- Disclose the accepted concurrent write risk. Recheck each target immediately before creation. Verify the result without a second submission.
- **Gate not yet passed**: Attaching a fabric to an existing site or device may modify an existing resource. This conflicts with the no-overwrite requirement unless a safe, create-only path is demonstrated.
- **Gate not yet passed**: Open pull request #4208 changes `web_portal/app.py` and `src/foundation/support/refactors/initialize_mist_session.py`. Do not edit those files without a handover.

## Project Structure

The inventory reports belong to `discovery.inventory_pages.resources`, not a sixth top-level package.
The selection logger and `CampusScope` and `DeviceSurvey` module names now use `src.interfaces.campus_clone.discovery.inventory_pages.resources.selection`.
The former top-level inventory package has no remaining consumers.

The `planning.composition` package keeps the existing composition classes in `__init__.py`.
The move from `planning/composition.py` preserves the logger name and the `__module__` values.
The template and application service modules use the same host and subnet translators as the site preview.
Each template must supply its own networks and routing policies. No template can satisfy a missing reference in another template.

The `domain.plan` package keeps the existing draft in `__init__.py`.
The move from `domain/plan.py` preserves the logger name and the `__module__` values.
The package holds the action, review, and approval schemas and a simulator for tests.
Only the simulator can consume a rehearsal approval. It has no SDK, network client, or write callback.
This work exercises the decision rules separately from the SDK. Issue #5065 tracks destination controls and attachment limits.

The feature record contains `spec.md`, `plan.md`, `tasks.md`, and supporting artifacts under `design/`.

The proposed implementation uses `src/interfaces/campus_clone/`, with independent domain, adapter, execution, and interface boundaries. Confirm the repository hierarchy guard before adding it. CLI integration requires `MistHelper.py` and `src/foundation/support/utils/operation_registry.py`. The web integration must use an existing safe extension point or wait for ownership of `web_portal/app.py`. Relevant test roots are `tests/unit/`, `tests/integration/`, `tests/contract/`, and `tests/e2e/`.

The site list module is split into the `src.interfaces.campus_clone.discovery.site.site_list` package. The old module
`src.interfaces.campus_clone.discovery.site.sites` no longer exists, and no compatibility import remains. Its parts are
`schema` (errors, inputs, records, `read_protocols`, and `page_protocols`), `rules` (field, headers, paging_math,
page_shape, and inventory checks), `behavior` (`reader` and `page_validator`), and `composition`. The
`behavior` modules receive every rule through their constructors, and they import only `schema`. The `composition`
module is the only place that wires the concrete classes and the Mist SDK read function together.
Logger names: `src.interfaces.campus_clone.discovery.site.site_list.behavior.reader` and
`src.interfaces.campus_clone.discovery.site.site_list.behavior.page_validator`. The former logger name was
`src.interfaces.campus_clone.discovery.site.sites`. The other site list modules define no logger.
Class `__module__` values: `SiteDiscovery` uses `...site_list.behavior.reader`, and `SiteResponseValidator` uses
`...site_list.behavior.page_validator`. The original class name `SiteResponseValidator` is kept, and no alias
exists. `SiteDiscoveryError`, `DiscoveryBounds`, `SiteRecord`, `PageMetadata`,
`PageResult`, and `SiteDiscoveryResult` use the `...site_list.schema` modules `errors`, `inputs`, and `records`.
The Protocols use `...site_list.schema.read_protocols` and `...site_list.schema.page_protocols`.
`FieldRules`, `PageShapeRules`, `ResponseStatusRules`, and `InventoryRules` use `...site_list.rules` modules
`field_rules`, `page_shape`, and `inventory`. `HeaderRules` and `PagingMath` use
`...site_list.rules.paging.headers` and `...site_list.rules.paging.paging_math`. Their previous module paths no
longer exist. Neither module defines a logger.
`SiteDiscoveryComposition` uses `...site_list.composition`.
The MSP organization discovery module is split into the `src.interfaces.campus_clone.discovery.msp_orgs` package.
This split covers the MSP organization portion of T037. The module file `discovery/msp_orgs.py` no longer exists,
and no compatibility import remains. Its parts are `schema` (`errors`, `records`, `read_protocols`, and
`check_protocols`), `rules` (`field_rules`, `status`, `page_shape`, `paging`, and `entries`), `behavior` (`reader` and
`page_validator`), and `composition`. The `behavior` modules receive every check through their constructors.
They import only `schema`. The `composition` module is the only module that wires the concrete classes and the
Mist SDK read functions `listMspOrgs` and `get_next`. Its class `MspOrgDiscoveryComposition` is new.
The `MspOrgDiscovery` constructor takes both read functions, the validator, the field check, and the paging check.
Logger names: `...msp_orgs.behavior.reader` and `...msp_orgs.behavior.page_validator`. The former logger name
was `src.interfaces.campus_clone.discovery.msp_orgs`. The other MSP organization modules define no logger.
Class `__module__` values: `MspOrgDiscovery` uses `...msp_orgs.behavior.reader`, and `MspOrgResponseValidator`
uses `...msp_orgs.behavior.page_validator`. `MspOrgDiscoveryError` uses `...msp_orgs.schema.errors`.
`MspOrgRecord` and `MspOrgDiscoveryResult` use `...msp_orgs.schema.records`. `MspOrgListFunction` uses
`...msp_orgs.schema.read_protocols`. `FieldRules` uses `...msp_orgs.rules.field_rules`. The original class
names are kept, and no alias exists.
The site ownership module stays at `src.interfaces.campus_clone.discovery.site.site_ownership`, and its logger name is unchanged.
The identity module is split into the `src.interfaces.campus_clone.discovery.identity` package, and the file `discovery/identity.py` no longer exists.
The `schema` package holds `errors`, `records`, `read_protocols`, and `check_protocols`. The `rules` package holds `identifiers` and `privileges`. The `behavior` package holds `reader` and `response_validator`, and it imports only `schema`. The `composition` module wires the concrete classes and the Mist SDK `getSelf` read function.
Logger name: `src.interfaces.campus_clone.discovery.identity.behavior.reader`. The former logger name was `src.interfaces.campus_clone.discovery.identity`. The other identity modules define no logger.
Class `__module__` values: `IdentityDiscovery` uses `...identity.behavior.reader`, and `IdentityResponseValidator` uses `...identity.behavior.response_validator`. `IdentityDiscoveryError` uses `...identity.schema.errors`. `MspGrant` and `IdentityResult` use `...identity.schema.records`. `SelfReader` uses `...identity.schema.read_protocols`. `IdentifierRules` uses `...identity.rules.identifiers`, and `PrivilegeRules` uses `...identity.rules.privileges`. `IdentityDiscoveryComposition` uses `...identity.composition`.
The `IdentityDiscovery` constructor now takes the read function and the response parser, and it has no default. The default Mist SDK read function moved to `IdentityDiscoveryComposition`. The original class names are kept, and no alias exists.
The inventory page module is split into the `src.interfaces.campus_clone.discovery.inventory_pages` package.
The original module no longer exists, and no compatibility import remains.
`InventoryEvidenceError`, `FieldRules`, `InventoryRecord`, `InventoryPage`, and `InventoryResult` use `...inventory_pages.schemas`.
`InventoryPageValidator`, `PageRules`, and `RecordRules` use `...inventory_pages.validator`.
The `MAX_PAGE_SIZE` constant uses `...inventory_pages.limits`.
The logger name changes from `src.interfaces.campus_clone.discovery.inventory_pages` to
`src.interfaces.campus_clone.discovery.inventory_pages.validator`.
The validation checks do not prove a consistent source snapshot or authorize writes.
The address validation and translation modules use `src.interfaces.campus_clone.domain.addressing`.
Their class `__module__` values use the new paths. No compatibility import remains.
The lab address planner uses the package `src.interfaces.campus_clone.planning.addressing`. Its modules are `rules`, `schemas`, `validation`, `placement`, and `allocator`. The `rules` module holds the errors and the shared CIDR and collision domain rules, and it imports no sibling. The `schemas` module validates each record in its constructor with those rules. The `validation` module rebuilds and checks the text at each allocation with the same rules. The allocator and placement code use the shared rules and schemas. The allocator receives its input builder and placer through its constructor. The `planning/composition.py` module is the only place that wires the concrete classes. Their logger names and class `__module__` values use the new paths. No compatibility import remains.
The `placement` module is now a package. Its placement classes use `...addressing.placement.core`.
The `NetworkType` alias uses `...addressing.placement.network`.
The placement logger changes from `...addressing.placement` to `...addressing.placement.core`.
The batch address planner uses `...addressing.placement.batch` and accepts an injected mapping planner.
The batch planner makes proposals only and does not authorize writes.
The BGP preview modules use the package `src.interfaces.campus_clone.planning.routing`. The file
`planning/switch_bgp.py` moved to `planning/routing/switch_bgp.py` with no content change. Its class names
are kept, and no compatibility import remains. Its logger name changes from
`src.interfaces.campus_clone.planning.switch_bgp` to `src.interfaces.campus_clone.planning.routing.switch_bgp`.
The gateway preview is the package `planning/routing/gateway/`. It previews gateway BGP for `via=lan` only.
Its modules are `errors` (`GatewayBgpError`, logger `...routing.gateway.errors`), `rules` (`GatewayBgpValue` and
`GatewayAddress`), `schema` (`GatewayBgpSchema`), and `planner` (`GatewayBgpPreview` and `GatewayBgpPlanner`,
logger `...routing.gateway.planner`). The `__init__` module holds only a docstring. The preview rejects network
entries that are IP addresses or prefixes because it does not translate networks.
The two routing modules do not import each other. Each keeps its own validation, and the address translation
is injected through a callable. The gateway preview accepts only the fields that the local `bgp_config` and
`bgp_config_neighbors` schemas define for `via=lan`. It rejects `auth_key`, other `via` values, unresolved
variables, and any `disable_bfd` setting with an explicit BFD value. It adds no schema default. Its preview
does not prove dependency completeness, destination safety, or permission to write.
The `planning/routing/network.py` module previews explicit network subnets and gateways. It receives
subnet and address translators from the caller. It rejects unsupported fields and does not authorize writes.
It preserves the explicit `isolation` and `disallow_mist_services` Boolean fields without defaults.
It also preserves `routed_for_networks` names without resolving their dependencies.
It preserves the explicit `internal_access.enabled` and `internet_access` Boolean settings.
It rejects NAT rules and does not resolve service policy dependencies.
The shared `planning/routing/schema.py` validates network names for both network and gateway previews.
The gateway value class no longer defines its own name validation methods.
The `planning/routing/network_source.py` module projects a supported organization network record into
preview fields. It receives the field validator from the caller and rejects unsupported fields.
The projection does not prove inventory completeness or authorize writes.
The `discovery/inventory_pages/resources/network` package reads bounded organization network pages through
injected read and projection functions. It reports records that the projector cannot support.
T037 separates page checks from the records for one discovery. The reader and its logger keep the original module name.
`PagingMetadata`, `ProjectedNetwork`, and `NetworkInventoryResult` use the `network.schema` module in that package.
Separate types check address inputs, site responses, template identifiers, device counts, topology membership, and fabric reports.
Each discovery starts with empty record collections. Never retain a prior site's accepted or blocked records.
It rejects missing or inconsistent pagination evidence and never follows a server-supplied URL.
The `discovery/inventory_pages/composition.py` module connects the reader to the Mist SDK
`listOrgNetworks` GET and the network projector. The operator worker checks access before each page.
The result remains incomplete and does not authorize writes.

## Implementation Sequence

For a network comparison, reuse the bounded organization reader and the network dependency resolver.
Require current site ownership before each network page and after the last page.
Send only validated identifiers, names, VLANs, prefixes, gateways, and routing references to the comparison.
Do not infer a site assignment or a device dependency from an organization network.
Use the same report for the terminal and portal. List unsupported selections instead of implying a successful copy.

When the operator supplies a pool and protections for both Fabric topology and Networks, request the checked site options.
Use one topology for the selected switches and resolve its virtual switch references against the organization network records.
For T120, include the exact network names of verified static interfaces on selected switches and both selected routers.
Follow each routing reference once. Use the same inputs for the worker and the comparison. Never insert a virtual switch.
For T121, share the routing reference reader between network selection and final validation.
For T122 and T123, keep the private infrastructure build separate from template and device profile creation.
Use an explicit mapping of all switches in one site topology to matching lab models.
Require an empty lab site topology list. Check organization membership and names. Repeat both inventories and all protections before and after the request.
Reserve the lab site before submission. Compare generated roles, links, pods, settings, and address pools. Do not store the topology.
Read the BGP sessions and policies of each router separately before combining the network names.
Pass only the reachable networks and explicit EVPN options to the existing allocation and translation code.
When the operator also requests a template family, verify the direct assignment against a single derived record.
Validate supported settings before they leave the worker. Recheck the family, site, and identifier against the comparison evidence.
Translate the selected templates with the reachable networks. Keep EVPN infrastructure ranges separate from network claims.
After T064, offer a separate T065 review only for selected template families with a corresponding selected device type.
Repeat the comparison before review. Compare each proposed template ID, name, translated body, and prefix map with the preview.
If the comparison fails, cancel the pending review. Use the existing single-use approval only after all comparisons pass.
Require complete page evidence, exclude lab network and site EVPN ranges, and never create an approval from this preview.
Share both lab template readers with staging. Compare all assignment states across both families.
Inject the current site and grant checks for each operation. A preview needs read access, not administrator access.
Keep the settings in the worker. Send only the verified lab scope and distinct subnet prefixes to the preview.

For a separate switch review, accept `auto` instead of a manual source list.
Derive the full source list from the assigned template on review and again before submission.
Keep manual lists in operator order. Allocate automatic lists by decreasing block size, then by numeric address.
Check the reversed template against the displayed automatic list. Do not infer prefixes for unmapped routing addresses.

Extend the same review to one standalone gateway template. Bind the family before discovery.
Use the gateway list, detail, derived list, and creation methods from the SDK. Never select a method from input text.
Require a verified source assignment under T097. Use the existing gateway planner for embedded LAN routing.
Read both lab template families before each submission. Reject any unsupported destination settings rather than omit a possible management subnet.
Keep switch reservation keys unchanged. Separate gateway reservations and results from switch records.

For a paired review, use one name in two independent collections. Use one deadline and the same prefix map.
Combine explicit ranges from both templates in automatic mode. Reject duplicate ranges within a template.
Keep each template's source claims for preflight. Verify the combined map against both reversed bodies in the client.
Require both assignments and both name checks before approval. Repeat both checks before the first submission.
After a verified switch creation or a definite rejection, recheck the independent gateway before its submission.
If the first result is uncertain or a check fails, skip the gateway. Never remove a successful template.
Keep single-template results available through the original private history commands.
For T066, commit all approved actions together before the first preflight in private staging storage.
Use the existing reservation index for each transition to `unknown`. Do not hold a transaction during a Mist request.
For T067, compare an unknown action with the current destination through the verified template list and detail readers.
Never treat a matching body as proof of who created a resource.

Use the read-only `model` from `listSiteDevices` for the device comparison.
The `device_ap`, `device_gateway`, and `device_switch` schemas define this field in the Mist OpenAPI document.
Compare counts by type and exact model without extra SDK requests. Do not use the counts to assign devices.

For **Fabric topology**, read the selected site topology list and its site details under fresh MSP authorization.
Use the EVPN validators and an exact switch MAC match inside the worker. Never derive a MAC from a device ID.
Compare each reported role with lab observations. The report cannot authorize attachment or infer an organization fabric.

For switch template staging, repeat the lab site EVPN reads with administrator checks and mandatory list page evidence.
Keep the topology evidence in the private review. Exclude reported pools and documented default ranges from allocation.
For T068, read all device types at the selected lab site with the existing bounded page reader.
Protect explicit AP and switch management ranges and switch and gateway out-of-band ranges, including the second gateway node.
Use the same projection for the fabric preview, review, final check, and independent verification.
Never treat a configured address as proof of the current management route. Require operator exclusions for unreported routes.

For T069, use the organization service list only when a selected gateway template names service policies.
Require a complete page and current assignment before and after the GET.
Keep only referenced services. Use existing policy, tenant, and address rules in both interfaces.
For T124, validate explicit gateway network tenants before the common network checks.
Use the parent network allocation for each tenant address. Do not allocate a second subnet.
Include the original and translated tenant maps in the existing template checks.
Resolve local names for comparison only. A name does not prove external service or user identity.
For T125, validate each custom service rule before the worker releases it. Keep the original strings in the translated comparison.
For T126, include only the tenants of verified static interface networks in the private router report.
Use the matching translated fabric parent for each gateway. Build a separate network list for each profile.
For T128, require components `1,4,5,7` and a separate gateway review with the translated service fingerprint.
Compare each organization service with its derived record before review, before creation, and after creation.
Keep both sets of service IDs private. Stop on a changed ID or definition. Never attach the template.
For T132, read organization and derived policy lists only for explicit gateway links.
Resolve each source ID to one rule. Require one exact name and definition in the lab.
Show the expanded rules and linked names. Keep the IDs private. Use the actual lab request for the journal and independent verification.
Test mixed rule order, refusal of overrides, late changes, and recovery with the existing single and paired decisions.

For T131, validate subcategories and inline rule options in `ApplicationServices` before the existing comparison and creation checks.
Use independent copies. Keep subcategories in external service evidence and the rule options in the exact template body.
Test the original and changed evidence through both interfaces. Do not add an endpoint or an assignment.

For T133, validate service limits, failover choices, and flags in the same service validator.
Use the existing translated service evidence, not new template fields. Check both review modes with a changed lab record.
Reject unknown settings, nonliteral values, and Boolean numbers in integer fields. Preserve missing values.

For T134, project direct port roles from the existing private device reads. Compare each pair in operator order.
Return one status per lab device ID. Verify the complete set before either interface displays the review.
Keep the original device fingerprints for late changes. Do not alter the generation request or the saved result.

For T138, use the same private role projection for each override and device. Bind each override to its verified member and origin.
Compare each source map with the direct lab map. Retain a private fingerprint even for unsupported settings.
Reconstruct both comparisons before generation. Never combine the two maps or send them to Mist.

For T129, require `1,3,4,5,7` for a separate pair with inline policies. Verify the selected switches and gateways.
Derive the gateway request from the one switch scope. Keep the same service evidence and address map through both submissions.
Reject a site or profile request. Keep the independent switch option for unresolved lab service matches.

For T127, share the immutable tenant address schema across organization networks, templates, and devices.
Verify the namespace after network selection. Compare translated device and organization maps before either profile can enter a review.
Use the existing service fingerprint for the complete match list. Do not change the approval rules.
Do not infer a new source network from a service match. Do not offer creation without verified lab services.

For T070, pass only ordered service names and fingerprints of the translated definitions to a private read command.
Check the lab grant, organization, site, and assignment before and after the complete service list.
Report conflicts separately from missing names. Compare every setting except server identity and timestamps.

For T071, read the two selected source gateways with `listSiteDevices` and the existing site authorization checks.
Use the device fields separately from the assigned template. Do not infer inheritance or combine policies across routers.
Require an explicit router ID and named LAN sessions on each device. Keep device settings out of creation commands.
Use only verified network names and the existing address map. Do not derive address pools from peers.

For T072, bind the source comparison to the allocation in a selected review.
Use canonical fingerprints of the validated device, network, and fabric reports. Include both gateway identifiers and routing evidence only for a requested pair.
The worker repeats the fixed source reads before review and before each action. It checks the destination name last.
The first successful action must survive a later change. Direct template reviews do not imply a fabric comparison.

For T073, use one static route schema for device projections and template translation.
Translate each explicit destination prefix and next hop with the reviewed map. Preserve a default destination as a route selector.
Never infer address pools from routes. Protect configured lab route destinations and next hops without reserving all addresses for a default route.
Use the existing template actions and verification. Do not attach a template or modify a device.

For T074, report only the pending request until the worker returns a verified outcome.
Use the same decision description in the CLI and portal. Keep the pending state inside the private panel.
Prevent repeated submission without disabling the named button before the browser serializes it.
Do not add worker retries, infer success from time, or present planned steps as completed actions.

For T075, check `device_switch.other_ip_configs` and `device_gateway.ip_configs` in the existing private device inventory.
Use explicit IPv4 and IPv6 masks and the gateway `secondary_ips` IPv4 prefixes. Reject unresolved static masks.
Keep network names and interface settings private. Protect reported network definitions separately because a switch can inherit its subnet.
Keep the existing destination checks before and after each creation. Do not change the source or permit new write methods.

For T076, use `gateway_template.ip_configs` only for a static interface on an exact local template network.
Require an explicit source subnet, address, and matching mask. Preserve the mask notation and host offset.
For T079, use each explicit secondary IPv4 prefix as a source range. Keep the host order, offsets, and prefix lengths.
Read the two selected routers before allocation. Share one mapping for distinct hosts on the same subnet.
Reject partial overlaps and duplicate addresses. Keep the primary subnet check against the named fabric network.
Protect inherited lab ranges. Verify each complete secondary subnet in manual maps and during reverse translation.
Validate each source projection before release and each translated body before review. Reject unverified fields and ambiguous names.
Only the existing standalone gateway template action can submit the result. Never assign a device or a site.

For T077, read each selected gateway's explicit `ip_configs` separately from its gateway template.
For T112, validate every configured family before releasing the interface. Project one record per name with the verified subnets.
Translate each host against its own target. Keep the ordered secondary list with its IPv4 primary.
Keep only the referenced device network names and subnets in the routing evidence.
Require the exact translated network name and subnet in the reachable fabric. Do not infer an inherited interface.
Reject an invalid pair before the report. Repeat both projections before each selected template submission.

For T097, share source resolution between discovery and staging.
Require one derived record. Accept a partial record only for a matching direct identifier.
Otherwise require explicit null in both site records and all organization settings in the derived record.
Bind the origin to the selected comparison and each new administrator review.
Repeat the source checks before submission. Copy only an unattached template.

For T096, read gateway DHCP relay settings into an immutable address schema.
Bind each source relay to an exact local network and its explicit subnet families.
Apply the reviewed host map in both directions. Protect lab gateway template and device relay hosts.
Do not infer a lease range, create a DHCP service, or copy client state.

For T095, group requests by address family before the existing batch check.
Check manual protections before adding observed lab routes. Require the same families for sources, pools, and manual protections.
Restore source order only after both batches succeed. Verify the complete map independently in each review.
Retain the combined input limits and the original approval and recovery rules.

For T094, reject switch client isolation before the planner accepts a VLAN.
Keep the separate organization network projection unchanged.

For T093, check DHCP snooping against the same local VLAN index as switch port profiles.
Require explicit scope and preserve the original flags and network order in a separate copy.
Check inherited lab settings with the same rules. Include both sides in the existing checks before and after submission.
Use the current CLI and portal review without a new operation or a port assignment.

For T092, verify ownership and collection membership before the independent template read.
Compare the lab evidence after that read. Keep the final site and administrator checks.
Reuse the same reads. Do not repeat a submission or attempt a rollback.

For T091, pass one typed device query to the reader and a bound validation method to the page loop.
Keep explicit SDK keywords. Use the same access field checks for network snapshots and previews.
Separate complete inventory traversal from traversal of selected roots. Preserve cycles and missing references.

For T090, compare both direct assignments for each lab site during review, preflight, and verification.
Check the selected site against its detail. Check each listed ID of the requested family against the destination collection.
Treat a change after submission as an unknown result. Do not repeat the request.

For T089, collect the requested assignment from the existing source site pages on both sides of the template read.
Require the selected site detail and its derived template to agree. Reject an explicit contradiction in the site list.
Compare private site membership before each creation. Show only counts for other sites. Do not infer inherited use.

For T088, read the selected lab site settings in the private management inventory.
Verify the owner and access before and after the read. Combine the site and device server addresses with the management ranges.
Reuse the same evidence for comparison, review, final checks, and verification.

For T087, validate DNS and NTP lists in the shared template schema.
Translate literal addresses with the existing host map. Preserve search suffixes and explicit gateway override flags.
Reserve each inherited lab server as a host. Do not resolve names or add an SDK method.

For T086, collect explicit switch VRF loopback ranges before address allocation.
Keep them separate from shared endpoint claims. Check paired templates, selected fabric ranges, and manual previews.
Reuse the EVPN translation rules and the independent reverse map. Do not add a device operation.

For T085, use one immutable aggregate route schema for switch VRFs and lab switch observations.
Use the same destination mapping as static routes. Do not infer an allocation from a route.
Preserve the switch template body through approval, submission, and verification. Test address families and scope changes.

For T084, read organization EVPN pools separately from site membership.
Reuse the topology scope, page checks, detail validator, and protection rules. Return only distinct ranges to the comparison.
Retain the private details for creation checks. Test owner changes, paging failures, altered settings, and independent verification.
Keep the destination template list as the last read before submission.

For T083, keep VRF membership in a separate immutable network schema.
Reuse the static route parser for switch instances. Exclude each lab route and next hop before allocation.
Test ordered gateway membership, switch translation, malformed references, drift, and independent verification.
Use the same review and creation paths in both interfaces. Do not add a device assignment.

For T082, use the existing switch inventory page and verified EVPN membership for a selected interface report.
Only Device configuration with a fabric address map requests the interface evidence.
Validate selected device owners and networks in the worker. Return only the settings necessary for translation.
Use the reachable fabric network, VLAN, and full mapped subnet to verify each proposed address.
Include the selected switch IDs and the complete response fingerprint in the existing preflight.
Keep all device settings outside the creation body.

For T081, classify source template failures only after the worker verifies the source assignment again.
Use the same fixed diagnostic codes in selected comparisons and administrator reviews.
Report a destination name conflict only after a complete inventory. Never return a name or an arbitrary field.
Keep failed access checks generic. A refused replacement review invalidates the previous decision.
Do not use review diagnostics to interpret an uncertain submission.

For T080, validate the complete switch `port_usages` map before the private worker returns settings.
Use the same schema for supplied settings, selected comparisons, direct reviews, and reverse verification.
Keep local VLAN names, trunk order, and explicit Boolean settings. Do not assign ports or create an external dependency.
Repeat the source check before creation. Compare the complete destination template with the approved body.

For T078, project each site's reported EVPN uplinks, downlinks, and ESI-LAG links to topology-local member numbers.
Keep the reported pod and EVPN ID. Distinguish selected switches, other members, and members without inventory matches.
Do not infer reciprocal links, apply suggested links, or release a MAC address. Verify the member evidence before creation.
An exact match does not resolve group or user ambiguity. T128 and T129 permit storage without activation.
T132 extends those same decisions to verified organization policy links without overrides. It does not permit attachment.
For T098, offer a separate switch review when both templates and application policies pass comparison.
Require both device types and a standalone gateway. Keep both original templates in the signed comparison.
Use the same prefix map and the existing single switch command. State the gateway restriction before confirmation.
Never reduce an existing paired approval or create a gateway from a service comparison.
For T100, select the routing term schema by template family before discovery and translation.
Preserve switch term names and EVPN matches. Retain gateway network matches and continuation flags only on gateways.
Translate prefixes with the original address map. Preserve literal BGP attributes and reject unresolved variables.
Test the complete request, changes before confirmation, and the independent destination response.
Refuse missing or unsupported options. Treat changes after submission as an unknown outcome.

1. Verify SDK signatures, authentication, resource schemas, dependency closure, destination mutation semantics, and available atomic create protection.
2. Define immutable selection, evidence, address mapping, plan, approval, action, and result schemas. Fail on missing evidence.
3. Implement source-only discovery and destination inventory with bounded reads. Record the provenance and freshness of each observation.
4. Implement deterministic address mapping and dependency analysis. Reject unknown address-bearing fields and unverified external routes.
5. Implement a read-only plan and both review interfaces. Do not expose an apply control until the write gates pass.
   Read device IDs, types, and optional models at both sites through the selected MSP. Compare counts by type and model.
   Use the same device resolver and component choices in both interfaces. Repeat the reads before the report.
   For a template request, read both sites through the private `templates` command after the device check.
   Separate direct assignments from derived references. Do not infer settings or attachment safety from identifiers.
6. Start with a new, unattached switch template. Recheck ownership, source settings, and destination inventory before one submission. Verify the new identifier, name, and settings.
   Keep the reviewed object inside one worker. Exchange a single-use reference through the fixed switch command schema.
   Separate the result scope from the allocation so the operator can check a result without the original address inputs.
7. Bind exact confirmation to the operator, destination, selected scope, plan fingerprint, and evidence. Serialize conflicting jobs.
8. Implement durable per-action outcomes and stop dependent work after a failure or unknown response.
9. Add integration, negative, concurrency, browser, and secret-redaction tests. Verify both interfaces.
10. Update operator documentation, generated menu references, and a unique changelog fragment. Run applicable local gates, commit, push, and inspect remote CI.
11. Require all checks and human approval before a squash merge. Do not enable automatic merge for this operation.
12. Wait for the main image build. Compare the image revision label with the merged commit before deployment.
13. Deploy only the approved image. Verify the container, portal health, and published wiki against that revision.

### Separate new site decision

For T101, keep the staging inventory import path and logger in the inventory package initializer.
Put the new site contract and verification in a separate module in that package.
Use one review deadline for the two templates and the dependent site. Reserve each name in its own collection.
Check the complete site directory before either template. Repeat the source, lab, and template checks before site creation.
Compare the site directory last. Verify the new site detail and both direct references before reporting success.
Report each result separately. Do not remove a successful template if the site fails.
For T102, bind the available review choices to the comparison. Require a separate site reference before confirmation.
Preserve the complete allocation and original source evidence through the third check. Never promote an independent switch review.

### Lab EVPN member addresses

Use the same site and organization reader for the allocation and creation checks.
Keep the ordered addresses in private topology records. Exclude each host or reported downlink subnet, even without a matching inventory switch.
Do not use the address list to infer cabling or device ownership.

### Source EVPN member placement

For T119, bind `switch_configs` to the exact topology members before the worker matches selected devices.
Compare explicit interface maps and the relevant network fields. Reject a disagreement rather than guessing precedence.
Use the existing verified switch profile translator. Keep all port and device assignment settings outside the profile.
Protect explicit lab override networks, static interfaces, and router IDs even for members without a device match.

Use a separate placement schema for pod lists and host offsets. Retain a fingerprint for changes outside the declared pools.
Resolve offsets only against the translated router ID pool and underlay of the same topology.
Keep masks and order. Never use endpoint networks or implicit defaults for this comparison.

### New site with device profiles

Use `1,2,3,4,5,6,8` and a separate explicit choice. Retain the narrower offers.
Bind the profile reader to a private site review. Rebuild the map with both source templates and all router secondary prefixes.
Check the template collections and site directory before the profiles. Check the verified profiles before each subsequent creation.
Create the site last because its new assignments change the site inventory.
Keep the existing time, reply size, and inventory limits.

### Combined device profiles

Use the existing device selection and private profile command for components `1,2,5,6,8`.
Collect switch interfaces and both routers before allocation. Include the secondary router networks in the shared map.
Create the switch profiles first, then the two gateway profiles. Each profile remains independent.
Check all names across all types. Check the page capacity of each type separately.
Repeat both source projections and verify earlier settings before each creation.

### Independent gateway profiles

Use the routing comparison without templates for T104 and T105. Rebuild both profiles from fresh private reads.
Keep the source order and the common address map. Compare each body with the corresponding operator proposal.
Check the three profile collections and both names. Retain each successful identifier only for verification.
Permit the second request after a definite first rejection. Stop after a failed check or an unknown result.
Require a separate review and a new decision for any site or template. Do not assign the profiles.

### Independent switch profiles

For T111, associate each reported static host with its own local subnet on the same VLAN.
Validate both families before the review. Use the same immutable address pairs for profile creation and verification.

Extend the existing profile schema, inventory, and decision loop. Build one body per selected switch from the verified interface projection.
Use one address map and a separate decision from the device map. Limit the review to five switches.
Each action requires new reads of every earlier success within the existing deadline.
Keep the gateway pair contract. Use the shared profile reservation and result lookup for both types.
Test the CLI, browser, rejection, read-back, drift, and interrupted results.

### Explicit device map

Keep `DeviceMap` with `DeviceSelectionCli` in `cli/requests/device_selection.py`. Both use the same device numbers.
Resolve each source and lab number against the original ordered inventories.
Use the private source fabric plan for member numbers. Check the lab site and organization through `fabric_targets`.
Read both inventories again before the report.
Use the topology order, not the order of the device pairs, to translate peer numbers.
Do not return a creation offer. Do not infer port availability from an absent membership.

### Worker startup

The licensing API and history services run in the worker. They must not load Flask routes during login.
Keep the existing blueprint import, endpoint names, template paths, error handlers, and account checks.
Verify the import boundary in a new interpreter. Keep the original worker deadlines.

## Complexity Tracking

The shared worker must not load the switch planner or the CSV export backends to authenticate an operator.
Use the Python 3.15 `__lazy_modules__` declaration for the optional modules. Keep the existing login and command deadlines.
For T099, defer the license history console and file writers until the first request that needs them.
For T108, load the four SDK indexes inside the offline child after the network guard starts.
Defer unused SDK operations and credential stores only during this step.
Restore the Python import policy before the worker starts. Keep the production startup path and deadline unchanged.
Check the loaded modules in a new worker process. Verify the console and each export format separately.
Report a login timeout without the private worker response. Do not classify a timeout as a credential refusal.
Use the same filtered discovery errors for the license history files and the export response.
In synthetic workers only, prevent the HTTP library from binding an IPv6 socket before the network guard starts.
Use a Python audit hook to detect a real bind. Keep the production network settings and deadlines unchanged.

The existing broad menu and portal files are integration points, not a reason to expand their existing violations. Record any touched violation and its separate remediation action in the implementation change. No exception permits weakening the destination safety gates.
