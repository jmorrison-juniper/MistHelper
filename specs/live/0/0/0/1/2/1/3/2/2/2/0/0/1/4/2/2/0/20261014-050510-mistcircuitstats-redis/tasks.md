---
description: "Implementation tasks for the MistCircuitStats Redis dashboard migration"
---

# Tasks: MistCircuitStats Redis Dashboard Migration

**Input**: Design documents in `specs/live/0/0/0/1/2/1/3/2/2/2/0/0/1/4/2/2/0/20261014-050510-mistcircuitstats-redis/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/`, and `quickstart.md`

**Baseline delivered**: PR #4332 delivered cache-only reads. PR #4337 delivered the fail-closed worker, queue, status routes, and Refresh control.

**Current increment**: Synthetic fixtures and offline browser journeys for stale, unavailable, and refresh-error states are complete and pass focused tests. T004 and T027 remain blocked until a scheduled maintenance window.

## Phase 1: Planning Evidence

**Purpose**: Record approved scope and current evidence before implementation.

- [x] T001 [P] Record source owner authorization, CC BY-NC-SA 4.0 license, and attribution requirements in `specs/live/0/0/0/1/2/1/3/2/2/2/0/0/1/4/2/2/0/20261014-050510-mistcircuitstats-redis/research.md`. (delivered: `research.md`)
- [x] T002 Map the #4252 dashboard, its four bulk SDK reads, existing Redis cache, and the #4208 proposal in `specs/live/0/0/0/1/2/1/3/2/2/2/0/0/1/4/2/2/0/20261014-050510-mistcircuitstats-redis/contracts/ownership.md`. (delivered: `contracts/ownership.md`)
- [x] T003 Record the production bands, 12–35+ request estimate, lab row counts, and SDK startup diagnostic in `specs/live/0/0/0/1/2/1/3/2/2/2/0/0/1/4/2/2/0/20261014-050510-mistcircuitstats-redis/research.md`. (delivered: `research.md`)
- [ ] T004 During a scheduled maintenance window, run an approved production-scale load test across the stated site, gateway, and port bands. Measure all four bulk reads, additional non-WAN port pages, shared token usage, full refresh duration, and failure recovery. Record the evidence and only then select the refresh interval and renewable worker lease duration in `specs/live/0/0/0/1/2/1/3/2/2/2/0/0/1/4/2/2/0/20261014-050510-mistcircuitstats-redis/contracts/redis-cache.md`.
  - As built (code review, not measured): the four bulk reads use `limit=1000`. The worker follows each `next` link until none remains, checks the lease before each page, and rejects a repeated link. No fixed page cap exists. The organization port read passes no device type, so the API default scope decides whether switch ports add pages. The default one-day window also applies.
  - Still required from the maintenance-window run: page count per bulk read at each production band, additional non-WAN port pages, total calls per hour against the 5,000-per-token limit including other MistHelper use, full refresh duration, overlapping request behavior, and recovery time after worker failure.
  - Lab evidence, not T004: one bounded live-collector capture read one page of 64 WAN port rows and one page of 66 VPN peer rows at a one-day window, using three admitted requests in total. This does not establish production scale.

## Phase 2: Foundational

**Purpose**: Define and test the single worker boundary.

- [x] T005 [P] Add SDK contract tests for `listOrgSites`, `listOrgDevicesStats`, `searchOrgSwOrGwPorts`, and `getOrgInventory` in `tests/integration/web_portal/wan_dashboard/test_mistapi_contract.py`. Cover pagination, HTTP 4xx and 5xx responses, rate limits, timeouts, malformed responses, and secret redaction. (delivered: `tests/integration/web_portal/wan_dashboard/test_mistapi_contract.py`)
- [x] T006 [P] Test Redis lease election across Gunicorn processes, one active refresh, one coalesced follow-up, and disabled behavior with missing or invalid configuration in `tests/unit/wan_dashboard/test_worker.py`. (delivered: `tests/unit/wan_dashboard/test_worker.py`)
- [x] T007 Test cache-only routes, stale process-local snapshots during Redis outage, unavailable behavior without a local snapshot, and zero Mist SDK calls in `tests/integration/web_portal/wan_dashboard/test_routes.py`. (delivered: `tests/integration/web_portal/wan_dashboard/test_routes.py`)

