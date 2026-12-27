# Research: Campus Fabric Clone

## Inline application options

The Mist OpenAPI `service` schema associates `app_subcategories` with `app_categories`.
The `service_policy` schema uses `local_routing` for access within the same VRF.
The `service_policy_appqoe` schema defines `enabled` as a Boolean with a default of false.
Do not insert that default. A missing field and an explicit false value give different evidence.
These options need no additional organization identifier. A linked organization policy still needs separate verification.

## Paired policy storage

Two independent decisions can allocate different lab ranges when the switch adds a source prefix.
The existing pair journal supports two unattached templates with one map. It needs no additional Mist operation.
The service comparison cannot establish effective group membership. Do not offer site attachment for this pair.

## Existing MistHelper workflows

- **Decision**: Keep the operation in the destructive category and use a dedicated portal workflow.
- **Evidence**: `src/foundation/support/utils/operation_registry.py` classifies menu 165 as destructive. `web_portal/services/operation.py` gates unsafe operations. `src/mist/resources/gateway/template_config.py` has a clone confirmation flow.
- **Alternative**: Reuse the generic portal executor. Reject it because the existing gate blocks destructive operations.
- **Existing login**: `MistHelper.py` already provides interactive login, MSP privilege detection, and MSP organization selection. Reuse its session setup where the clone can verify the returned identity and scope.
- **Evidence limit**: `detect_msp_privileges` returns an empty list when discovery fails. Do not treat that result as evidence that the account has no privileges, or as authorization for a clone.
- **Portal identity limit**: `web_portal/services/config.py` states that the portal has no user authentication. `web_portal/app.py` stores one application-wide `APISESSION`. An address allowlist and CSRF protection do not identify a Mist operator. Issue #5087 tracks the required operator-bound authentication and session isolation.
- **Identity response**: The installed SDK `getSelf(mist_session)` sends a read-only request to `/api/v1/self`. The local API schema describes an administrator account or an organization API token. Its `admin_id` and `privileges` fields are not required. An identity string or a session object alone does not prove an authenticated operator, an MSP grant, or destination access. Validate the response and bind it to the operator session before an approval.
- **Confirmation limit**: `InputUtils.safe_input` strips whitespace before it returns an answer. It cannot distinguish `CONFIRM` from a padded answer. The CLI needs an EOF-safe input path that preserves the original confirmation text.

## Recovery and evidence

- **Decision**: Bind approval to a specific plan and retain per-action evidence.
- **Evidence**: `src/operations/execution/firmware_policy/recovery/backup.py` binds backup proof to a plan and verifies it before application.
- **Alternative**: Confirm only the selected organization. Reject it because scope or destination state can change after review.

## Mist SDK contracts

The review compared the installed `mistapi` 0.64.1 methods with `documentation/mist-api-openapi31json.json`.
Each method takes `mist_session` first. The tables omit that argument.
The GET methods below use `mist_get`. The last column names the HTTP 200 schema, not a completeness guarantee.

| GET method | Remaining arguments | Schema |
| - | - | - |
| `getSelf` | None | `admin` |
| `listMspOrgs` | `msp_id` | `org_list` |
| `listOrgSites` | `org_id, limit=None, page=None` | `sites` |
| `getSiteInfo` | `site_id` | `site` |
| `getSiteSetting` | `site_id` | `site_setting` |
| `listSiteDevices` | `site_id, type=None, name=None, limit=None, page=None` | `config_devices` |
| `getSiteDevice` | `site_id, device_id` | `mist_device` |
| `listOrgEvpnTopologies` | `org_id, for_site=None, limit=None, page=None` | `evpn_topologies_response` |
| `getOrgEvpnTopology` | `org_id, evpn_topology_id` | `evpn_topology` |
| `listSiteEvpnTopologies` | `site_id, limit=None, page=None` | `evpn_topologies_response` |
| `getSiteEvpnTopology` | `site_id, evpn_topology_id` | `evpn_topology` |
| `listSiteGatewayTemplatesDerived` | `site_id, resolve=None` | `gateway_templates` |
| `listSiteNetworkTemplatesDerived` | `site_id, resolve=None` | `network_template` |
| `listSiteSiteTemplatesDerived` | `site_id, resolve=None` | `site_templates` |

