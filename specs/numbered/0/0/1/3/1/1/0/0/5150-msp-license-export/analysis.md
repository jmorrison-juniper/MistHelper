# Analysis: MSP organization license history export

This analysis checks the spec, the plan, the tasks, and the code against each other. It lists what
passed, what changed during the work, and what is still open.

## Coverage of functional requirements

| Requirement | Status | Evidence |
| - | - | - |
| FR-001 mode prompt for every grant count | Verified | `TestOrganizationModeForEveryGrantCount` |
| FR-002 discovery through `OrganizationAccess` | Verified | Code path in `service.py`. Discovery tests in `test_license_history_service.py`. |
| FR-003 default all | Verified | `test_missing_selection_means_every_discovered_organization` |
| FR-004 explicit empty refused | Verified | `test_explicit_empty_selection_is_refused_not_widened` |
| FR-005 unknown ID refused with 403 | Verified | `test_unknown_organization_is_refused_with_403` and route test |
| FR-006 zero requests for excluded organizations | Verified | `test_deselected_organization_receives_zero_license_requests` and route test |
| FR-007 summary read | Verified | Collector calls `getOrgLicensesSummary` once per selected organization |
| FR-008 site usage read | Verified | Collector calls `getOrgLicensesBySite` once per selected organization |
| FR-009 unknown fields preserved | Verified | `test_unknown_nested_fields_survive_json_and_yaml` |
| FR-010 lossless CSV | Verified | `test_csv_round_trip_restores_each_subscription` |
| FR-011 one snapshot for three formats | Verified | `test_all_three_formats_come_from_one_run` |
| FR-012 organization row kept | Verified | `test_empty_organization_keeps_its_row` |
| FR-013 failed and empty distinct | Verified | `test_failed_and_empty_sources_stay_distinct` |
| FR-014 UTC text and raw epoch | Verified | `test_utc_text_is_added_and_raw_epoch_kept` |
| FR-015 history scope stated | Verified | `history_scope` in the snapshot. The JSON and YAML outputs include it. |
| FR-016 consumption not a time series | Verified | Snapshot labels consumption as current. |
| FR-017 formula safety | Verified | `test_formula_leading_name_is_neutralized` |
| FR-018 files only in the data directory | Verified | `_contained_target` and `resolve_download` |
| FR-019 generated names only for download | Verified | `test_other_names_return_404` |
| FR-020 GET only | Verified | Four SDK functions, all GET in the OpenAPI file |
| FR-021 SDK only | Verified | No direct HTTP in the new code |
| FR-022 shared pacing and retry | Verified | Collector uses `MistApiRequester` |
| FR-023 EOF and interrupt safe | Verified | `test_eof_at_confirmation_cancels_the_export` |
| FR-024 stable test IDs | Verified | Browser tests use `data-testid` controls |
| FR-025 no secret in logs | Partly verified | Upstream test checks the picker path. The new code logs no token. |
| FR-026 no new dependency or server | Verified | `pyyaml` was already pinned |
| FR-027 picker behavior unchanged | Verified | Picker assertions pass with the new mode prompt answered by context |

## Changes made during the work

- The first design added a mode prompt in front of menu 238. Upstream commit `741a5d432` added the
  MSP picker. A later round moved the organization option into the picker as option `a`. That left
  sessions with one or no MSP grant without an organization path.
- The final design uses a mode prompt before the picker. It runs for zero, one, and several MSP
  grants. The default answer keeps the legacy MSP export. Upstream picker tests answer the prompt by
  context. The picker's own assertions are unchanged.
- Reviewer defects fixed in this round, each with a regression test:
  1. A non-object record in a license array now fails the summary, reports a skipped count, and keeps
     the raw value. Raw counts still equal the source array length.
  2. The CSV organization row now carries the complete `raw_summary`, so malformed known sections
     and unknown root keys both restore from the CSV text.
  3. The CLI export always receives the previewed IDs. A newly discovered organization is never read.
     An organization removed after the preview refuses the export.
  4. The export script handles network failures, non-JSON responses, and non-OK responses. It clears
     old download links first and restores the export button in a `finally` block.
  5. The discovery script checks HTTP status and reports `errors`. Failed discovery shows an error,
     partial discovery shows a warning, and the page does not claim a complete list.