## Phase 3: User Story 1 - Review Cached WAN Status (Priority: P1)

**Goal**: Keep the #4252 dashboard canonical and serve its approved data from the shared cache only.

**Independent Test**: Use fictional snapshots for two authorized sites. Verify site filtering and confirm that page reads make zero Mist API requests.

### Tests for User Story 1

- [x] T008 [P] [US1] Add cache-only overview and site-isolation tests in `tests/integration/web_portal/wan_dashboard/test_services.py`. (delivered: `tests/integration/web_portal/wan_dashboard/test_services.py`)
- [x] T009 [P] [US1] Add browser tests for cache-only dashboard reads and unavailable detail data in `tests/e2e/web_portal/test_wan_dashboard_cache_only.py`. (delivered: `tests/e2e/web_portal/test_wan_dashboard_cache_only.py`)

### Implementation for User Story 1

- [x] T010 [US1] Change dashboard overview and detail reads to use the existing `wan-dashboard:v1:` cache in `src/interfaces/portals/wan_dashboard/services/__init__.py`. Return an explicit unavailable state when a required value is absent. Do not add a Mist SDK fallback. (delivered: `src/interfaces/portals/wan_dashboard/services/__init__.py`)
- [x] T011 [US1] Keep dashboard routes cache-only and preserve the canonical #4252 route in `src/interfaces/portals/wan_dashboard/routes.py`. (delivered: `src/interfaces/portals/wan_dashboard/routes.py`)

## Phase 4: User Story 2 - Request a Safe Refresh (Priority: P1)

**Goal**: Let scheduled and operator-requested refreshes use one background worker.

**Independent Test**: Queue multiple requests with mocked SDK responses. Verify one worker performs the four approved bulk reads, writes the existing cache, and preserves the last valid snapshot after a failed page.

### Tests for User Story 2

- [x] T012 [P] [US2] Test bounded pagination, the 1,000-row page limit, shared request admission, completed-page progress, and complete-snapshot publication in `tests/integration/web_portal/wan_dashboard/test_mistapi_contract.py` and `tests/unit/wan_dashboard/test_worker.py`. (delivered: `tests/integration/web_portal/wan_dashboard/test_mistapi_contract.py`, `tests/unit/wan_dashboard/test_worker.py`)
- [x] T013 [US2] Test that rate limits, Redis failures, failed, repeated, or incomplete pages preserve the last complete snapshot as stale, show a safe error, and publish no partial data in `tests/integration/web_portal/wan_dashboard/test_mistapi_contract.py` and `tests/unit/wan_dashboard/test_worker.py`. (delivered: `tests/integration/web_portal/wan_dashboard/test_mistapi_contract.py`, `tests/unit/wan_dashboard/test_worker.py`)
- [x] T014 [P] [US2] Test that the Refresh control queues the same worker, coalesces requests into one follow-up, exposes status, and starts no route-level SDK call in `tests/integration/web_portal/wan_dashboard/test_routes.py` and `tests/e2e/web_portal/test_wan_dashboard_cache_only.py`. (delivered: `tests/integration/web_portal/wan_dashboard/test_routes.py`, `tests/e2e/web_portal/test_wan_dashboard_cache_only.py`)

### Implementation for User Story 2

- [x] T015 [US2] Add one worker that uses only the four approved bulk SDK reads and the shared Mist session in `src/interfaces/portals/wan_dashboard/services/worker.py`. (delivered: `src/interfaces/portals/wan_dashboard/services/worker.py`)
- [x] T016 [US2] Make the worker the sole writer of WAN snapshot values in `src/interfaces/portals/wan_dashboard/services/worker.py`. Preserve the current cache namespace and TTLs in `src/interfaces/portals/wan_dashboard/services/__init__.py`. (delivered: `src/interfaces/portals/wan_dashboard/services/worker.py`, `src/interfaces/portals/wan_dashboard/services/__init__.py`)
- [x] T017 [US2] Run the worker inside the existing web container and use a renewable Redis lease across Gunicorn processes. Keep one active run and one coalesced follow-up in `src/interfaces/portals/wan_dashboard/services/worker.py`. Require explicit valid application configuration and keep collection disabled until T004 passes. (delivered: `src/interfaces/portals/wan_dashboard/services/worker.py`)
- [x] T018 [US2] Make the Refresh control enqueue worker work and show refresh state, active read phase, completed page counts, timestamps, and safe queue errors in `src/interfaces/portals/wan_dashboard/routes.py`, `src/interfaces/portals/wan_dashboard/templates/wan_dashboard/dashboard.html`, and `src/interfaces/portals/wan_dashboard/static/dashboard.js`. (delivered: `src/interfaces/portals/wan_dashboard/routes.py`, `src/interfaces/portals/wan_dashboard/templates/wan_dashboard/dashboard.html`, `src/interfaces/portals/wan_dashboard/static/dashboard.js`)