Each organization list below takes `org_id, limit=None, page=None`. Each detail GET takes `org_id` and the specified key.
The list schema contains an array of the detail records.

| List GET | Detail GET | Key | List and detail schemas |
| - | - | - | - |
| `listOrgGatewayTemplates` | `getOrgGatewayTemplate` | `gatewaytemplate_id` | `gateway_templates`, `gateway_template` |
| `listOrgNetworkTemplates` | `getOrgNetworkTemplate` | `networktemplate_id` | `network_templates`, `network_template` |
| `listOrgNetworks` | `getOrgNetwork` | `network_id` | `networks`, `network` |
| `listOrgServices` | `getOrgService` | `service_id` | `services`, `service` |
| `listOrgServicePolicies` | `getOrgServicePolicy` | `servicepolicy_id` | `org_service_policies`, `org_service_policy` |
| `listOrgSiteTemplates` | `getOrgSiteTemplate` | `sitetemplate_id` | `site_templates`, `site_template` |

The GET paths, operation names, summaries, and descriptions mention service groups in the two service policy operations.
They do not establish a separate lookup for service groups, path preferences, or router templates.
Keep these dependencies unresolved. Do not substitute a gateway template or a single service.

The local OpenAPI defines `device_switch.other_ip_configs` as a map from network names to `junos_other_ip_config`.
The switch `networks` map uses the same keys. The network definition supplies the subnet when Mist omits the interface mask.
`evpn_anycast` is optional. Do not infer an explicit value from the default.
`junos_other_ip_config` permits both `ip` and `ip6`. Each static family needs a matching local subnet on the same numeric VLAN.
These device fields do not authorize a template assignment or a device change.

The local OpenAPI `network_template.port_usages` references `switch_port_usages`, a map of `switch_port_usage` records.
`port_network` names the native network. `networks` lists trunk members. `voip_network` requires a native network.
`system_defined_port_usages` lists `ap`, `iot`, and `uplink`. The planner excludes these names and the dynamic and default profiles.
`ui_evpntopo_id` refers to another resource. Do not copy that identifier or omit the field to force creation.

Each gateway `service_policies` entry can contain a `servicepolicy_id` link and overrides.
The Mist API describes both `listOrgServicePolicies` and `listSiteServicePoliciesDerived` with the `ServicePoliciesArray` response.
Compare complete settings in both views. An override has no verified precedence here. Reject it instead of converting the link to an inline rule.

The Mist OpenAPI `service` schema permits integer client and service limits from 0 through 107374182 in each direction.
Zero removes the limit. The two flags for SLE and SSR TCP state require Boolean values.
The `service_failover_policy` schema lists `none`, `revertible`, and `non_revertible`. Its default is `revertible`.
Compare only supplied values. A default cannot prove that two service records have the same explicit settings.
The `listOrgServices` response uses `ServicesArray`. Each element contains a `service` definition.
For a preview, resolve exact service names against this list. Do not expand service groups or infer group membership.
The schema also permits user tenants. Only explicit local gateway network names and their named tenants enter the preview.
The Mist `network_tenants` schema maps a name to `network_tenant.addresses`.
The `network_tenant_addresses` schema permits hosts, subnets, and variables. Reject variables because the destination can resolve them differently.
The Mist `service_specs` schema distinguishes an absent list from explicit matches.
The `service_spec` schema names `https`, `tcp`, `udp`, `icmp`, `gre`, `any`, and `:1` through `:254`.
Require an explicit protocol for each rule. Keep unresolved variables outside the comparison.
The Mist `device_gateway` and `deviceprofile_gateway` schemas both use `networks`. The switch profile uses the separate `switch_networks` schema.
The organization network uses `network_tenants` too. No verified precedence rule permits the planner to replace a conflicting local map.

