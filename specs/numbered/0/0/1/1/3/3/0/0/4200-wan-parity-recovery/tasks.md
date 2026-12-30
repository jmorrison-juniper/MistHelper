# Tasks: WAN migration parity recovery

> The open tasks in this file are deferred to follow-up issue #5460. The owner approved this deferral from PR #4208. Issue #4200 stays open. Do not mark a deferred task complete without its evidence.

**Input**: [specification](spec.md), [plan](plan.md), and [contracts](design/contracts/parity.md).

Tasks marked `[X]` have evidence in `analysis.md`. Open tasks remain gated or blocked by named evidence limits.
Existing implementation is evidence to verify, not an automatic completed task.
Do not execute blocked implementation pairs without their evidence gates.
Preserve these task IDs across updates. Dependency rules override phase display order.
Task paths are repository-relative unless the task names a document in this feature record.
For a combined test and repair task, record the failing assertion before production edits and the passing assertion afterward.
If existing behavior passes, record that evidence instead of adding an unnecessary repair.

## Phase 1 - Setup and preservation

- [X] T001 Record current source, destination, main, ownership, and copying-rights baselines in design/research.md.
- [ ] T002 Reconcile owner-provided historical T001-T087 records into an old-to-new mapping in analysis.md without changing historical states.
- [X] T003 Complete the exhaustive inventory in design/contracts/parity.md from pinned docs, active pages, and tests, using D01-D15 in design/contracts/discovery.md.
- [X] T004 Complete SDK field, timestamp, limitation, and refresh prerequisites in design/contracts/parity.md, using the static signature findings in design/contracts/discovery.md.

## Phase 2 - Foundation

- [X] T005 Write failing authorization, origin isolation, scoped storage, and admission tests in tests/unit/wan_performance/test_live_service.py.
- [X] T006 Repair only T005 failures in src/interfaces/wan_performance/collection/live_service.py and src/interfaces/wan_performance/integration/history_repository.py after the foundation portion of E8 passes.

Goal: preserve host safety before extending metrics.
Independent test: denied and synthetic requests perform no live collection or live writes.

## Phase 3 - US1: Four journeys and source comparison

- [X] T007 [US1] Map every overview element and behavior to destination selectors and evidence in design/contracts/parity.md.
- [X] T008 [US1] Map every gateway identity, panel, port, and peer transition in design/contracts/parity.md.
- [X] T009 [US1] Map every encoded port route, control, metric, and state in design/contracts/parity.md.
- [X] T010 [US1] Map every peer route, tunnel field, quality metric, and state in design/contracts/parity.md.
- [X] T011 [US1] Add failing four-journey navigation, query, scope, and direct-link assertions in tests/e2e/web_portal/test_wan_performance_offline.py. The file was removed with the synthetic preview.
- [ ] T012 [US1] Repair verified journey differences in src/interfaces/wan_performance/presentation/ after T007-T011 and E1 pass.

Goal: prove equivalent user actions rather than page-load success.
Independent test: complete all source-mapped transitions with correct identity and scope.

## Phase 4 - US2: Utilization and failure views

- [X] T013 [US2] Verify capacity, units, threshold boundaries, region membership, and role effective times in design/contracts/parity.md.
  - Evidence recorded in `design/contracts/parity.md` under "Capacity, units, threshold, region, and role contract (T013)". The zero-capacity and threshold conflicts stay open for owner decisions and do not block this verification.
- [X] T014 [US2] Test utilization in tests/unit/wan_performance/test_snapshot_records.py before repairing src/interfaces/wan_performance/collection/snapshot_records.py after E3 passes. An absent or zero capacity prevents utilization calculation.
  - Path correction: the utilization calculation lives in `collection/snapshot_records.py` and `collection/snapshot_client.py`, and its tests are in `test_snapshot_records.py` and `test_gateway_insights.py`. Zero or absent capacity stays unknown. The source returns `0.0` for zero capacity, and the destination does not copy that. The ceiling is capped at 100 percent.
- [X] T015 [US2] Define interval coverage, gaps, continuous runs, cumulative duration, and configurable thresholds in design/contracts/parity.md.
  - Evidence is recorded in `design/contracts/parity.md` under "Interval coverage and runs (T015)". Source continuous runs bridge missing hours, and the destination breaks runs at missing hours, as the unknown-value rule requires. The 300-second one-hour sample claim remains unverified, because the source documents 600 seconds.