## Phase 5: User Story 3 - Judge Data Freshness (Priority: P2)

**Goal**: Show the snapshot time and distinguish current, stale, and unavailable data. Reject partial and synthetic snapshots.

**Independent Test**: Use fixed synthetic timestamps and simulated Mist or Redis failures. Verify explicit state and safe retention of the last valid snapshot.

### Tests for User Story 3

- [x] T019 [P] [US3] Test freshness labels, process-local stale fallback during Redis outage, safe errors, and the 86,400-second maximum age in `tests/integration/web_portal/wan_dashboard/test_services.py`. (delivered: `tests/integration/web_portal/wan_dashboard/test_services.py`)
- [x] T020 [P] [US3] Add offline browser journeys for stale snapshots, unavailable data, and safe refresh errors without live or synthetic rows entering the overview in `tests/e2e/web_portal/test_wan_dashboard_cache_only.py`. (delivered: `tests/e2e/web_portal/test_wan_dashboard_cache_only.py`)

### Implementation for User Story 3

- [x] T021 [US3] Return refresh state, current bulk-read phase, completed page counts, timestamps, safe error status, and complete snapshot state from the existing cache service in `src/interfaces/portals/wan_dashboard/services/__init__.py` and `src/interfaces/portals/wan_dashboard/services/worker.py`. (delivered: `src/interfaces/portals/wan_dashboard/services/__init__.py`, `src/interfaces/portals/wan_dashboard/services/worker.py`)
- [x] T022 [US3] Render progress, refresh errors, freshness, and unavailable states. Never present synthetic, expired, or stale values as current in `src/interfaces/portals/wan_dashboard/templates/wan_dashboard/dashboard.html` and `src/interfaces/portals/wan_dashboard/static/dashboard.js`. (delivered: `src/interfaces/portals/wan_dashboard/templates/wan_dashboard/dashboard.html`, `src/interfaces/portals/wan_dashboard/static/dashboard.js`)

## Phase 6: User Story 4 - Show Only Cached Network Data (Priority: P3)

**Goal**: Restrict fictional records to automated tests.

**Independent Test**: Reject a synthetic response. Verify that the page has no example panel, gateway rows, or metric values.

### Tests for User Story 4

- [x] T023 [US4] Check that current, stale, unavailable, and refresh-error states show no sample records in `tests/e2e/web_portal/test_wan_dashboard_cache_only.py`. (delivered: `tests/e2e/web_portal/test_wan_dashboard_cache_only.py`)

### Implementation for User Story 4

- [x] T024 [US4] Remove the static example. Show counts only after a complete overview read. Mark worker snapshots as live and reject explicit non-live source markers. (delivered: `src/interfaces/portals/wan_dashboard/templates/wan_dashboard/dashboard.html`, `src/interfaces/portals/wan_dashboard/static/dashboard.js`, `src/interfaces/portals/wan_dashboard/services/__init__.py`)

## Phase 7: Polish and Cross-Cutting Concerns

**Purpose**: Check safety, source attribution, and repository constraints.