`listSiteServicesDerived` returns site service records. Compare each referenced record with the complete organization list from `listOrgServices`.
The `service_policy` schema also permits groups and user tenants. These reads cannot prove effective policy behavior.
Limit storage to a new unattached template with local network tenants and explicit service matches. Never reuse a source policy ID.
An organization service match cannot establish whether a policy selects a group or an individual service.
A switch with no service references can use the original address map without those gateway dependencies.
Keep the gateway in the comparison proof. Require a separate switch decision instead of removing rules from a gateway.
The service and tenant names alone do not prove the absence of a group or user with the same name.

T137 examined the local Mist OpenAPI contract on 2026-12-27.
`service_policy.services` permits application services or service groups, but no schema or path defines a service group.
`service_policy.tenants` permits user or network tenants. Only `network_tenant` and `network_tenants` have schemas, and no path lists user tenants.
`servicepolicy_id` links a rule and can override selected attributes. The contract does not list those attributes or their precedence.
The worker therefore refuses each dependency with its own code. A lab service gap keeps the generic reason, because the lab must already hold each service.

The `device_gateway` schema defines `router_id`, named `bgp_config` entries, and `routing_policies`.
Each BGP entry uses `bgp_config`. Each device has its own `gw_routing_policies` collection.
The read uses `listSiteDevices` with `type="all"`. Missing router IDs do not establish an explicit device address.
The projection does not establish effective template precedence, device port state, or live routing state.

The SDK checks `next` in an object or computes a continuation from `X-Page-Total`, `X-Page-Limit`, and `X-Page-Page`.
An absent continuation alone does not prove that the reader received all records.
Check page counts, ownership, and duplicate identifiers. Separate GET requests do not form an atomic snapshot.

The installed `listSiteDevices` method accepts `type`, `limit`, and `page`. Set `type="all"`
to include the supported device types. A live GET returned paging headers and device identifiers.
One response does not prove that the inventory contains all devices at one point in time.
One live first page also matched its reported total and requested page size. Each returned record
contained an identifier, a type, and the requested site identifier. This does not prove that other
pages or sites follow the same contract.

The installed SDK has list and detail methods for networks and gateway, site, and network templates.
The local `site` schema names `routertemplate_id` and other template identifiers. No installed
organization module name contains `routertemplate`. Router template discovery remains unverified.
The installed site and organization SDK modules with `router` or `template` in their names expose
no function with both terms in its name. The local OpenAPI paths and operation identifiers have
no `routertemplate` match. These name checks do not exclude an operation with a different name.
The installed `getOrgTemplate` documentation identifies a WLAN template, not a router template.
The local API schema describes `routertemplate_id` and
`gatewaytemplate_id` as separate site fields used by gateways. Do not treat them as equivalent.
The derived gateway and site template schemas specify arrays.
For network templates, the GET description says list, but `Networktemplate` references the object schema `network_template`.
Earlier live GETs returned arrays. The reader accepts only bounded arrays and rejects a single object.
It cannot infer inheritance order, exclusive ownership, or a complete configuration from these observations.
The installed SDK omits the `resolve` query parameter when passed `False`. The local API contract
does not state its default. Do not claim that these calls return unresolved values.
The installed SDK can log a JSON response body on an HTTP error. The derived template reader
must not use a live SDK binding until the logging boundary prevents sensitive response disclosure.
Issue #5143 tracks this boundary.
The SDK uses different rules for its console and Python logger. A synthetic local check showed
that `console_log_level=0` disables its console output. The SDK passes `logging_log_level=0`
to `logger.setLevel`, where zero means `NOTSET`. The logger then inherits its parent level.
Do not treat that setting as proof that SDK logging is disabled.
The SDK uses one process-wide console and logger. Each `APISession` constructor can change their
levels for all sessions. The existing `SdkErrorMute` also changes the shared console and logger.
Neither mechanism isolates the logs of concurrent operators. A clone-specific logging boundary
must not depend on these shared settings.
For issue #5143, the operator process uses `PrivateReadSession.mist_get(uri, query=None)`.
The worker disables SDK output before login and again before each GET request.
The SDK still receives the original URI and query. The application process keeps its own logger settings.
The regression test restores verbose output before each synthetic 403 and 200 response with an error body.
Neither response exposes the request path or body in captured output.

