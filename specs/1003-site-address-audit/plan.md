# Implementation Plan: Site Address Audit from CSV

**Branch**: `1003-site-address-audit` | **Date**: 2026-06-29 | **Spec**: [spec.md](./spec.md)
**Input**: Feature specification from `specs/1003-site-address-audit/spec.md`

## Menu 195 revision (#5696)

Use the registered handler to distinguish a CLI invocation from an interactive invocation.
Resolve the [browser policy](contracts/cli-contract.md) before the engine creates the audit context.
Use the same decision for browser connection and row resolution. Never change the process environment.
Keep browser and non-browser [cache keys](contracts/geocoding-cache-contract.md) separate without a schema change.
Exercise real dispatch and a temporary database with synthetic addresses. Replace Mist, browser, and Nominatim calls in the tests.

## Audit and operator review

Menu 195 matches CSV rows to Mist inventory by serial. Only an unknown serial can use fuzzy matching.
For business evidence, try the keys in FR-005a order. Stop at the first unique row.
Use the same uniqueness check for each key. Log the outcome but never the key.
Read SNMP settings for matched sites. Compare internal hints before street validation and optional browser resolution.
Count final classifications after the duplicate check. Keep [counters](data-model.md#auditcounters) local to the run.
Display private columns only on the operator terminal. Send the totals to the portal.
Neither the audit nor the CSV save changes Mist. The separate correction review in #561 requires batch and site approval.
Distinguish an empty list from a failed read. Use neither list if one fails. Keep every valid input row in the report.
After approval, read the current site. Check the status, ID, and reviewed address before creating a copy for the update.
Use one safe failure description for the diagnostic log, operator notice, and correction report.
Test refusal and failure with synthetic identifiers and simulated responses. Preserve the private report columns.
Force a browser failure and a resolver failure that include private text. Check all diagnostic levels.
Exercise SQLite failures and browser cleanup separately. Keep the existing profile recovery notice.
Refuse a stale review without an update. Preserve all other fields from the fresh read.
During matching, log the strategy and reason without serials, streets, or site IDs.
Validate each site settings response before SNMP enrichment. Cache an unavailable result only for this run.
Use a simulated SDK and the real portal worker to compare the saved report with the public and debug messages.

## Queued portal inputs (#5707)

Use the same file list for validation and the automatic primary choice. Do not add a form control for a single file.
If the list is empty, refuse the submission before the portal creates a run.
The worker must match each named answer to a current file. A fixed answer cannot change on a retry.
Stop on a missing file before Mist access. Keep numeric retries and automatic selection in the terminal.
The two readers report counts and skip reasons without the file names or the rejected fields.
If a file read fails, give the worker a public error instead of the operating system path.

Technical approach is constrained by a verified fact: **Mist exposes no geocoding
REST endpoint** (`/api/v1/utils/geocoding` is absent from the `mistapi` SDK and
both OpenAPI specs). All resolution is therefore internal-first, then free
external validators, never a paid or non-existent API.

## Technical Context

**Language/Version**: Use the Python version and SDK constraints in `pyproject.toml`.
**Primary Dependencies**: `mistapi` (sole Mist API interface), `requests`,
`prettytable`, `python-dotenv`, `tqdm` (all already in `requirements.txt`);
`playwright` (already a repo dev/e2e dependency) for the optional Tier 3.
**Optional dependencies with local import checks**:
`rapidfuzz` (fuzzy site match), `usaddress-scourgify` (address normalization).
**Storage**: SQLite `geocoding_cache` table inside the existing
`data/mist_data.db` (additive, `CREATE TABLE IF NOT EXISTS` + `INSERT OR REPLACE`).
Output CSV written to `data/`.
**Testing**: Run the [synthetic walkthrough](quickstart.md) and the menu 195 portal worker and Chromium tests.
**Target platforms**: Windows, macOS, and Linux, including the Podman deployment.
**Interfaces**: The direct CLI, interactive menu, and Operations portal use the same engine.
**Performance goals**: With a warm cache, save 500 sites in under 15 minutes and 200 rows in under 30 seconds.
Compare cold and warm times for the fivefold speed target. Preserve the Nominatim limit of one request per second.
**Constraints**: No paid services. Do not write to Mist during the audit or from the portal.
Apply FR-011 and FR-017 to the separate terminal correction review.

## Constitution Check

The initial design used constitution v1.4.0. These checks distinguish the design from measured implementation results.

| # | Principle | Status | Evidence in this plan |
|---|-----------|--------|-----------------------|
| I | Structure | Partial | The existing package exceeds five modules. See Complexity Tracking. |
| II | Classes | Design | The engine passes records from `models.py` to the matching, review, and reporting classes. |
| III | Safety | Tested | T022, T035, T037, and T038 exercise refusal paths with simulated requests. |
| IV | Deployment | Check each revision | T032 records local checks. The pull request records remote checks. |
| V | Diagnostics | Tested | T036 and T039 check public worker messages and logs. |
| VI | Inline comments | Reviewed | T043 covers 14 modules. The scan checks comment presence. The manual review checks intent. |
| VII | Action logs | Reviewed | T043 checks action messages and ASCII templates. T036, T039, and T042 check private values. |

## Project Structure

### Documentation (this feature)

```text
specs/1003-site-address-audit/
|-- spec.md              # Approved feature spec (input)
|-- plan.md              # This file
|-- research.md          # Phase 0 output: decisions, OQ resolutions, tier design
|-- data-model.md        # Phase 1 output: dataclasses + geocoding_cache schema
|-- quickstart.md        # Phase 1 output: operator run + dev verification guide
|-- contracts/           # Phase 1 output: class + CLI + cache + UI-selector contracts
|   |-- cli-contract.md
|   |-- class-contracts.md
|   |-- geocoding-cache-contract.md
|   `-- ui-geocoder-contract.md
`-- tasks.md             # Phase 2 (created by /speckit.tasks, NOT here)
```

### Source Code (repository root)

```text
src/mist/resources/site/address_audit/
|-- __init__.py                  # Exports AddressAuditEngine for menu registration
|-- models.py                    # AddressRow, MatchedSite, ResolverResult, AuditResult, AuditCounters
|-- csv_ingester.py              # CSVAddressIngester  -- parse & sanitize tab-delimited input
|-- business_authority_ingester.py # Read the optional business address file.
|-- perf.py                      # Measure each audit phase.
|-- suite_patterns.py            # Share the suite expressions.
|-- site_matcher.py              # SiteMatchingEngine  -- serial -> site_id; rapidfuzz fallback
|-- snmp_enricher.py             # SNMPLocationEnricher -- snmp_location + snmp_config.location
|-- address_resolver.py          # AddressResolver     -- Tier 1 internal + Tier 2 Nominatim + cache
|-- ui_geocoder.py               # MistUIGeocoder reads optional dashboard suggestions.
|-- audit_engine.py              # AddressAuditEngine  -- orchestrator + menu entry point
|-- comparison_display.py        # ComparisonTableRenderer -- prettytable build/print + post-table prompt
|-- audit_reporter.py            # AddressAuditReporter -- timestamped CSV save to data/
`-- address_corrector.py         # AddressCorrector handles the private review.

MistHelper.py                    # Register menu 195 and the browser option.
web_portal/services/operation.py # Validate and bind the submitted file choices.

tests/unit/site/address_audit/   # NEW unit tests
|-- test_csv_ingester.py
|-- test_site_matcher.py
|-- test_snmp_enricher.py
|-- test_address_resolver.py
|-- test_audit_engine.py
|-- test_comparison_display.py
`-- test_audit_reporter.py

tests/integration/site/address_audit/test_geocoding_cli.py
tests/e2e/web_portal/test_issue_4053_runtime_controls.py
```

**Reused existing assets (do NOT reinvent)**:
- `src/foundation/support/utils/address_utils.py` -> `NominatimValidator` (Tier 2 street validation),
  `AddressUtils` (normalization/parse), `AddressValidationConfig`.
- `src/foundation/support/utils/input_utils.py` -> `InputUtils.safe_input()`.
- `site_matcher.py` and `address_utils.py` check optional imports locally.
- `data/mist_data.db` (additive table only).

**Structure decision**: Keep the audit logic and its data records in `src/mist/resources/site/address_audit/`.
The CLI and portal share the registered handler and the operator output controls in `InputUtils`.

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|--------------------------------------|
| The audit package has 13 modules plus `__init__.py`. | Separate modules isolate resolution, presentation, and correction. | Reuse the existing data model for counters instead of adding a module. |
| The existing `specs/` and `changelog.d/` folders exceed five children. | The historical record predates managed routes. Each release note needs a unique name. | Edit the existing record. Add only the seven required release notes to `changelog.d/`. |
| Three resolution sources | Nominatim checks streets but cannot reliably supply suites. | Compare local evidence first. Apply the browser policy in FR-006a only to eligible rows. |

### Separate structural work

Keep the existing specification path until the managed route migration updates its references.
At release, consolidate the seven fragments into the released history and remove only the published fragments.
Do not add a new audit package to the existing site directory.

The method counts increased for `AddressAuditEngine` (75 to 81), `InputUtils` (8 to 10),
`AddressCorrector` (10 to 11), and `BusinessAuthorityIngester` (10 to 12).
`MatchedSite` now has seven fields instead of six. The extra field distinguishes an unknown serial from an unassigned device.
These changes do not resolve the existing class size violations.

For the next structural change, group the input and matching code in place of existing direct modules.
Separate file selection, list verification, and result counting from the engine.
Move the terminal review, correction failure, and unique match decisions into small classes with explicit records.
Group the match strategy, confidence, and reason in a single decision record.
Compare the member counts and run the menu and portal tests before each move.

## Open Questions Carried Into Tasks (non-blocking)

- **OQ-001**: Apply FR-006a before browser access. The operator signs in when a new browser needs authentication.
- **OQ-002**: Use the [browser contract](contracts/ui-geocoder-contract.md) for selector changes. Apply FR-013 after a failed lookup.
- **OQ-003**: #561 introduced a separate correction review. See [the class contract](contracts/class-contracts.md).
- **PLAN-001**: #552 registered menu 195. Keep the `interactive_safe` category.