- [X] T016 [US2] Test duration boundaries and missing intervals in tests/unit/wan_performance/test_calendar_summaries.py before repairing src/interfaces/wan_performance/domain/summary.py after the interval portion of E7 passes.
  - Evidence: `test_calendar_summaries.py` covers duration boundaries and missing intervals and passes. The boundary cases in `test_threshold_boundary.py` failed before the at-or-above repair and pass after it.
- [X] T017 [US2] Verify event types, transition ordering, duplicate handling, flap counting, and availability denominator in design/contracts/parity.md.
  - Evidence recorded in `design/contracts/parity.md` under "Event, flap, availability, ranking, and failover contract (T017 and T019)". The destination flap rule was corrected to count state changes in #5666, with regression tests.
- [X] T018 [US2] Test status and availability with complete and incomplete events in tests/unit/wan_performance/test_snapshot_records.py before repairing src/interfaces/wan_performance/collection/snapshot_records.py after E4 passes.
- [X] T019 [US2] Verify ranking scope, ties, top-N limits, primary/secondary comparison, and failover classification in design/contracts/parity.md.
  - Evidence recorded in the same contract section. The destination has no failover classification and no circuit or region ranking, and the contract records that scope gap.
- [ ] T020 [US2] Test ranking and failover scenarios in tests/unit/wan_performance/test_domain.py before repairing src/interfaces/wan_performance/domain/summary.py after E3-E4 pass. Unknown role or region prevents role or region aggregation.
  - Blocked by scope. Adding failover or circuit ranking needs an owner scope decision. The source defaults for missing status and roles need owner decisions too.
- [ ] T021 [US2] Add failing circuit, threshold, failure, and availability browser assertions in tests/e2e/web_portal/test_wan_performance_live.py.
- [ ] T022 [US2] Wire only verified performance results into src/interfaces/wan_performance/presentation/ after T014, T016, T018, T020, and T021 pass.

Goal: distinguish observation counts from duration and current state from historical availability.
Independent test: independently calculated intervals and failures produce exact results or explicit unavailable states.

## Phase 5 - US3: Quality and SLE

- [ ] T023 [US3] Verify peer sampling, timestamp source, units, averaging weights, maximum, and p95 method in design/contracts/parity.md.
  - Blocked. Source averaging, maximum, and p95 methods are recorded in the contract. The source field names depend on the API response by its own comment, so the sampling contract stays unverified against the documented schema.
- [ ] T024 [US3] Test quality history in tests/unit/wan_performance/test_peer_insights.py before repairing src/interfaces/wan_performance/collection/peer_insights.py after E5 passes. An absent timestamp prevents historical placement.
- [ ] T025 [US3] Verify supported SLE methods, score semantics, classifiers, impact fields, and entity mappings in design/contracts/parity.md.
- [ ] T026 [US3] Test SLE contracts, 4xx/5xx, and drilldowns in tests/e2e/web_portal/test_wan_performance_live.py before updating src/interfaces/wan_performance/collection/live_service.py and src/interfaces/wan_performance/presentation/live_routes.py after E6 passes.

Goal: implement supported quality and service-experience behavior without guessed endpoint or timestamp semantics.
Independent test: approved quality results and SLE impacts preserve identity and time scope.

## Phase 6 - US4: Windows, history, and audiences

- [X] T027 [US4] Define region/site/circuit weighting, canonical hours, UTC boundaries, short windows, and daily/weekly/monthly coverage in design/contracts/parity.md.
  - Evidence and decisions are recorded in `design/contracts/parity.md`, including the "Decision record for open source assumptions (2026-12-23)" section. Each source conflict now has a source-based decision and a stated basis. The remaining owner decisions are listed there and do not block this definition task.
  - Evidence recorded in `design/contracts/parity.md` under "Window, weighting, and coverage contract (T027)". Destination defaults: UTC hour buckets, half-open short windows, strictly-above thresholds, complete six-sample hours, no weighted aggregates, and no 13-month claim.
  - Source verification pass is recorded in the same section. Verified source facts include the `>=` threshold, equal-weight fleet averages, equal-weight daily rollups, three p95 methods, and the consecutive-run bridge. Still open: the 300-second one-hour sample claim, the weighting choice, the p95 choice, the bucket-label convention, and consecutive-run bridging. No live Mist read is permitted under #5460.