For issue #5263, the isolated operator session overrides the private `_next_apitoken` SDK hook.
With mistapi 0.64.1, a password session has no API token to rotate after HTTP 429.
The override raises `RuntimeError`, which the SDK retry handler expects, instead of `IndexError`.
It preserves SDK token rotation when a token exists. Recheck this private contract for SDK updates.
This repair applies only to the isolated operator session, not to other SDK sessions.
Live GETs for derived gateway and network templates returned HTTP 200 and lists of objects for one site.
The derived site template method has synthetic coverage only.
Each returned object had a nonempty `id` and `org_id`, but none had `site_id` or `template_id`.
A second GET for each endpoint found unique UUID identifiers and matching organization identifiers
in every returned object. Neither response had a paging-total header or a next link.
These observations do not prove completeness, site ownership of each template, or that all
dependencies are present.
Earlier live GETs for the organization network and template lists returned HTTP 200, lists, and
paging headers. These single-page reads do not prove a complete inventory or its dependencies.

An organization topology list returned a site-scoped topology. Its organization detail GET returned
HTTP 404, but its site detail GET returned HTTP 200. That site response contained topology,
organization, and site identifiers, a switch list, and `for_site=true`. This observation does not
establish required fields for every response. See issue #5113.

The local OpenAPI 3.1 file identifies an array response for `listMspOrgs` and specifies no page parameters for that operation. It identifies page and limit parameters for `listOrgSites`. Its `site` schema includes `id` and `org_id`, but does not require either field. A site ownership check must reject a response that omits either identifier. These contracts do not establish that a list is a consistent snapshot.

The operator worker rejects an organization site list when a site UUID is invalid or duplicated.
It also rejects a site when `org_id` is absent or does not match the requested organization.
The check examines every returned row before the output limit. It does not prove a complete inventory.

The operator worker checks complete MSP organization discovery before a site read without a direct grant.
The discovery profile must identify the same operator as the verified worker session.
An incomplete discovery refuses the site read. A complete list that omits the organization also refuses it.
The MSP site read has an 80-second worker deadline and a 30-second parent reply allowance.
Direct organization reads retain the existing request deadline. Issue #5234 tracks this boundary.
MSP page consistency is not an atomic server snapshot. The live endpoint's pagination headers remain unverified.
The disconnected clone discovery reader checks each MSP organization page and its declared row count.
It refuses missing headers, a repeated ID, an inconsistent page, or an unsafe continuation.
It limits the page size to 1,000, the page count to 1,000, and the total to 100,000 organizations.
The limits bound local memory and requests. An MSP that exceeds a limit cannot complete discovery.
The local API description does not guarantee these headers. A missing header causes discovery to fail.
The reader remains unavailable to operators until the worker verifies each selected MSP and site.
For an MSP-only site read, the command checks all verified MSP grants.
It does not bind an organization to one selected MSP.

## Selected MSP reader

The local `GET /api/v1/self` response references `Admin`. Its `admin` schema lists `admin_id` without a required field list.
The operator login uses `id` and `email`. The schema does not prove that `admin_id` and `id` are interchangeable.
The separate campus reader requires a current `id` that matches the verified login UUID and a matching email.
If the response also supplies `admin_id`, the reader rejects a different UUID. It never substitutes one field for another.
This conservative rule can refuse a valid account. No live profile verified the identifier relationship.