- The download guard does not use `DataBrowserService.resolve_safe_path`. That guard only allows
  `.csv`, `.db`, `.sqlite`, `.log`, and `.json`. YAML would be refused. The file guard checks the
  generated name pattern and the real parent directory instead.
- Module-level imports were moved into the menu hand-off method, so the symbol gate reports no
  module-level name change.

## Prerequisite evidence from the parent

The parent reports that the spec route repair passed 46 guard tests with one POSIX skip. The route
validator uses a non-empty `$entry.LinkType` instead of `ResolveLinkTarget`, because Windows
PowerShell 5.1 lacks that method. The parent reports focused tests of 5 passed. The parent also
reports a test-quality preflight that passed. This feature did not change those files.

## Gaps and risks

1. **Live menu flow.** The mode prompt runs for zero, one, and several grants. Unit tests cover each
   grant count through the real menu entry point. A live terminal and SSH check remains open (T034).
2. **Sales order identity.** The source field is `order_id` on the subscription record. The export
   labels it as a Mist order identifier. The source does not prove that it equals a sales order
   number. No order data came from another endpoint.
3. **Live tenant shape.** `getOrgLicensesBySite` has a list shape in the OpenAPI schema name only.
   The tests use mocks. A tenant check is open (T059).
4. **Pagination.** `listMspOrgs` has no page parameter in mistapi 0.64.1. A tenant with a long list
   is not checked.
5. **Generated docs.** Upstream commit `741a5d432` changed generated endpoint docs. The working tree
   regenerates them from the current code. The parent must regenerate after the isolated rebase.
6. **Structure rule.** The history package holds five behavior modules and its initializer.
   The console lives in the parent export package. The package ratchet passes without baseline changes.
7. **Browser runtime.** The history browser suite passes in Chromium, including operations-menu navigation and error recovery.

## Test isolation issue #5164

GitHub issue #5164 records the `MistHelper.menu_actions` AttributeError seen in a combined run of the
licensing, SDK, portal, and menu-number guards.
The debugger identified a bcrypt/PyO3 repeated-initialization error during entry-module import.
Dotted coverage-source initialization triggers the dependency import before test collection.
Filesystem-scoped coverage avoids the eager package import.
After the package correction, the combined selection passed: 190 passed and one skipped.
History-package coverage is 95.94 percent.
No menu declaration or assertion changed to hide the failure.

## STE exception

The STE linter reports one sentence-length error, in `spec.md`. It is the verbatim user request in the
`Input` line. The rules forbid changing quoted text, so the sentence stays as the user wrote it.

## Final local evidence

- Full Ruff, Black, and configured mypy pass. Mypy examines 914 source files.
- History coverage is 95.94 percent. Pylint scores 9.91. Vulture reports no finding.
- Full pydocstyle passes. Interrogate reports 99.7 percent. The dependency audit reports no known vulnerability.
- Full Windows shards expose baseline issues #5154, #5155, and #5156. They do not pass.
- The committed changed-scope ratchet checks seven files with zero new findings.
- The full ratchet checks 1299 files with 384 baseline findings and zero new findings.
- No live Mist call or SSH tenant validation occurred. Only live writes are forbidden.

## Package structure correction

Issue #5169 records the rejected initial layout.
The export implementation now occupies its package initializer without executable changes.
The console and history modules sit below that package.
The existing export module identity and logger name remain unchanged.
No baseline value changed.

The full guardrail continuation found a missing canonical path in the symbol-preservation guard.
Issue #5172 records the failure and its repair.
The guard now maps the former export file to the content-identical package initializer.
All 20 guard tests pass.
The guard examines 930 modules, 16118 baseline symbols, and 69 package-data files.
No symbol waiver or baseline change was necessary.