- [ ] T028 [US4] Test 3h/12h/24h and calendar rollups in tests/unit/wan_performance/test_calendar_summaries.py before repairing src/interfaces/wan_performance/domain/calendar.py and src/interfaces/wan_performance/domain/summary.py after E3 and interval E7 pass.
- [ ] T029 [US4] Verify 13-month reads, source backfill, storage capacity, retention, and incomplete-history rules in design/contracts/parity.md.
  - Blocked. Source history reads default to 31 days, the Redis TTL is 31 days, and the docs claim 13 months. This pass found no historical backfill. Storage capacity and completeness remain unverified.
- [ ] T030 [US4] Test both stores in tests/unit/wan_performance/test_history_repository.py before updating src/interfaces/wan_performance/integration/sqlite_history.py and src/interfaces/wan_performance/integration/arango_history.py after retention E7 passes.
- [X] T031 [US4] Define executive, engineering, and SLE audience controls and summaries in design/contracts/parity.md from verified source goals.
- [ ] T032 [US4] Test audience filters, report scope, and required top-offender exports in tests/e2e/web_portal/test_wan_performance_live.py before updating src/interfaces/wan_performance/presentation/live_routes.py after T027-T031 pass.

Goal: show reporting coverage honestly and preserve approved audience requirements.
Independent test: each approved scope and window matches independent results without a second database.

## Phase 7 - US1: Appearance acceptance

- [X] T033 [US1] Record written rights or the explicit runtime-comparison blocker and approved evidence method in design/research.md.
- [X] T034 [US1] Inventory layout, typography, colors, chart semantics, table behavior, and responsive differences in design/contracts/parity.md.
- [X] T035 [US1] Add failing layout, keyboard, overlap, and selector assertions in tests/e2e/web_portal/test_wan_performance_offline.py. The file was removed with the synthetic preview.
- [ ] T036 [US1] Repair approved visual differences in web_portal/static/css/wan_performance.css and src/interfaces/wan_performance/presentation/templates/wan_performance/ after T033-T035 pass.
  - Rights: the user's direct written instruction is the rights decision for MistWANPerformance and MistCircuitStats (owner-controlled approval section in `design/research.md`). Rights no longer block this task. MistCircuitStats-Redis, third-party assets, and dependencies stay excluded.
  - Historical paired evidence: the coordinator reports two existing artifacts, `test-artifacts/mistcircuitstats-live.png` (source) and `test-artifacts/misthelper-wan-live.png` (target). The source shows 17 gateways, 15 connected, 67 WAN ports, and 47 active. The target shows 17 gateways, 15 connected, 64 WAN ports, and 47 active. The target also shows a failed stale refresh with zero site pages. These artifacts are not contemporaneous, and this worktree does not contain them. They do not establish current parity. The disconnected gateway that the coordinator reports is not defined in this repository, so the 3-port difference stays unresolved.
  - Fresh live captures, reported on 2026-12-23: the coordinator captured the source at `:5001/` and the target at `:8055/wan-dashboard` in one browser session. The source shows 17 gateways, 15 connected, 67 WAN ports, and 47 active. The target shows 17, 15, 64, and 47. The source shows one disconnected gateway with 3 ports, and the target marks that gateway's WAN ports unavailable. The coordinator reports that the 3-port difference coincides with that gateway. This worktree does not verify that link. The target refresh failed with `http_unknown` at `sites` with 0 completed pages. The app log shows an `api.mist.com` name-resolution error, which matches the container DNS blocker. The captures are outside this worktree.
  - Visual evidence still missing: this pass did not compare the fresh captures with the destination layout. Capture cached views only, with no refresh and no Mist write. The source documents only 1440-by-1100 captures.
  - Unverified implementation: T035 is checked, but its failing-first assertions file was removed with the synthetic preview. Recreate those assertions against the approved source evidence before repairing visuals.

Goal: preserve reviewed appearance without reproducing protected material.
Independent test: every required visual row has approved evidence or a named blocker.

## Phase 8 - US5: Safety, refresh, and failures

- [X] T037 [US5] Verify shared refresh bounds, concurrency, retry budgets, stale states, and optional Redis ownership in design/contracts/parity.md.
- [X] T038 [US5] Test request limits, repeated users, expiry, and outage errors in tests/unit/wan_performance/test_background_refresh.py and tests/unit/wan_performance/test_refresh_store.py.
- [X] T039 [US5] Repair verified refresh failures in src/interfaces/wan_performance/background_refresh.py and src/interfaces/wan_performance/integration/refresh_store.py after E8 and T038 pass.
- [X] T040 [US5] Add browser denied-access, missing-data, stale-data, invalid-scope, storage-error, and API-error assertions in tests/e2e/web_portal/test_wan_performance_live.py.
- [X] T041 [US5] Run complete synthetic and mocked live journeys with external requests blocked and retained redacted evidence using design/quickstart.md.
- [X] T042 [US5] Verify unchanged host navigation, existing portal journeys, no extra services, and synthetic isolation in design/quickstart.md.

