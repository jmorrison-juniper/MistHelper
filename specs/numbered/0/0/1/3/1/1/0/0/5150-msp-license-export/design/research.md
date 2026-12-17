# Research: MSP organization license history export

Each fact below names its source. A fact without a checked source is marked `unverified`.

## R1. Mist endpoints for license history

| Need | Endpoint | mistapi function | Verb | Source |
| - | - | - | - | - |
| Entitlement, subscriptions, amendments, consumption, and usages for one org | `/api/v1/orgs/{org_id}/licenses` | `getOrgLicensesSummary` | GET | OpenAPI `getOrgLicensesSummary`, response `license`. Checked in `documentation/mist-api-openapi31json.json`. |
| Site-level license use for one org | `/api/v1/orgs/{org_id}/licenses/usages` | `getOrgLicensesBySite` | GET | OpenAPI `getOrgLicensesBySite`, response `usage_org_licenses`. |
| Accessible organizations for an MSP | `/api/v1/msps/{msp_id}/orgs` | `listMspOrgs` | GET | Existing `OrganizationAccess._msp_organizations`. |
| Profile and MSP grants | `/api/v1/self` | `getSelf` | GET | Existing `OrganizationAccess.discover`. |
| Per-MSP subscription listing (not used here) | `/api/v1/msps/{msp_id}/licenses` | `listMspLicenses` | GET | Existing menu 238 MSP path. |

The license summary schema holds these root fields: `licenses`, `amendments`, `entitled`, `summary`,
`usages`, and `fully_loaded`. The `license` schema sets `additionalProperties: false`. The live
server can still send extra fields, so the export keeps every returned key.

## R2. Subscription record fields

From the OpenAPI `license_sub` schema: `id`, `subscription_id`, `order_id`, `org_id`, `type`,
`quantity`, `remaining_quantity`, `start_time`, `end_time`, `created_time`, `modified_time`.
Epoch fields are integers. `order_id` is the sales order number that the operator asked for.

## R3. Order data

The OpenAPI `license_sub` schema has `order_id`. The reference
`04-subscriptions-and-orders/03-subscription-scope-activation-status-and-orders.md` describes the
Orders page in the portal, but it does not name an API endpoint for orders. This feature does not
call an order endpoint. It exports `order_id` from each subscription record. Each order's detail
is outside the endpoint set and is recorded as a remaining task.

## R4. History limit

The summary endpoint returns the current subscription and amendment records. No parameter selects a
past date. The export labels the basis `current_snapshot` and explains that past states are not
reconstructed. This limit comes from the endpoint contract. It is not a defect.

## R5. Existing prior art

- `src/interfaces/portals/licensing_comparison/api.py` provides `MistApiRequester`,
  `OrganizationAccess`, and `ServiceContext`. The requester paces each call and retries one HTTP 429.
- `service.py` validates selected IDs against discovery and returns HTTP 403 for an unknown ID.
- `export.py` neutralizes formula prefixes with a leading apostrophe. The feature reuses the same rule.
- `routes.py` reads the shared session from `current_app.config["APISESSION"]`.
- `tests/integration/web_portal/licensing_comparison/` holds four suites. `tests/e2e/web_portal/licensing_comparison/`
  holds three e2e suites and a conftest. `tests/unit/export/` holds the MSP exporter, the license
  export utility, and an org license status test. `tests/integration/test_menu_org_license_async_claim_status.py`
  and `tests/unit/marvis/standalone/mist/resources/org/test_org_license_async_claim_status.py` cover
  the claim status path.
- `MSPLicenseExporter.licenses()` (menu 238) reads only MSP licenses through `listMspLicenses`.
- Menu 308 and the subscription-expiry report cover a cross-organization view that filters on expiry.
  They do not select organizations or export raw records. This feature does not change them.
- Menus 42, 43, and 271 read one organization. They do not export all selected organizations.

## R6. Rate limits and pacing

`MistApiRequester.request` calls `RateLimitingUtils.get_rate_limited_delay` before each call. On HTTP
429 it waits 60 seconds once and retries once. The feature keeps this behavior by calling the
requester for every SDK call.

## R7. Installed SDK

Installed package path: `.venv\Lib\site-packages\mistapi`, version 0.64.1. The four functions used
here exist in the installed package with the signatures used by the portal code. The contract test
checks each name.

## R8. Output and path rules

- `DataBrowserService.resolve_safe_path` confines a download to the data directory.
- The existing CSV path in `export.py` uses `DataExporter.write_with_format_selection` with
  `api_function_name=None`. That path mirrors nothing to SQLite or ArangoDB. This feature writes
  three files directly and keeps the same confinement, because the three formats need one snapshot.
- Runtime data directory for the CLI is `data/`, which `DataExporter` also uses.

## R9. Open items

- The live shape of `getOrgLicensesBySite` is not checked against a tenant. Mocks use the schema name.
- `listMspOrgs` has no pagination parameter. A tenant with more organizations than one response
  allows is not checked.
- Playwright browser tests need a local browser runtime. The task list records whether the run happened.
