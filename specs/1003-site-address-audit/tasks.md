---
description: "Task list for Site Address Audit from CSV"
---

# Tasks: Site Address Audit from CSV

**Input**: Design documents from `specs/1003-site-address-audit/`
**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/ (class-contracts.md, cli-contract.md, geocoding-cache-contract.md, ui-geocoder-contract.md)
**Branch**: `1003-site-address-audit`

> **Status: Implementation complete.** The original implementation shipped in #552.
> The earlier 58-test report did not prove all acceptance criteria.
> The review in #5696 distinguishes the original tasks from later requirements.
> The acceptance review in `spec.md` is separate from the implementation tasks.

**Tests**: Unit tests ARE requested (spec Test Plan, mandatory). Each user story carries its own test tasks under `tests/unit/site/address_audit/`. Maintain >=70% coverage.

**Organization**: Tasks grouped by user story (P1 -> P4) for independent implementation and testing.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no incomplete dependencies)
- **[Story]**: US1 / US2 / US3 / US4 (maps to spec.md user stories)
- Exact file paths included in every task

## Baked-in standards (apply to EVERY production task — non-negotiable)

- Inline why-comment on every executable line (CR-001).
- `logging.info` before / `logging.debug` after every meaningful action (CR-002).
- ASCII-only log strings; `%`-style lazy args in logging calls — f-strings in `logging.*` are BANNED (ruff rule G).
- All input via `InputUtils.safe_input(...)`; no bare `input()` (CR-003).
- Keep behavior in named classes. Share typed records through `models.py`.
- 5-Item Rule: <=5 params, <=25 lines, <=5 nested blocks per method.
- Use `os.path.join` or `pathlib`. Follow the Python version and line limit in `pyproject.toml`.
- Keep the audit and portal read-only. Apply FR-011 and FR-017 to separate terminal corrections.
- Quality gates per task group: `python -m py_compile`, `ruff check`, `black --check` must pass clean.

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Subpackage skeleton and test scaffolding.

- [X] T001 Export `MistUIGeocoder`, `ResolverResult`, and `UIGeocoderConfig` (3ef899f). T018 adds the engine. Evidence: `src/mist/resources/site/address_audit/__init__.py`
- [X] T002 [P] Create the unit test package (3ef899f). Revision 2a6a58446 removed its redundant nested package marker. Evidence: `tests/unit/site/address_audit/test_ui_geocoder.py`

**Checkpoint**: Package and test directories exist; gates green.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Shared dataclasses every user story depends on. NO story work can begin until this phase is complete.

**⚠️ CRITICAL**: Blocks all user stories.

