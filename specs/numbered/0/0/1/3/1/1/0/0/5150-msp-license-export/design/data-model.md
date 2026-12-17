# Data model: MSP organization license history export

## Selection

| Field | Type | Rule |
| - | - | - |
| `mode` | `"all"` or `"selected"` | `all` when the operator gives no selection. `selected` for any explicit list. |
| `requested_ids` | list of strings | Each ID is non-empty and unique. An explicit empty list is an error. |
| `exported_ids` | list of strings | Each ID appears in discovery. Order follows discovery. |

## Organization record (snapshot entry)

| Field | Type | Source |
| - | - | - |
| `org_id` | string | Discovery |
| `name` | string | Discovery. Falls back to `org_id`. |
| `source` | `direct` or `msp` | Discovery |
| `manifest` | object | Built by the collector |
| `entitled` | object of integers | `summary` response root `entitled` |
| `summary` | object of integers | Root `summary` (current consumption) |
| `usages` | object of integers | Root `usages` |
| `fully_loaded` | object of integers | Root `fully_loaded` |
| `licenses` | list of subscription records | Root `licenses` |
| `amendments` | list of amendment records | Root `amendments` |
| `site_usage` | list of site records | `getOrgLicensesBySite` response |
| `raw_summary` | object | Complete root response, unchanged |

## Manifest

Each source has one entry: `summary` and `site_usage`.

| Field | Type | Meaning |
| - | - | - |
| `status` | `ok`, `failed`, or `not_requested` | Read result. `not_requested` marks a source skipped by an error earlier in the run. |
| `http_status` | integer or null | HTTP status from Mist |
| `error` | string or null | Generic operator text. Never an exception string. |
| `record_counts` | object | Counts per record type. A zero count with `ok` means the source is empty. |
| `complete` | boolean | `true` when the status is `ok` and the response has no next page. |

Each organization also has `complete`. It is `true` only when every source is `complete`.

## Subscription record

Mist fields are kept unchanged. The collector adds these derived fields only when the key is absent:

| Derived field | Source field |
| - | - |
| `start_time_utc` | `start_time` |
| `end_time_utc` | `end_time` |
| `created_time_utc` | `created_time` |
| `modified_time_utc` | `modified_time` |

Each derived value is an ISO 8601 UTC string, for example `2026-12-16T00:00:00Z`. A missing or
non-integer epoch gives `null`.

## Snapshot

| Field | Type | Meaning |
| - | - | - |
| `schema_version` | integer | `1` |
| `generated_at_utc` | string | ISO 8601 UTC |
| `source_attribution` | string | The attribution line used by the existing comparison |
| `history_scope` | object | `basis: current_snapshot` and a `note` text |
| `selection` | object | `mode`, `requested_count`, `exported_count` |
| `organizations` | list | Organization records in discovery order |
| `discovery_errors` | list | Discovery failures with status and generic error text |

## CSV long form

One row for each fact. Column order is fixed:

`record_type, org_id, org_name, org_source, record_id, subscription_id, mist_order_id, license_type,
quantity, remaining_quantity, start_time_utc, start_time_epoch, end_time_utc, end_time_epoch,
created_time_utc, modified_time_utc, metric, value, status, error, raw_json`

| `record_type` | One row per | Filled columns |
| - | - | - |
| `export` | Snapshot | `raw_json` (snapshot metadata without organizations) |
| `organization` | Organization | `org_*`, `status`, `error`, `raw_json` (manifest and complete raw summary) |
| `subscription` | Item of `licenses` | Subscription fields, `raw_json` |
| `amendment` | Item of `amendments` | Amendment fields, `raw_json` |
| `entitled` | Type in `entitled` | `license_type`, `value` |
| `summary` | Type in `summary` | `license_type`, `value` (current consumption) |
| `usage` | Type in `usages` | `license_type`, `value` |
| `fully_loaded` | Type in `fully_loaded` | `license_type`, `value` |
| `site_usage` | Item of site usage | `record_id`, `raw_json` |

Every row carries `raw_json`. For a `subscription` row it holds the complete record. For an
`organization` row it holds the manifest and the complete `raw_summary`, including malformed values.
The round trip reads `raw_json` back into the source value.

## Validation rules

- An organization ID must come from the discovery result.
- A name cell that starts with `=`, `+`, `-`, `@`, tab, or carriage return receives a leading apostrophe.
- A file name must match `mist_org_license_history_\d{8}T\d{6}Z_[0-9a-f]{8}\.(json|yaml|csv)`.
