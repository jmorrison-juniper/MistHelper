# Tasks: MSP organization license history export

Status key: `[x]` means a command in this session passed. `[ ]` means the task is open.
Each `[x]` task names its evidence.

## Phase 1: Specification

- [x] T001 Write `spec.md` with user stories, requirements, and success criteria. Evidence: file present.
- [x] T002 Write `design/checklists/requirements.md`. Evidence: file present.
- [x] T003 Write `plan.md`, `design/research.md`, `design/data-model.md`, `design/quickstart.md`, and `design/contracts/`. Evidence: STE scores 97 to 99 in `ste-linter`.
- [x] T004 Read the upstream picker from `origin/main` (commit `741a5d432`, issue #5030) and align the design. Evidence: `git show` output in this session.

## Phase 2: Selection and collection

- [x] T010 Implement `OrganizationSelector` with the default all rule and the explicit empty refusal. Evidence: `tests/unit/licensing_history` passes.
- [x] T011 Implement `LicenseHistoryCollector` with `getOrgLicensesSummary` and `getOrgLicensesBySite`. Evidence: exclusion test counts zero requests for a deselected organization.
- [x] T012 Keep failed and empty sources distinct in the manifest. Evidence: `test_failed_and_empty_sources_stay_distinct`.
- [x] T013 Add UTC text beside each raw epoch. Evidence: `test_utc_text_is_added_and_raw_epoch_kept`.

## Phase 3: Writers and files

- [x] T020 Write JSON and YAML from one snapshot, with unknown nested fields. Evidence: `test_unknown_nested_fields_survive_json_and_yaml`.
- [x] T021 Write a lossless long-form CSV with `raw_json`. Evidence: `test_csv_round_trip_restores_each_subscription`.
- [x] T022 Neutralize formula-leading CSV text. Evidence: `test_formula_leading_name_is_neutralized`.
- [x] T023 Use a labeled `mist_order_id` CSV column. Evidence: `test_csv_round_trip_restores_each_subscription` checks the column.
- [x] T024 Confine downloads to generated names in the data directory. Evidence: `TestFileGuard` and `test_other_names_return_404`.

## Phase 4: CLI and menu 238

- [x] T030 Add a mode prompt to menu 238 before the MSP picker, with legacy MSP export as default. Evidence: `tests/unit/licensing_history/test_menu238_mode_cli.py`. Option `a` in the picker was removed.
- [x] T031 Update upstream picker tests for the intentional prompt change. Evidence: `tests/unit/export/test_msp_license_exporter.py` answers the mode prompt by context. 22 tests pass.
- [x] T032 Implement the deselect preview and the typed `YES` confirmation. Evidence: `test_deselection_parser`, `test_no_confirmation_reads_and_writes_nothing`.
- [x] T033 Make organization history work for zero, one, and multiple MSP grants. Evidence: `TestOrganizationModeForEveryGrantCount` parametrized over zero, one, and many.
- [ ] T034 Run the CLI against a live tenant, through an interactive terminal and through SSH. Open. No authenticated test tenant or SSH session was established. Live reads are authorized, but live writes are forbidden.
- [x] T035 Fail a malformed record source and keep raw evidence. Evidence: `test_non_object_record_marks_the_summary_failed_and_keeps_raw_values`.
- [x] T036 Keep malformed known sections in the CSV raw column. Evidence: `test_csv_restores_the_complete_raw_summary_including_malformed_sections`.
- [x] T037 Pass the previewed IDs to the export, never a re-discovered set. Evidence: `TestPreviewMatchesExport`.
- [x] T038 Handle network, non-JSON, and rejected export responses, clear old links, and restore controls. Evidence: `test_non_json_export_failure_restores_controls_and_hides_old_links`, `test_network_failure_during_export_restores_controls`.
- [x] T039 Show discovery failures and partial discovery distinctly. Evidence: `test_failed_discovery_is_an_error_not_an_empty_account`, `test_partial_discovery_keeps_the_organizations_and_warns`.

## Phase 5: Portal

- [x] T040 Add routes for the page, export, and download. Evidence: `tests/integration/web_portal/licensing_comparison/test_history_routes.py`, 10 tests.
- [x] T044 Wire menu 238 on `/operations` to the history page at `/license-history`. Evidence: `web_portal/static/js/operations.js` navigates, and `data-testid="msp-license-menu"` marks the row. `tests/e2e/web_portal/licensing_comparison/test_history_navigation.py` clicks from `/operations`.
- [x] T045 Refuse a generic `POST /api/operations/run` for menu 238 with the history URL. Evidence: `web_portal/routes/operations.py`. The route test checks status 400, `workflow_url`, and that no runner starts.
- [x] T041 Add the selector page with stable `data-testid` controls. Evidence: `tests/e2e/web_portal/licensing_comparison/test_history_page.py`, 2 browser tests pass in Chromium.
- [x] T042 Link the page from the licensing comparison page. Evidence: `data-testid="license-history-link"` in the template.
- [x] T043 Keep `web_portal/app.py` and `templates/base.html` unchanged. Evidence: `git status` shows neither file changed.

## Phase 6: Gates and delivery

- [x] T050 Compile, Ruff, Black, and mypy on the changed Python. Evidence: Ruff passes, Black leaves 14 files unchanged, mypy reports no issues in 8 files.
- [x] T051 Run focused unit, integration, browser, SDK compatibility, and portal guard suites. Evidence: 154 passed, 1 skipped.
- [x] T052 Complexity, docstrings, and Bandit on the new package. Evidence: radon lists no block at C or worse. Interrogate reports 100 percent. Bandit reports no finding.
- [x] T053 Symbol gate on the touched existing modules. Evidence: `symbol-diff` reports additions and no lost name.
- [x] T054 Add the changelog fragment `changelog.d/issue-5150-msp-license-export.md`. Evidence: file present.
- [x] T055 Regenerate menu references after the title revert. Evidence: `generate_menu_wiki.py` and `menu_api_map` ran. `MistHelper.py` matches `HEAD`.
- [x] T056 Regenerate menu references after the isolated replay onto `origin/main`. Evidence: both generators ran. The API map examined 309 operations.
- [x] T057 Run full test shards and quality gates. Evidence: focused coverage 95.50%, Pylint 9.91, vulture clean, pip-audit clean. Full shards expose Windows baseline failures #5154, #5155, and #5156.
- [x] T058 Run the committed test-quality ratchets. Evidence: input preflight passes. Changed scope checks seven files with zero new findings. Full scope checks 1299 files with 384 baseline findings and zero new findings.
- [ ] T059 Verify `getOrgLicensesBySite` and `listMspOrgs` against a tenant. Open. Tests use mocks and the OpenAPI schema.

## Constrained-field implementation references

- T010 implements `Selection.mode`, `Selection.requested_ids`, and `Selection.exported_ids` from `design/data-model.md`, Selection.
- T011 and T012 implement `Manifest.status`, `Manifest.http_status`, `Manifest.error`, `Manifest.record_counts`, and `Manifest.complete` from `design/data-model.md`, Manifest.
- T013 implements the subscription UTC derivations from `design/data-model.md`, Subscription record. Raw source epochs remain unchanged.
- T020 and T021 implement `Snapshot.schema_version`, `Snapshot.generated_at_utc`, and `Snapshot.history_scope` from `design/data-model.md`, Snapshot.
- T022 and T024 implement the formula-prefix and generated-filename constraints from `design/data-model.md`, Validation rules.
