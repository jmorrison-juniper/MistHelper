# Research: Campus Fabric Clone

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

## Mist SDK candidates

The repository index `scripts/menu_api_map/reference/sdk_index.json` lists candidate methods. Their installed signatures, schemas, and guarantees remain unverified.

| Scope | Candidate methods |
| - | - |
| MSP organizations | `api.v1.msps.orgs.listMspOrgs`, `searchMspOrgs`, `getMspOrg` |
| Sites | `api.v1.orgs.sites.listOrgSites`, `searchOrgSites`, `api.v1.sites.sites.getSiteInfo` |
| EVPN topologies | `api.v1.orgs.evpn_topologies.listOrgEvpnTopologies`, `getOrgEvpnTopology`, `createOrgEvpnTopology` and site equivalents |
| Networks | `api.v1.orgs.networks.listOrgNetworks`, `createOrgNetwork` |
| Gateway templates | `api.v1.orgs.gatewaytemplates.listOrgGatewayTemplates`, `getOrgGatewayTemplate`, `createOrgGatewayTemplate` |
| Network templates | `api.v1.orgs.networktemplates` methods |
| Site templates | `api.v1.orgs.sitetemplates.listOrgSiteTemplates` |

Switch template and routing policy coverage is not yet established. The organization clone endpoint is not a safe substitute without source-write and destination-conflict evidence.

The installed `mistapi` 0.64.1 exposes `listMspOrgs(mist_session, msp_id)`, `listOrgSites(mist_session, org_id, limit, page)`, and `getSiteInfo(mist_session, site_id)`. It also exposes `createOrgEvpnTopology`, `createOrgNetwork`, and `createOrgGatewayTemplate`, each with `mist_session`, `org_id`, and `body` parameters. The EVPN create implementation calls `mist_post` without a conditional-create parameter. This inspection does not establish server-side uniqueness or isolation guarantees.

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
The local OpenAPI file lists site-level derived gateway and network template GET endpoints.
The installed SDK exposes `listSiteGatewayTemplatesDerived(mist_session, site_id, resolve=None)`
and `listSiteNetworkTemplatesDerived(mist_session, site_id, resolve=None)`. Their response
semantics and use for dependency discovery remain unverified. Neither identifies a separate
router-template endpoint.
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
One live GET for each derived endpoint returned HTTP 200 and a list of objects for one site.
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

The available API index does not prove atomic create-if-absent behavior, name uniqueness, or isolation from existing sites. A recheck alone cannot prevent an external concurrent write. Each resource adapter must prove a server-side guarantee or remain disabled. Local locking alone cannot protect against other clients.

The local OpenAPI 3.1 file lists only the `org_id` path parameter for the create operations for
EVPN topologies, gateway templates, networks, and network templates. None documents a conditional
header. The check included parameters referenced from `components.parameters`. This absence does
not prove how the server handles concurrent requests.

An existing destination site or device may need a write to attach a fabric. Such a write conflicts with the requested prohibition on modifying existing resources. A safe create-only attachment must be proven before that path is enabled.

## Reference designs

Use the local campus fabric and WAN integration skills only to report evidence-backed deviations. Do not transform the source topology to match a reference design. If a design cannot be assessed, report that limitation.

## VMM prior art

The VMM repository's address claims group prefixes by collision domain and IP version. They reject noncanonical prefixes and overlaps. Its Mist preflight rejects malformed or incomplete inventory and sets `apply_allowed` to false. These are useful design precedents, not proof of safe destination writes.

Its [fabric planner](https://github.com/jmorrison-juniper/vmm-topology-automation/blob/2a80ccb8a8cd7e15b267fae0b1468aa3f6ad51d7/framework/src/vmm_topology/domain/designer_fabric.py) also includes implicit Mist pools in overlap checks. The local OpenAPI schema
documents defaults for some EVPN subnets. An omitted source field is not proof that no subnet is
used. The current options preview does not resolve implicit defaults or establish their live
applicability. Block dependent writes until effective source and destination pools are verified.

The examined VMM revision is `2a80ccb8a8cd7e15b267fae0b1468aa3f6ad51d7`. See its [allocation model](https://github.com/jmorrison-juniper/vmm-topology-automation/blob/2a80ccb8a8cd7e15b267fae0b1468aa3f6ad51d7/framework/src/vmm_topology/domain/allocations.py) and [Mist preflight](https://github.com/jmorrison-juniper/vmm-topology-automation/blob/2a80ccb8a8cd7e15b267fae0b1468aa3f6ad51d7/framework/src/vmm_topology/application/mist_preflight.py).