The reader uses `getSelf`, `listMspOrgs`, `listOrgSites`, `getSiteInfo`, and `listSiteDevices` with `type="all"`.
Only the selected MSP list supplies organization membership. A direct role cannot replace it.
The reader repeats parent reads for each page. A failed check discards earlier pages.
The worker command table and session service still require integration with the sign-in changes in #5311.
The clone selection must establish that binding before it uses the site list as selection evidence.

The local OpenAPI description for `createOrgEvpnTopology` specifies a POST body and response but does not document a conditional-create parameter or a uniqueness guarantee. Its `build_vpn_topology` guidance mentions `overwrite=true`. The clone must not call that mode. The local contract does not establish a safe attachment method for an existing site or device.

The local `createSiteEvpnTopology` example also contains `overwrite=true`. The site settings endpoint uses PUT for changes. Neither contract documents an atomic, create-only attachment that preserves existing connectivity. Keep both paths blocked until their behavior is verified.

The local site settings schema includes management credentials, SSH keys, arbitrary variables, routing policies, and EVPN options. Do not log or persist the raw settings response. A clone plan needs an explicit field allowlist and a separate secret-handling design before it can process these fields.

## Unresolved write safety

Source inspection identified eight POST methods. The review did not send a POST request.
`createOrgEvpnTopology`, `createOrgGatewayTemplate`, `createOrgNetworkTemplate`, `createOrgNetwork`,
`createOrgService`, `createOrgServicePolicy`, and `createOrgSiteTemplate` take `org_id, body`.
`createSiteEvpnTopology` takes `site_id, body`. Each HTTP 200 response uses the corresponding detail schema.
The contracts list HTTP 400, 401, 403, 404, and 429, but not 409 or 412.
None of these SDK methods accepts a conditional create parameter. The SDK can retry a POST after HTTP 429.
On 2026-12-21, the owner accepted the concurrent write risk in issue #5065. A second GET cannot prevent a concurrent change.

The available API index does not prove atomic creation or name uniqueness. Local locking alone cannot protect against other clients.
Use a new unattached template, compare fresh inventory before submission, and verify the destination list and detail afterward.
The installed SDK loops over `_MAX_429_RETRIES + 1` attempts. The existing `SettingsRequestGuard` can limit this to one attempt.
Check the transport retry settings and prevent redirects during submission. Do not retry an uncertain result.

The local OpenAPI 3.1 file lists only the `org_id` path parameter for the create operations for
EVPN topologies, gateway templates, networks, and network templates. None documents a conditional
header. The check included parameters referenced from `components.parameters`. This absence does
not prove how the server handles concurrent requests.

An existing destination site or device may need a write to attach a fabric. Such a write conflicts with the requested prohibition on modifying existing resources. A safe create-only attachment must be proven before that path is enabled.

## Single derived source record

The site schema permits null for `networktemplate_id` and `gatewaytemplate_id`.
The site derived endpoints do not establish precedence between records.
Require one record and compare its complete settings with the organization detail when no direct assignment exists.
This verifies a template copy, not the effective configuration of a device.

## Switch profile creation

`deviceprofile_switch` and `device_switch` use the same `switch_networks` and `junos_other_ip_config` definitions.
The profile requires `name` and `type`. A switch network requires `vlan_id`. Gateway network arrays do not fit this schema.
The profile endpoint separates creation from assignment. Do not submit the switch router ID, management settings, or a site ID.
The API contract does not prove active forwarding. A successful profile read verifies stored settings only.

## Device identity and EVPN membership

The site role report alone cannot identify a lab switch without a MAC address.
An organization topology can also include a site switch. The private worker checks both scopes for a map.
The API numbers no peers in the inventory. The worker assigns peer numbers in the original topology order.
The operator chooses the corresponding lab IDs. Model counts cannot establish that relationship.
An absent membership does not establish available ports or authorize deployment.