- [x] T025 Verify that only the four approved bulk SDK reads run from the worker and that per-site/per-port loops and per-port Insights calls are absent in `tests/integration/web_portal/wan_dashboard/test_mistapi_contract.py`. (delivered: `tests/integration/web_portal/wan_dashboard/test_mistapi_contract.py`)
- [x] T026 Verify that log records redact credentials and that synthetic fixtures contain no production data in `tests/integration/web_portal/wan_dashboard/test_mistapi_contract.py` and `tests/unit/wan_dashboard/test_worker.py`. (delivered: `tests/integration/web_portal/wan_dashboard/test_mistapi_contract.py`, `tests/unit/wan_dashboard/test_worker.py`)
- [ ] T027 Verify that the worker lease duration and refresh interval use measured T004 results in `src/interfaces/portals/wan_dashboard/services/worker.py`. Keep collection disabled and both values unset until then.
  - Derive the interval from measured shared-token headroom and freshness needs. Derive the lease from measured refresh duration and recovery time. Record both values with the T004 evidence in `contracts/redis-cache.md`.
  - Until T004 passes, keep `WAN_DASHBOARD_LOAD_TEST_APPROVED` false. The code and the example environment file leave both timing values unset, and unit tests cover the disabled defaults.
  - Evidence still missing: every T004 measurement above. T027 stays open.
- [x] T028 Verify that the implementation adds no application, service, Compose group, port, Redis service, database, or unapproved cache key in `compose.yml` and `specs/live/0/0/0/1/2/1/3/2/2/2/0/0/1/4/2/2/0/20261014-050510-mistcircuitstats-redis/contracts/redis-cache.md`. (delivered: `compose.yml`, `contracts/redis-cache.md`)
- [x] T029 Record source attribution and license handling for every reused source artifact in `specs/live/0/0/0/1/2/1/3/2/2/2/0/0/1/4/2/2/0/20261014-050510-mistcircuitstats-redis/research.md`. (delivered: `research.md`)
- [x] T030 Run the applicable tests and local quality gates from `.github/copilot-instructions.md`. Include class structure, inline comments, action logging, and documentation checks. Record exact commands and results in `specs/live/0/0/0/1/2/1/3/2/2/2/0/0/1/4/2/2/0/20261014-050510-mistcircuitstats-redis/quickstart.md`. (delivered: `quickstart.md`)
- [x] T031 Run the focused offline browser, service, and SDK-contract tests for T020, T023, and T024. Record exact results and any remaining failure in `specs/live/0/0/0/1/2/1/3/2/2/2/0/0/1/4/2/2/0/20261014-050510-mistcircuitstats-redis/quickstart.md`. (delivered: `quickstart.md`)
- [x] T032 Run the feature-scoped Spec Kit prerequisites, read-only checklist review, analysis, repository task audit, Markdown link check, and STE gate. Record the feature result and repository-wide audit result in `specs/live/0/0/0/1/2/1/3/2/2/2/0/0/1/4/2/2/0/20261014-050510-mistcircuitstats-redis/analysis.md` and `specs/live/0/0/0/1/2/1/3/2/2/2/0/0/1/4/2/2/0/20261014-050510-mistcircuitstats-redis/quickstart.md`. (delivered: `analysis.md`, `quickstart.md`)

## Phase 8: Repair - Unavailable Gateway Table (Issue #5316)

**Purpose**: Keep the gateway table out of its loading state after a failed overview read. The requirement is User Story 3, scenario 6.

- [x] T033 [US3] Replace the loading placeholder with an unavailable state after a failed or non-live overview read. Hide the filter message when a filter change ran before the failure. Keep that state through later filter changes in `src/interfaces/portals/wan_dashboard/static/dashboard.js`. Cover the HTTP 503, filter-change, filter-before-failure, and synthetic-rejection journeys in `tests/e2e/web_portal/test_wan_dashboard_cache_only.py`. (delivered: `src/interfaces/portals/wan_dashboard/static/dashboard.js`, `tests/e2e/web_portal/test_wan_dashboard_cache_only.py`, `changelog.d/issue-5316-wan-unavailable-table.md`)

## Phase 9: Repair - Worker Disabled Reason (Issue #5634)

**Purpose**: Show which worker setting keeps the refresh disabled, without a value. Keep every default off.