Goal: complete safe workflows within the existing application.
Independent test: negative cases stop safely and unrelated portal journeys still pass.

## Phase 9 - Acceptance and publication

- [X] T043 Verify every FR/SC and every source inventory row has task, test, evidence, and decision coverage in analysis.md.
- [X] T044 Run Spec Kit consistency, task format, link, structure, and STE checks and record exact results in analysis.md.
- [ ] T045 Run applicable local gates and exact-head CI after ownership reconciliation using design/quickstart.md.
  - Local gates on the committed head passed: ruff and black on the changed WAN files, mypy on the changed module, the WAN unit directory (426 passed), the guardrail symbol suite (33 passed), the test-quality gate (0 new findings), and the complexity gate. The external symbol-diff command exits 1 for the module that holds five names removed by the earlier refactor. The repository guard lists those removals as reviewed, but the external tool does not read that list. Exact-head CI fails on the pip-audit Pillow advisory, so this task stays open.
- [X] T046 Update documentation/wan-performance.md and changelog.d/pr-4208.md with verified behavior and unresolved blockers.
- [ ] T047 Prepare owner acceptance evidence in analysis.md and the existing PR template without enabling auto-merge or closing issue #4200.

## Independent destination increments

These tasks do not replace source-parity acceptance or authorize source execution.

- [X] T048 Repair mixed retained missing-unit and new MOS history in domain/summary.py, with calendar and route regressions.
- [X] T049 Add a bounded catalog-validated SLE inspection page under presentation/inspection/, with mocked scope, admission, failure, and browser tests.
- [X] T050 Add cached identity filtering, lexical sorting, and ten-row pagination without changing route or history scope.
- [X] T051 Add a full-identity cached CSV export with explicit missing values, scope preservation, and spreadsheet-formula protection.
- [X] T052 Add cached-site selection and scoped site/detail navigation with tenant and selected-window preservation, plus route and browser tests.
- [X] T053 Add bounded 6h/12h/24h/7d retained UTC observation views with explicit missing/unavailable states and repository, route, and browser tests.
- [X] T054 Verify the approved original-execution isolation, run its local test cycle, and explore independently seeded controls with factual evidence in design/contracts/parity.md.
- [X] T055 Add independently designed retained projection plots with discrete points, metric/unit separation, exact UTC bucket placement, and missing-data tests.
- [X] T056 Add independently designed browser-only retained-plot zoom, bounded movement, reset, exact point inspection, and local PNG download with keyboard and no-request tests.
- [X] T057 Add independent local raw SLE identity-text sorting and five-row display pagination, preserving missing values, response scope, and completeness labels without additional API requests.
- [X] T058 Examine remaining authorized source legends, sharing, clipboard boundaries, and selection modes. Add independent retained metric visibility controls with keyboard, no-script, figure-isolation, zoom/reset, PNG, and no-request browser tests.
- [X] T059 Verify the original site-selector provider shape with independent isolated data. Add accessible independent retained-point rectangle selection with exact identity, zero/missing, bounds, pointer cancellation, keyboard, figure-isolation, and no-query browser tests.
- [X] T060 Display only documented cached gateway CPU/memory usage, device uptime, and last observation in the existing inspection table module and live route/template, with unit, scope, missing/invalid, no-query, and three-viewport browser tests.
- [X] T061 Define independently designed version-one replacement contracts and preserve original acceptance states in spec.md, plan.md, analysis.md, and design/contracts/replacements.md.
- [X] T062 Add scoped hourly-projection observation statistics and configurable percentage-threshold counts in presentation/inspection/windows.py and the existing live route/template, with hand-calculated unit, missing/overflow, scope, no-extra-read, and browser assertions.
- [X] T063 Validate thirteen calendar months of independently authored synthetic records through temporary SQLite and mocked Arango in tests/unit/wan_performance/test_history_repository.py, preserving provenance, gaps, exact identity, boundaries, and repeat-write behavior.
- [x] T064 Implement bounded cached/retained observation ranking in inspection/reports.py and the live view, with exact units, stable identity/time ties, missing counts, and unit/browser tests.
- [x] T065 Implement scoped operator-declaration validation, process-lifetime storage, and export in the existing integration and inspection modules, with no network changes.
- [x] T066 Implement bounded archive validation and trusted-review atomic live append in the existing integration and inspection modules, with native SQLite and mocked Arango tests. The synthetic import and export were removed later. Admit replacement requests before CSRF with route-specific body and multipart limits.