## Site and profile order

A new site adds two assignments to the protected directory. Unattached profiles do not change those assignments.
Create the profiles first. Keep each verified profile ID for later checks in the same decision.
An independent rejection does not remove a successful action or permit the use of an existing template.

## Gateway device profiles

Separate allocations can differ when the routers add a secondary subnet. Use one allocation for the combined review.
Both types use `createOrgDeviceProfile`. The operation creates one profile per request, not an atomic group.

Gateway matching rules cannot carry separate router IDs or BGP policies. The Mist gateway profile schema supports both.
The SDK defaults to AP profiles. Request AP, switch, and gateway lists separately before each creation.
The device and profile schemas share the BGP, interface, network, and routing policy fields.
Use only translated Layer 3 network fields for local routing dependencies. This does not copy organization access controls.
Profile assignment requires a different operation. Do not call it.

## New site associations

The Mist `createOrgSite` request permits `name`, `networktemplate_id`, and `gatewaytemplate_id` together.
Use only these fields. The two identifiers must come from verified template creations in this review.
The worker must not use a site update, membership change, device assignment, or EVPN overwrite.
The API cannot prevent concurrent changes. The new site does not prove that a fabric operates.

## Routing policy terms

The Mist `sw_routing_policy_term` requires `name`. The gateway schema does not permit it.
The switch protocol list includes `evpn` instead of `aggregate`. Only the gateway supports network matches and continuation flags.
The local preference description stops at 4294967294, but its integer schema ends at 4294967295.
Use the common range of 1 through 4294967294. Do not resolve variables or change the order of an AS path.

## Gateway DHCP relay

The local OpenAPI schemas `gateway_template` and `device_gateway` reference `dhcpd_config`.
The `dhcpd_config_property` fields are `servers` and `serversv6`. The latter references the schema `dhcpd_config_servers6`.
The default IPv4 mode is `local`. The default IPv6 mode is `none`.
Require explicit modes to avoid an unintended local server. Option 54 applies only to IPv4.
Switch DHCP uses a different schema.

## Dual-stack allocation

`BatchRules` requires one pool and one protected inventory for each batch.
`BatchAddressMappingPlanner` reserves all source blocks before it assigns destinations in input order.
Separate IPv4 and IPv6 batches preserve both rules. The automatic source order places larger blocks first within each family.
The worker and the client check both pools before they add observed exclusions.
An unused pool can indicate a missing source range. Reject the review instead of ignoring that pool.

## Switch client isolation

The Mist `switch_network.isolation` description requires a unique `isolation_vlan_id`, a Juniper uplink device, and `inter_switch_link`.
The switch template does not prove the lab uplink or the link configuration. The worker must not copy an enabled flag alone.

## Switch DHCP snooping

The Mist OpenAPI schema `network_template.dhcp_snooping` refers to `dhcp_snooping`.
It permits four Boolean fields and a list of network names. It excludes additional fields.
The schema `dhcp_snooping_networks` limits the list to `all_networks` set to false.
An all-network rule could include unrelated lab networks. The planner requires an explicit list instead.
The template does not contain the live DHCP binding table.

## Direct use across lab sites

The same `listOrgSites` schema applies to the lab. A new template ID alone does not prove that the template remains unattached.
The list can show a new direct reference at a different site. Compare both fields without a detail request to each site.
An omitted field and indirect use remain unverified. Mist does not lock these observations during a submission.

## Direct use across source sites

The OpenAPI `listOrgSites` response uses `SitesArray`, then `sites`, then `site`.
The site schema permits nullable `networktemplate_id` and `gatewaytemplate_id` fields.
Use those fields for direct assignments only. A site list does not prove effective inheritance at other sites.
Reuse the selected site detail and derived reads. Do not request the configuration of each unrelated site.

## DNS and NTP inheritance