- [x] T034 [US2] Name the first disabled worker setting in the refresh status, without its value, in `src/interfaces/portals/wan_dashboard/services/worker.py`. Test the reason text, the complete-settings result, and the blueprint status in `tests/unit/wan_dashboard/test_worker.py`. (delivered: `src/interfaces/portals/wan_dashboard/services/worker.py`, `tests/unit/wan_dashboard/test_worker.py`)
- [x] T035 [US2] Document the four worker settings with off defaults and the T004 gate in `deploy/.env.example`. Leave the interval and lease values unset until the T004 measurement. (delivered: `deploy/.env.example`)
- [ ] T036 BLOCKED: Enable collection for the authorized local deployment. Requires T004 evidence or an explicit owner exception recorded in this record. This change sets no value. Blocked by T004 and T027. The VPN peer identity blocker is fixed by T037, so it no longer blocks this task.
- [x] T037 Key VPN peer paths from the fields that the live organization response returns. The optional remote site is metadata and not part of the key. Conflicting metrics for one key still fail closed under issue #4681 decision D-2. Tracked by #5654. (delivered: `src/interfaces/wan_performance/domain/identity.py`; tests: `tests/unit/wan_performance/test_snapshot_records.py`, `tests/unit/wan_performance/test_peer_insights.py`, `tests/e2e/web_portal/test_wan_performance_live.py`)

## Dependencies and Execution Order

### Phase Dependencies

- **Planning evidence (Phase 1)**: T001-T003 are complete. T004 is a production-only blocker for selecting the refresh interval and worker lease.
- **Foundational (Phase 2)**: T005-T007 establish the SDK and cache-only contracts.
- **User Story 1 (Phase 3)**: Depends on T005-T007. It preserves the #4252 dashboard while removing route-level Mist calls.
- **User Story 2 (Phase 4)**: Depends on T005-T007 and the cache-only boundary. T004 must pass before the schedule or lease duration is enabled.
- **User Story 3 (Phase 5)**: Depends on the cache-only service and worker state.
- **User Story 4 (Phase 6)**: Depends on the synthetic-data separation contract.
- **Polish (Phase 7)**: Depends on the accepted implementation tasks.

### User Story Dependencies

- **User Story 1 (P1)**: Uses the four bulk SDK reads and existing cache only.
- **User Story 2 (P1)**: Builds the single worker and queue on the User Story 1 cache contract.
- **User Story 3 (P2)**: Uses the snapshot state produced by User Story 2.
- **User Story 4 (P3)**: Uses fictional records only in automated tests.
- **Per-port Insights parity**: Not a task in this feature. Issue #4330 tracks that separate scope.

### Parallel Opportunities

- T005 and T006 can run in parallel because they use separate test files.
- T008 and T009 can run in parallel after the shared cache-only contract is agreed.
- T012 and T014 can run in parallel because they use distinct test files. T013 shares files with T012 and should be coordinated in the same file edits.
- T019 and T020 can run in parallel after the state labels are fixed.
- T020 and T023 both edit `tests/e2e/web_portal/test_wan_dashboard_cache_only.py`; coordinate their changes rather than editing that file in parallel.
- T004 must finish before a refresh interval or renewable lease duration is selected.

## Parallel Example: User Story 2

```text
Task: T012 Test bulk pagination, shared admission, and complete publication.
Task: T014 Test that the Refresh control queues the same worker.
Task: T013 Test cache retention after incomplete refresh (coordinate with T012 because they share test files).
```

## Implementation Strategy

### MVP First

1. Keep T001-T003 as recorded planning evidence.
2. Establish the SDK contract and cache-only route tests.
3. Move the four approved bulk reads into one worker and remove Mist calls from dashboard routes.
4. Add the Refresh queue and freshness states.
5. Verify that no dashboard state displays a sample record or a synthetic preview.
6. Run T004 during a scheduled maintenance window before selecting any refresh interval or renewable lease.

### Incremental Delivery

1. Keep the merged cache-only dashboard and fail-closed worker as the baseline.
2. Complete synthetic fixtures and offline browser journeys for stale, unavailable, and refresh-error states.
3. Keep the worker disabled until T004 establishes safe timing during a scheduled maintenance window.
4. Track per-port Insights parity only in issue #4330.

## Notes

- `[P]` marks tasks that can run in parallel after their dependencies pass.
- `[US1]`, `[US2]`, and `[US3]` map tasks to the user stories in `spec.md`.
- The user authorized source reuse with attribution. Keep the source license terms with any reused material.
- The worker, queue, and status display are implemented. Keep collection disabled until T004 runs during a scheduled maintenance window and approves timing.
- T020, T023, T024, and T031 cover the verified offline synthetic-data increment.
- T032 records the feature-scoped planning and documentation gates. Do not treat repository-wide task-audit findings outside this feature as #4220 defects.