## Dependencies and execution order

T001-T004 establish evidence before implementation.
T004 must establish existing authorization, scoped storage, origin isolation, and admission contracts before T005.
T005 precedes T006. Only foundation E8 blocks T006. New background policies remain T037-T039.
US1 inventory depends on T001-T003. T011 precedes T012.
Every combined test/implementation task requires a demonstrated failing test before production edits.
E3 blocks T014. E7 blocks T016. E4 blocks T018. E3-E4 block T020.
T021 precedes T022 and does not replace its domain prerequisites.
E5 blocks T024. E6 blocks T026.
E3/E7 block T028. E7 blocks T030. T027-T031 block T032.
T015 establishes interval E7 for T016. T027 establishes window E7 for T028.
T029 establishes retention E7 for T030. Retention research does not block independent duration tests.
E2 and T033-T035 block T036. Missing rights blocks protected comparison, not descriptive inventory.
T037-T038 and E8 block T039.
T041-T042 depend on the verified story increments, not unsupported substitute values.
T043-T047 follow all required comparison rows. A blocked required row prevents acceptance.
T054 establishes source isolation for T059. T055-T058 establish the retained geometry and visibility contracts before T059.
T061 precedes T062 and T063. These independent replacements do not mark original source acceptance tasks complete.
T064, T065, and T066 each require the extended replacement contract. Their implementations remain separate increments.

## Parallel opportunities

Evidence investigation for E3-E8 can run independently after the baseline.
Different investigators must not edit the shared contract file concurrently.
After contracts pass, different tests may run independently with isolated data.
No implementation task has a parallel marker because package and shared-portal ownership require serial reconciliation.

## Implementation strategy

First complete source inventory and safe offline navigation.
Then implement each evidence-approved metric increment with failing tests.
Do not reduce required source functionality silently. Request an explicit deviation decision when a required contract cannot be established.
Finish with full visual, functional, negative-case, and host-regression acceptance.

## Phase 13 - Review defects and CI repair

- [X] T088 Record out-of-range VPN peer MOS scores as unknown without clamping, count them, and mark the snapshot incomplete for MOS. Issue #5681. Verified by focused unit and live-route tests in commit 05fb52646.
- [X] T089 Keep a selected gateway refresh out of the organization snapshot and read the gateway entry first. Issue #4795. Verified by unit and e2e tests in commit 53778860d.
- [X] T090 Resolve a gateway history from a retained circuit or peer record and reject ambiguous or foreign identities. Issue #4795. Verified by an e2e regression in commit 53778860d.
- [X] T091 Return HTTP 503 with a logged message when a selected port or peer row is absent. Issue #5684. Verified by route tests in commit d7975b73c.
- [X] T092 Reduce LivePages.render below Radon complexity 10 without changing the gate. Issue #5685. Verified by the documented Radon gate in commit ca244e8f3.
- [ ] T093 Run one authorized refresh in the isolated app on the current head. Pass only when the refresh returns HTTP 302, the next overview GET shows cached observations with a collection time within 300 seconds, and no synthetic row appears. Open: the single authorized refresh returned HTTP 503 from a stored-source conflict in port samples and published nothing. Fresh live parity remains unverified. The empty-state screenshot is non-parity evidence only. Blocked: the isolated lab is unreachable. Podman LastUp is 2026-12-07. One justified machine start failed with the WSL bootstrap error Wsl/Service/0x80072745. The distribution then reported terminated. The Podman socket at 127.0.0.1:49714 refused connections, and 127.0.0.1:9618/ready timed out. No further start attempt and no Mist API call were made. Fresh read-only checks on 2026-12-27 at 04:38:47 -06:00 found WSL listing the distribution as Running, `podman machine inspect` State stopped, and `GET http://127.0.0.1:9618/ready` returned HTTP 000 with curl exit 28. A coordinator read-only `wsl.exe -d podman-machine-default --exec podman ps` failed with Wsl/Service/0x80072745 after WSL listed the distribution as Running. No start, reset, or Mist API call was made. A coordinator read-only recheck at 12:33Z found that 127.0.0.1:8055, 127.0.0.1:8056, and 127.0.0.1:9618/ready each timed out after 2 seconds with proxy bypass, with response code 000. A later coordinator correction reports that Podman now responds, the shared ArangoDB and Redis containers are healthy, and the stale lab app misthelper-tmp-pr4208-lab-app is Created, not running, with image localhost/misthelper-tmp-pr4208-app:6bc2f73 and the existing /app/data volume. The live ports still timed out. No start, replacement, or reset was made, and T093 needs a later approved no-reset launch.
- [X] T094 Rerun speckit analysis and resolve each CRITICAL and HIGH finding. Verified by a targeted re-run after the artifact edits: no CRITICAL or HIGH finding remains open. MEDIUM items remain recorded for later remediation.