`getSiteSetting` reads `/api/v1/sites/{site_id}/setting`. The `site_setting` schema documents `org_id`, `site_id`, `dns_servers`, and `ntp_servers`.
Use this operation instead of `getSiteSettingDerived`. The latter adds account data that the inventory does not need.
The switch and gateway schemas document global DNS and NTP lists. The AP schema documents a global NTP list.
Both `ap_ip_config` and `junos_ip_config` document `dns`. Protect both global and interface hosts, regardless of precedence.

The Mist `network_template` and `gateway_template` schemas reference `dns_servers`, `dns_suffix`, and `ntp_servers` string arrays.
Only the gateway template documents `dnsOverride` and `ntpOverride`. Both have Boolean defaults of false.
The DNS schema gives precedence to interface settings. The NTP schema refers to site defaults.
Preserve explicit values only. A template does not establish the effective settings of a device.
The lab must not resolve a production server name to guess a mapping. Require a literal server address.

## Switch VRF loopback pools

Mist defines `evpn_auto_loopback_subnet` and `evpn_auto_loopback_subnet6` in `switch_vrf_instance`.
These IPv4 and IPv6 strings define address pools. They do not name a host or a route.
The schema gives no default pool for an omitted field. Do not insert a topology default into an instance.

## Switch aggregate routes

The Mist `switch_vrf_instance` and `device_switch` schemas include `aggregate_routes` and `aggregate_routes6`.
Neither the template root nor `gateway_vrf_instance` has these fields.
The `aggregate_route` schema accepts only Boolean `discard` and nullable unsigned 32-bit `metric` and `preference`.
The key is a destination prefix. A route does not prove ownership of the range.

## Destination organization EVPN scope

The `evpn_topology_switch` schema marks `router_id` as read-only. The `evpn_topology_switch_downlink_ips` list is also read-only.
The automatic pools do not establish the location of every explicit address. Protect these addresses without adding them to a creation request.
The `pods` list can restrict the pods that a core switch serves. The separate `pod` field does not replace that list.
The contract does not guarantee that downlink addresses and peer MAC addresses use the same order.