- [X] T003 [P] Define `ResolverResult` and `UIGeocoderConfig` (3ef899f). Evidence: `src/mist/resources/site/address_audit/models.py`
  Use [data-model.md](data-model.md#entity-resolverresult) for `ResolverResult.query`, `ResolverResult.canonical_address`, `ResolverResult.source`, `ResolverResult.confidence`, `ResolverResult.raw_response`, `ResolverResult.ambiguous`, and `ResolverResult.street_validated`.
- [X] T004 Define the typed `AddressRow`, `MatchedSite`, `AuditResult`, `AuditCounters`, and `ResolveCandidates` records. Evidence: `src/mist/resources/site/address_audit/models.py`
- [X] T005 [P] Verify `ResolverResult.ambiguous` and the `AMBIGUOUS` classification in `TestClassify.test_ambiguous`. Evidence: `tests/unit/site/address_audit/test_audit_engine.py`

**Checkpoint**: All entities defined; `py_compile`/`ruff`/`black` clean on `models.py`. User stories can now proceed.

---

## Phase 3: User Story 1 — Full Address Audit: CSV to Comparison Table (Priority: P1) 🎯 MVP

**Goal**: Show seven columns and one final classification for each valid row. Keep the audit read-only.

**Independent Test**: Place the 4-row sample CSV in `data/`; run the menu option; confirm the table renders with all four rows classified and no unhandled exceptions.

### Tests for User Story 1 (write FIRST, ensure they FAIL before implementation)

- [X] T006 [P] [US1] Verify four rows, newline removal, invalid serial counts, whitespace, and a missing file. Evidence: `tests/unit/site/address_audit/test_csv_ingester.py`
- [X] T007 [P] [US1] Verify the SNMP configuration preference, the variable alternative, and absent locations. Evidence: `tests/unit/site/address_audit/test_snmp_enricher.py`
- [X] T008 [P] [US1] Verify internal suite comparison, simulated Nominatim hits and misses, rate limits, and disabled browser calls. Evidence: `tests/unit/site/address_audit/test_address_resolver.py`
- [X] T009 [P] [US1] Verify the visible table, the 40-character limits and the save and quit choices under the diagnostic filter. Evidence: `tests/unit/site/address_audit/test_comparison_display.py`
- [X] T010 [P] [US1] Verify the original classifications and zero-row results in `TestClassify` and `TestResolveAndClassify`. Evidence: `tests/unit/site/address_audit/test_audit_engine.py`

### Implementation for User Story 1

- [X] T011 [P] [US1] Parse UTF-8 rows, normalize whitespace, and count rejected serials. The engine selects the input file. T006 verifies the parser. Evidence: `src/mist/resources/site/address_audit/csv_ingester.py`
  Use [data-model.md](data-model.md#entity-addressrow) for `AddressRow.serial`, `AddressRow.model`, `AddressRow.address`, `AddressRow.city`, `AddressRow.state`, and `AddressRow.zip_code`.
- [X] T012 [P] [US1] Prefer `snmp_config.location` to `vars.snmp_location` on the site settings record. T007 verifies both sources. Evidence: `src/mist/resources/site/address_audit/snmp_enricher.py`
  Use [data-model.md](data-model.md#entity-matchedsite) for `MatchedSite.snmp_location`.
- [X] T013 [US1] Match assigned devices by serial. Distinguish `device_unassigned` from `serial_not_found` (#5697). Only the latter permits fuzzy matching. The SDK handles HTTP 429 with up to three retries. Evidence: `tests/unit/site/address_audit/test_site_matcher.py::TestUnmatchedReason`, `tests/unit/site/address_audit/test_audit_engine.py::TestMatchSitesIssue5697`.
  Use [data-model.md](data-model.md#entity-matchedsite) for `MatchedSite.site_id`, `MatchedSite.site_name`, `MatchedSite.mist_address`, `MatchedSite.match_strategy`, `MatchedSite.match_confidence`, and `MatchedSite.unmatched_reason`.
- [X] T014 [US1] Compare hints internally, limit Nominatim to one request per second, and restrict selective browser calls. T008 and T029 exercise the resolution paths. Evidence: `src/mist/resources/site/address_audit/address_resolver.py`
- [X] T015 [US1] Show the seven-column table on the operator terminal. Keep private values out of logs and portal output. Show the summary and both choices. Evidence: `src/mist/resources/site/address_audit/comparison_display.py`
- [X] T016 [US1] Run input selection, matching, SNMP, resolution, classification, display, and report save without Mist writes. The separate review in #561 replaces the proposed stub. Evidence: `tests/integration/site/address_audit/test_geocoding_cli.py`
- [X] T017 [US1] Assign one classification per parsed row. Changes #560 and #567 extend the original eight states with three review states. Evidence: `tests/unit/site/address_audit/test_audit_engine.py`
  Use [data-model.md](data-model.md#entity-auditresult) for `AuditResult.address_row`, `AuditResult.matched_site`, `AuditResult.resolver_result`, `AuditResult.issue_type`, `AuditResult.suggested_address`, and `AuditResult.source`.
- [X] T018 [US1] Export `AddressAuditEngine` for menu registration. Evidence: `src/mist/resources/site/address_audit/__init__.py`
- [X] T019 [US1] Register the audit. Change #552 used menu 195 because the proposed range had no free key. T029 exercises this entry. Evidence: `MistHelper.py`

**Checkpoint**: MVP — CSV in `data/` renders a fully classified comparison table end-to-end; gates green; US1 tests pass.

---

## Phase 4: User Story 2 — Save Comparison Report to CSV (Priority: P2)

**Goal**: After the table renders, operator saves a timestamped, full-value CSV to `data/` for customer review.

**Independent Test**: After table renders, select `[1] Save comparison as CSV`; confirm `data/address_audit_*.csv` exists with a header row and one data row per table entry.

### Tests for User Story 2

- [X] T020 [P] [US2] Verify the timestamped file, seven columns, full values and all eleven classifications in input order. Evidence: `tests/unit/site/address_audit/test_audit_reporter.py`

### Implementation for User Story 2

- [X] T021 [US2] Save a timestamped CSV with seven columns and full values. `TestSave` verifies the path, header, and long fields. Evidence: `tests/unit/site/address_audit/test_audit_reporter.py`
- [X] T022 [US2] Verify the saved CSV and separate correction refusal. Verify that an invalid choice repeats the prompt and quit saves no file. Evidence: `tests/unit/site/address_audit/test_comparison_display.py`

**Checkpoint**: US1 + US2 both work independently; report persists to `data/`; gates green.

---

## Phase 5: User Story 3 — Unmatched and Fallback Rows (Priority: P3)

**Goal**: Keep every valid row. Use fuzzy matching only for an unknown serial with a street and complete inventory evidence.

**Independent test**: Compare an unassigned device with an unknown serial at the same address.
Only the second row can have `match_strategy="fuzzy"`. The Source column identifies resolution evidence.

### Tests for User Story 3

- [X] T023 [P] [US3] Check serial matches, the 85 percent threshold, one warning for missing `rapidfuzz`, and private diagnostics (#5697). Evidence: `tests/unit/site/address_audit/test_site_matcher.py::TestMatchSerial`, `tests/unit/site/address_audit/test_site_matcher.py::TestMatchFuzzy`, `tests/unit/site/address_audit/test_audit_engine.py::TestMatchSitesIssue5697::test_unassigned_row_never_calls_fuzzy`.

### Implementation for User Story 3

- [X] T024 [US3] Use `rapidfuzz.process.extractOne` only after `serial_not_found`. Use `FUZZY_MATCH_THRESHOLD` (default 85) and divide the score by 100. If the local import fails, warn once and return `unmatched`. Omit addresses from logs (#5697). Evidence: `src/mist/resources/site/address_audit/site_matcher.py`
- [X] T025 [US3] Keep `empty_address` and `device_unassigned` rows in the report as `UNMATCHED`. Skip resolution for those rows. If no row matches, do not start a browser or resolver (#5697). Evidence: `tests/unit/site/address_audit/test_audit_engine.py::TestMatchSitesIssue5697`.

**Checkpoint**: 100% row accountability proven; fuzzy fallback and `UNMATCHED` paths covered; gates green.

---

## Phase 6: User Story 4 — Geocoding Cache and Rerun Efficiency (Priority: P3)

**Goal**: Tier 2/3 results served from a local SQLite `geocoding_cache` so reruns are fast and rate-limit-friendly.

**Independent Test**: Compare cold and warm audit times. Check the fivefold target, cache hits, and zero external resolution calls for unchanged addresses.
The [synthetic timing record](https://github.com/jmorrison-juniper/MistHelper/issues/5702#issuecomment-8122697856) shows 7.73 times the speed for 200 rows and 7.28 for 500.
These measurements include the warm report save. They do not predict live Mist performance.

### Tests for User Story 4

- [X] T026 [P] [US4] Verify that `test_nominatim_then_cache_hit` calls the simulated service once for two lookups. Evidence: `tests/unit/site/address_audit/test_address_resolver.py`

### Implementation for User Story 4

- [X] T027 [US4] Preserve SQLite results across runs. Report cache hits, external lookups, skipped rows, and final states for each audit (#5702). Evidence: `src/mist/resources/site/address_audit/audit_engine.py`
  Use [data-model.md](data-model.md#auditcounters) for `AuditCounters.total_rows`, `AuditCounters.parse_failures`, `AuditCounters.by_state`, `AuditCounters.cache_hits`, and `AuditCounters.external_calls`.
  Use [data-model.md](data-model.md#sqlite-geocoding-cache) for `geocoding_cache.canonical_addr`.

**Checkpoint**: All four user stories independently functional; cache verified; gates green.

---

## Phase 7: Polish & Cross-Cutting Concerns

**Purpose**: Confirm the browser policy, separate correction review, operator instructions, and quality gates.

- [X] T028 [P] Superseded: #561 replaced the deferred correction stub with a separate review. The refusal test verifies that the audit cannot approve a correction. Evidence: `tests/unit/site/address_audit/test_address_corrector.py`
- [X] T029 Route `--menu 195 --ui-geocode` through `AddressAuditEngine.run` and `ResolveCandidates`. Preserve the business name prompt and limits. Verify disabled modes, interactive use, and cache separation. Evidence: `tests/integration/site/address_audit/test_geocoding_cli.py`
- [X] T030 [P] Document `BUSINESS_NAME`, `UI_GEOCODE_TIMEOUT_SECONDS`, `UI_GEOCODE_MAX_LOOKUPS`, and `FUZZY_MATCH_THRESHOLD`. Change #555 selected automatic mode for configured deployments. Evidence: `deploy/.env.example`
- [X] T031 Verify browser connection modes, unavailable browser support, and the lookup cap with simulated responses. Evidence: `tests/unit/site/address_audit/test_ui_geocoder.py`
- [X] T032 Compile `MistHelper.py` and check Ruff and Black. The #5696 unit run passed 251 tests with 88.22% package coverage against the original 70% target. Evidence: `tests/unit/site/address_audit`
- [X] T033 [P] Run the synthetic operator walkthrough for SC-001 through SC-004 (#5702). Warm audits with CSV saves took 1.2885 seconds for 200 rows and 2.1249 seconds for 500 sites. Each valid row had one issue type. Both runs made zero external resolution calls and zero Mist writes. Evidence: `tests/integration/site/address_audit/test_geocoding_cli.py`

---

## Queued portal input (#5707)

- [X] T034 Reproduce a stale primary or business file after submission. Include a single automatic choice and an empty directory. Evidence: `tests/unit/web_portal/test_issue_4053_runtime_answers.py`
- [X] T035 Bind each portal input to the validated name. Stop before Mist access if the selected file disappears. Preserve terminal retries. Evidence: `tests/e2e/web_portal/test_issue_4053_runtime_controls.py`
- [X] T036 Verify the portal log and error fields when the authority file disappears or a selected file becomes unreadable (#5715). All four cases stop before Mist access. Evidence: `tests/e2e/web_portal/test_issue_4053_runtime_controls.py`
- [X] T037 Distinguish failed inventory and site reads from successful empty lists. Verify partial replies, lost pages, and repeated links (#5716). Evidence: `tests/unit/site/address_audit/test_audit_engine.py`
- [X] T038 Refuse a correction if the reviewed address or identity changes or the final site read fails. Seven synthetic cases sent no update (#5717). Evidence: `tests/unit/site/address_audit/test_address_corrector.py`
- [X] T039 Verify successful portal reports without private matching or SNMP diagnostics (#5718). Evidence: `tests/e2e/web_portal/test_issue_4053_runtime_controls.py::test_saved_audit_keeps_matches_private`.
- [X] T040 Ignore refused or malformed settings without changing SDK records or dropping the matched row (#5719). Evidence: `tests/unit/site/address_audit/test_audit_engine.py::TestSiteSettings`.

## Optional business addresses (#5721)

- [X] T041 [US1] Verify FR-005a priority, ambiguous matches, and private diagnostics. Share one uniqueness check. Evidence: `tests/unit/site/address_audit/test_business_authority_ingester.py::TestBusinessAuthorityIngester::test_unique_priority`.

## Private correction results (#5722)

- [X] T042 [US2] Verify FR-020 for refusal, HTTP 403 and 503, and a transport failure. Check the saved CSV and logs. Evidence: `tests/unit/site/address_audit/test_address_corrector.py::TestReviewAndApply`.

## Private resolution diagnostics (#5723)

- [X] T043 [US1] Verify FR-021 with private text in the browser query and exception. Check the action logs and inline rationale in all 14 audit modules. Evidence: `tests/unit/site/address_audit/test_address_resolver_log_redaction.py::TestPrivateFailures`, `tests/unit/site/address_audit/test_address_resolver_log_redaction.py::TestResolveLogsNoStreet::test_resolve_failure_logs_digest_only`.

Three privacy tests failed before the repair. The focused selection then passed 76 tests.
The final combined selection passed 545 tests with two conditional skips and 95.87 percent focused coverage.
The scan found 229 functions, no bare input calls, no missing inline explanations, and 188 ASCII diagnostic calls.
The maximum values were 25 lines, five explicit parameters, and three nested blocks.

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: DONE — no dependencies.
- **Foundational (Phase 2)**: T004/T005 depend on Setup; BLOCK all user stories.
- **US1 (Phase 3)**: depends on Phase 2. MVP.
- **US2 (Phase 4)**: depends on US1 (renderer + engine).
- **US3 (Phase 5)**: depends on US1 (`SiteMatchingEngine.match_serial`, engine classify).
- **US4 (Phase 6)**: depends on US1 (`AddressResolver.resolve`).
- **Polish (Phase 7)**: depends on the stories it touches (T029 after T014/T016; T032/T033 last).

### Critical Path

T004 -> (T011, T012, T013) -> T014 -> (T015, T016, T017) -> T018 -> T019 (MVP) -> T021/T022 (US2) -> T024 (US3) -> T027 (US4) -> T029 -> T032/T033.

### Within Each User Story

- Tests written FIRST and failing before implementation.
- Models (Phase 2) before services; services before engine/orchestrator; engine before menu registration.

### Parallel Opportunities

- Phase 2: T003 (done), T005 [P] alongside T004 review.
- US1 tests T006-T010 all [P] (distinct files).
- US1 impl: T011 + T012 [P] (independent modules); T013 independent of those two.
- US2 T020, US3 T023, US4 T026 test files are [P] within their phases.
- Polish: T028, T030, T033 are [P].

---

## Parallel Example: User Story 1

```bash
# Tests first (all parallel — distinct files):
Task: "test_csv_ingester.py"      # T006
Task: "test_snmp_enricher.py"     # T007
Task: "test_address_resolver.py"  # T008
Task: "test_comparison_display.py"# T009
Task: "test_audit_engine.py"      # T010

# Then independent modules in parallel:
Task: "csv_ingester.py"   # T011
Task: "snmp_enricher.py"  # T012
```

---

## Implementation Strategy

### MVP First (User Story 1 only)

1. Phase 2 Foundational (T004, T005) — complete `models.py`.
2. Phase 3 US1 (T006-T019) — full pipeline to a rendered, classified table + menu registration.
3. Run the four-row sample. Check the table and one of the eleven classifications for each valid row.

### Incremental Delivery

US1 (audit) -> US2 (save CSV) -> US3 (matching) -> US4 (cache) -> Polish (browser policy, correction review, environment, gates).

---

## Notes

- The original setup used commit 3ef899f. Current paths and test results take precedence over that historical layout.
- `[P]` = different files, no incomplete dependencies.
- `[Story]` label maps each task to a spec.md user story for traceability.
- T014, T029, T030, and T031 cover browser configuration, permission, and selective resolution.
- Commit after each task or logical group; gates (`py_compile`/`ruff`/`black`) must pass before each commit.