## Phase 14 - Repairs for the published-head review

- [X] T095 Merge complementary VPN peer rows that share a full path and last-seen time before the single-observation check in PeerQualityStats.collect, and keep disagreeing values rejected. Issue #5623 covers this defect. Verified by the merge and conflict tests in test_peer_insights.py, commit 7050fd39d.
- [X] T096 Keep RequestLedger fail-closed after a RedisError and keep the hourly ceiling enforced for later reservations. Issue #4988 covers only the counter bug, so this defect needs its own issue. Done when a failed Redis call refuses admission and the next call still refuses. Issue #5690. The refusal lasts until a later shared check succeeds. Verified by test_redis_error_refuses_the_reservation_that_hit_it and test_redis_error_keeps_refusing_until_a_shared_check_succeeds in tests/unit/wan_performance/test_request_admission.py. Targeted run: 23 passed.
- [X] T097 Decide standalone mode before any Redis configuration check, keep core Mist session setup when the SDK hides its transport, and refuse WAN refresh with a logged reason when shared admission is absent. Done when standalone detection never calls connect(), a hidden transport does not abort session setup, and WAN refresh stays unavailable with a logged reason. Issue #5691. Verified by test_detected_standalone_disables_admission_before_redis_settings, test_standalone_configure_once_never_connects, test_hidden_sdk_transport_keeps_core_session_and_logs_wan_refusal, test_portal_admission_failure_logs_wan_refusal (store and transport cases), and test_live_refresh_refuses_hidden_transport_before_any_sdk_call in tests/unit/wan_performance/test_request_admission.py, plus the hidden-transport e2e cases in tests/e2e/web_portal/test_wan_performance_live.py. Targeted runs: 23 passed for test_request_admission.py, 37 passed for the session and read-retry modules, and 2 passed for the hidden-transport e2e cases.
- [X] T098 Use a current cached port status only inside the selected hour in _complete_status_metrics. Done when an eventless hour with an observation outside the hour gets no full-hour coverage. Issue #5689. The observation time comes from the snapshot collected_at_utc value. Verified by test_no_event_window_uses_cached_state_only_as_source_fallback and test_no_event_window_ignores_cached_state_observed_outside_the_hour in tests/unit/wan_performance/test_gateway_insights.py, and by test_port_history_refresh_writes_before_return_without_replacing_snapshot in tests/unit/wan_performance/test_live_service.py. Targeted run: 115 passed.
- [X] T099 Prefer the newer of a gateway-scoped entry and the organization snapshot in RefreshStore.cached, so an older gateway entry never overrides a newer organization snapshot. Issue #4795 covers the gateway-history family. Verified by test_newer_organization_snapshot_replaces_older_gateway_entry and the gateway fallback test in test_refresh_store.py.
- [ ] T100 Upgrade the Pillow pin to the first released version that carries the GHSA-rr9w-vmjp-9cg9 fix, then rerun pip-audit with no ignore flags. Upstream PR #10641 fixes the advisory, and the maintainers plan the fix for Pillow 13.1.0 on 2 January 2027. Done when that release is pinned and pip-audit passes without suppression or a dev-only dependency change. Blocked until the release exists. Checked on 2026-12-27 against origin/main commit 528915ce1 (PR #5686). That merge adds a reviewed CI exception that ignores CVE-2026-137940 in `pip-audit -r requirements.txt --ignore-vuln CVE-2026-137940`. The guard tests/guardrails/test_pip_audit_exceptions.py keeps that exception narrow. The exception is interim suppression, so it does not satisfy this task. Keep this task open until a patched Pillow release is pinned and the ignore flag is removed.