The [VMM measurements](https://github.com/jmorrison-juniper/vmm-topology-automation/blob/0a2b309ffd1387bba9a0faac12994d9c683c7ec2/specs/021-mist-evpn-vxlan/contracts/mist-lifecycle.md) used disposable vJunos switches.
The build with `overwrite=false` did not store the topology. The stored topology with `overwrite=true` changed each member.
The same measurements showed that opposite EVPN port roles determine routed link addressing. Two uplinks did not form a session.
The Mist `wired_port_config` map uses `junos_port_config` values. Compare explicit usage, aggregation, aggregate index, and ESI-LAG participation.
These fields do not prove which ports share a cable. Do not change the roles to correct a source design.
The Mist `evpn_topology_switch_config` schema also accepts `port_config`. The detail can supply member settings or a map keyed by MAC.
The address projection does not establish port equality. Neither origin alone proves the effective configuration.
The VMM workflow supplies routed VLAN addresses in `switches[].config.other_ip_configs`.
The Mist contract also permits overrides in `switch_configs` by MAC address. Neither observation establishes precedence over device settings.
The VMM `evpn_options` builder uses no `vs_instances` for its routed interface example.
The member and router interfaces can therefore establish network references independently of a virtual switch.
Gateway BGP `networks` and routing policy `matching.network` identify additional networks without an interface address.
The final routing validator requires each name. The allocator must visit these names before translation.
The installed SDK accepts `createSiteEvpnTopology(mist_session, site_id, body)`.
The Mist operation describes `overwrite` as the control for automatic application. The VMM measurements support a separate generation request.
This evidence does not guarantee identical behavior on each cloud. Verify the lab again after the request.

The Mist SDK sends `for_site` only for a nonempty value. Pass the string `false`, not a Boolean.
The OpenAPI list operation distinguishes `any`, `true`, and `false`. An organization topology must not name a site.
Use `getOrgEvpnTopology` only for an explicit organization scope. Never retry a failed read at another endpoint.
The separate site read remains necessary for site membership. Neither read proves active routing or connectivity.

## Template routing instances

The Mist OpenAPI `network_template` and `gateway_template` schemas reference `vrf_config.enabled` as a Boolean.
The `switch_vrf_instances` map uses network names. The `gateway_vrf_instances` map uses instance names.
Both instance schemas support an ordered list of local networks.
Only the switch schema supports `extra_routes` and `extra_routes6` in an instance. Each route requires one `via` for this workflow.
Do not infer an aggregate, multicast setting, or EVPN loopback pool from these routes. Reject unsupported fields.

## Gateway interface evidence

The local Mist OpenAPI schemas `gateway_template` and `device_gateway` both reference `gateway_ip_configs`.
`deviceprofile_gateway` uses the same schema. One entry permits both `ip` and `ip6` with independent modes and masks.
Each key names a network. `gateway_ip_config_property` defines the assignment mode, address, mask, and optional IPv4 `secondary_ips`.
The API examples permit secondary addresses in other subnets. Each explicit prefix supplies its own boundary for translation.
An interface does not establish a new allocation. A device interface also requires an exact match in the reachable fabric.
The worker does not infer effective device settings from an assigned template.

## Reference designs

The comparison uses the Layer 3 eBGP exit in Juniper's *Campus Fabric WAN Router Integration* JVDE (2026-05-22).
The MX example uses private WAN AS numbers below 65000, a 90-second group hold time, and a BFD multiplier of 3.
Compare the two supplied IPv4 external gateway groups with this example only. Do not infer the device model or its role.
An omitted or null value gives no evidence. A group timer does not establish a negotiated peer timer.
Report differences separately after translation. Never insert a missing value or change an AS number to match the example.
No configuration preview proves an established BGP session or an active route.

Use the local campus fabric and WAN integration skills only to report evidence-backed deviations. Do not transform the source topology to match a reference design. If a design cannot be assessed, report that limitation.

## VMM prior art

The VMM repository's address claims group prefixes by collision domain and IP version. They reject noncanonical prefixes and overlaps. Its Mist preflight rejects malformed or incomplete inventory and sets `apply_allowed` to false. These are useful design precedents, not proof of safe destination writes.

Its [fabric planner](https://github.com/jmorrison-juniper/vmm-topology-automation/blob/2a80ccb8a8cd7e15b267fae0b1468aa3f6ad51d7/framework/src/vmm_topology/domain/designer_fabric.py) also includes implicit Mist pools in overlap checks. The local OpenAPI schema
documents defaults for some EVPN subnets. An omitted source field is not proof that no subnet is
used. The current options preview does not resolve implicit defaults or establish their live
applicability. Block dependent writes until effective source and destination pools are verified.

For each existing lab site topology, the switch review reserves these possible defaults from `evpn_options` and `evpn_options_underlay`:

| Purpose | IPv4 | IPv6 |
| - | - | - |
| Loopback | `172.16.192.0/24` | `fd33:ab00:2::/64` |
| Router ID | `172.16.254.0/23` | No documented default |
| Underlay | `10.255.240.0/20` | `fd31:5700::/64` |

The IPv6 router ID example is not a default. Protect explicit values for both families.
The review does not add default settings to a source template or claim that a lab uses them.

The examined VMM revision is `2a80ccb8a8cd7e15b267fae0b1468aa3f6ad51d7`. See its [allocation model](https://github.com/jmorrison-juniper/vmm-topology-automation/blob/2a80ccb8a8cd7e15b267fae0b1468aa3f6ad51d7/framework/src/vmm_topology/domain/allocations.py) and [Mist preflight](https://github.com/jmorrison-juniper/vmm-topology-automation/blob/2a80ccb8a8cd7e15b267fae0b1468aa3f6ad51d7/framework/src/vmm_topology/application/mist_preflight.py).
