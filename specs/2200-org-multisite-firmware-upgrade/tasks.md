# Tasks: Organization Multi-Site Firmware Upgrade

**Issue**: #2475
**Source**: The specification files in this directory

## Phase 1: Verify the Contracts

- [x] T001 Record the OpenAPI AP-only description for `POST /api/v1/orgs/{org_id}/devices/upgrade`. Evidence: `specs/2200-org-multisite-firmware-upgrade/research.md`.
- [x] T002 Add a contract test for the conflicting `device_type` values. Evidence: `tests/unit/upgrade_portal/test_org_upgrade_service.py`.
- [x] T003 Add a contract test for the conflicting `firmware_type` values. Evidence: `tests/unit/upgrade_portal/test_org_upgrade_service.py`.
- [x] T004 Record the conflicting saved organization guide example. Evidence: `specs/2200-org-multisite-firmware-upgrade/research.md`.
- [x] T005 Verify the existing site and SSR routes in `src/operations/execution/firmware/upgrade_service.py`. Evidence: `tests/unit/upgrade_portal/test_upgrade_service_plan.py`.

## Phase 2: Model the Aggregate

- [x] T006 Add a durable aggregate operation record. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T007 Add durable child operation records. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T008 Store child identity, route, scope, organization, site, and family. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T009 Store target identifiers, request body, status, and errors. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T010 Store submit claims and cancel claims. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T011 Add atomic conditional updates for every claim. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T012 Recover an incomplete claimed child as `unknown`. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.

## Phase 3: Build the Mixed Plan

- [x] T013 Build an immutable target snapshot. The class `DeviceTarget` is frozen. Evidence: `src/operations/execution/firmware/upgrade_service.py`.
- [x] T014 Verify organization ownership for every selected site. Evidence: `src/interfaces/portals/upgrade_portal/app/routes/org_upgrade.py`.
- [x] T015 Verify site ownership for every selected target. Evidence: `src/interfaces/portals/upgrade_portal/app/routes/org_upgrade.py`.
- [x] T016 Create at most one organization AP child. A plan with more than one access point version uses site children instead. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T017 Set `all_sites` to false for the AP child. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T018 Set `device_type` and `firmware_type` to `ap`. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T019 Route switch groups by site through `upgrade_service.py`. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T020 Route Junos gateway groups by site through `upgrade_service.py`. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T021 Keep the organization SSR route for classified SSR targets. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T022 Reject every Mist Edge target. The allow list `SUPPORTED_DEVICE_TYPES` holds only AP, switch, and gateway. Evidence: `src/interfaces/portals/upgrade_portal/upgrade/options.py`.
- [x] T023 Store stable child identifiers before confirmation. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.

## Phase 4: Build the Seamless UI

- [x] T024 Keep the sequence organization, mode, sites, options, confirmation, and progress. Evidence: `tests/e2e/upgrade_portal/test_org_upgrade_flow.py`.
- [ ] T025 Use AP, switch, and gateway terms in all operator text. Open: issue #3222.
- [x] T026 Add family and target controls to the options page. Evidence: `src/interfaces/portals/upgrade_portal/app/assets/templates/upgrade/org_options.html`.
- [ ] T027 Show each child route and target count on the confirmation page. Open: issue #3222.
- [ ] T028 Show family-specific warnings on the confirmation page. Open: issue #3222.
- [x] T029 Show one progress row for every child. Evidence: `src/interfaces/portals/upgrade_portal/app/assets/templates/upgrade/org_progress.html`.
- [x] T030 Show partial, failed, unknown, and unsubmitted states. Evidence: `src/interfaces/portals/upgrade_portal/app/assets/templates/upgrade/org_progress.html`.
- [x] T031 Show cancel status and cancel errors for every child. Evidence: `src/interfaces/portals/upgrade_portal/upgrade/org_cancel_outcomes.py`.
- [ ] T032 Keep every driven control under a stable `data-testid`. Open: no issue yet. The Back link of the confirmation page has no `data-testid`. Each other control of the three pages has one.

## Phase 5: Protect Submission

- [x] T033 Verify the authenticated owner before each action. Evidence: `src/interfaces/portals/upgrade_portal/app/routes/org_upgrade.py`.
- [x] T034 Verify the active organization before each action. Evidence: `src/interfaces/portals/upgrade_portal/app/routes/org_upgrade.py`.
- [x] T035 Verify every site and target before submission. The start accepts only the stored plan, and the save step checks each site and target. Evidence: `src/interfaces/portals/upgrade_portal/app/routes/org_upgrade.py`.
- [x] T036 Verify every required site lock before each child claim. Evidence: `src/interfaces/portals/upgrade_portal/app/routes/org_upgrade.py`.
- [ ] T037 Store and verify the canonical confirmation plan hash. Open: no issue yet. The start request does not name the plan that the operator read.
- [x] T038 Require the exact confirmation text. Evidence: `src/interfaces/portals/upgrade_portal/app/routes/org_upgrade.py`.
- [x] T039 Require a valid CSRF token for every browser write. Evidence: `src/interfaces/portals/upgrade_portal/app/security.py`.
- [ ] T040 Reject a stale confirmation after any plan change. Open: no issue yet. An old confirmation page can start a newer plan of the same browser session.
- [x] T041 Reject a repeated submit after a child claim. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.

## Phase 6: Enforce One Write Attempt

- [x] T042 Use a session with zero SDK retries. Evidence: `src/operations/execution/firmware/org_upgrade_service.py`.
- [x] T043 Use transport adapters with zero retries. Evidence: `src/operations/execution/firmware/org_upgrade_service.py`.
- [x] T044 Refuse a write session that permits retries. Evidence: `src/operations/execution/firmware/org_upgrade_service.py`.
- [x] T045 Claim each child before its cloud request. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- T046 Increment `write_attempts` only during the first claim. Retired: the claim identity and the `planned` state prove one attempt, and the service has no `write_attempts` counter. Proof: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T047 Send one cloud request for each claimed child. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T048 Store `unknown` after an uncertain write result. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T049 Never replay an `unknown` or claimed child. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T050 Reconcile unknown children with read operations only. Evidence: `src/interfaces/portals/upgrade_portal/upgrade/org_reconcile.py`.

## Phase 7: Aggregate Status and Cancellation

- [x] T051 Derive the aggregate display state from child states. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T052 Preserve child detail when the aggregate is partial. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T053 Preserve every accepted child after a later failure. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T054 Mark untouched children as `not_submitted`. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T055 Require owner, organization, confirmation, and CSRF checks for cancel. Evidence: `src/interfaces/portals/upgrade_portal/app/routes/org_upgrade.py`.
- [x] T056 Select each cancel route from the stored child route. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T057 Claim each child cancel before the cloud request. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T058 Send no automatic cancel retry. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T059 Store `cancel_unknown` after an uncertain cancel result. Evidence: `src/operations/execution/firmware/aggregate_upgrade_service.py`.
- [x] T060 State that cancellation does not restore firmware. Evidence: `src/interfaces/portals/upgrade_portal/app/assets/templates/upgrade/org_confirm.html`.

## Phase 8: Unit Tests

- [x] T061 Test AP aggregation across many sites. The browser test covers this behavior. Evidence: `tests/e2e/upgrade_portal/journeys/test_upj_multisite_journeys.py`.
- [x] T062 Test switch grouping by site and version. Evidence: `tests/unit/upgrade_portal/test_upgrade_service_plan.py`. Evidence: `tests/contract/upgrade_portal/test_org_upgrade_routes.py`.
- [x] T063 Test Junos gateway grouping by site and version. Evidence: `tests/unit/upgrade_portal/test_upgrade_service_plan.py`. Evidence: `tests/e2e/upgrade_portal/journeys/test_upj_multisite_journeys.py`.
- [x] T064 Test SSR classification and organization routing. Evidence: `tests/unit/upgrade_portal/test_upgrade_service_classify.py`. Evidence: `tests/unit/upgrade_portal/test_upgrade_service_plan.py`.
- [x] T065 Test Mist Edge rejection. The test uses a `router` type, and the same allow list refuses a Mist Edge type. Evidence: `tests/unit/upgrade_portal/test_upgrade_options.py`.
- [x] T066 Test aggregate state calculation. Evidence: `tests/unit/prod_readiness/operations/execution/firmware/upgraders/aggregations/test_aggregate_mixed_cancel_state.py`.
- [x] T067 Test submit and cancel claim transitions. Evidence: `tests/unit/firmware/test_aggregate_upgrade_service.py`.
- [ ] T068 Test stale plan hash rejection. Open: no issue yet. No test covers a confirmation page that is older than the stored plan.

## Phase 9: Contract Tests

- [x] T069 Test the AP-only organization request body. Evidence: `tests/unit/upgrade_portal/test_org_upgrade_service.py`.
- [x] T070 Test each site request body from `upgrade_service.py`. Evidence: `tests/unit/upgrade_portal/test_upgrade_service_body.py`.
- [x] T071 Test the organization SSR request body. Evidence: `tests/unit/upgrade_portal/test_upgrade_service_body.py`.
- [x] T072 Test cloud identifier storage for each route. Evidence: `tests/unit/upgrade_portal/test_upgrade_service_invoke.py`. Evidence: `tests/unit/upgrade_portal/test_org_upgrade_service.py`.
- [x] T073 Test malformed and empty cloud answers. Evidence: `tests/unit/upgrade_portal/test_org_upgrade_service.py`.
- [x] T074 Test status and cancel answer normalization. Evidence: `tests/unit/firmware/test_aggregate_upgrade_service.py`.
- [x] T075 Keep every contract test offline. Evidence: `tests/contract/upgrade_portal/conftest.py`.

## Phase 10: Integration Tests

- [x] T076 Test one aggregate with AP, switch, Junos, and SSR children. Evidence: `tests/unit/firmware/test_aggregate_upgrade_service.py`.
- [x] T077 Test partial submission after a child failure. Evidence: `tests/integration/test_aggregate_upgrade_flow.py`.
- [x] T078 Test process loss after a durable claim. Evidence: `tests/unit/firmware/test_aggregate_upgrade_service.py`.
- [x] T079 Test an uncertain cloud answer. Evidence: `tests/contract/upgrade_portal/test_org_upgrade_routes.py`.
- [x] T080 Test duplicate form posts and replay prevention. Evidence: `tests/contract/upgrade_portal/test_org_upgrade_routes.py`.
- [x] T081 Test cross-user operation access. Evidence: `tests/contract/upgrade_portal/test_org_child_controls_routes.py`.
- [x] T082 Test a site from another organization. Evidence: `tests/contract/upgrade_portal/test_issue_3439_later_site_checks.py`. Evidence: `tests/contract/upgrade_portal/test_org_site_records_routes.py`.
- [x] T083 Test lock loss before a later child claim. Evidence: `tests/unit/firmware/test_aggregate_upgrade_service.py`.
- [x] T084 Test mixed cancellation results. Evidence: `tests/unit/firmware/test_aggregate_upgrade_service.py`.

## Phase 11: Playwright Tests

- [x] T085 Test the complete six-page sequence. Evidence: `tests/e2e/upgrade_portal/test_org_upgrade_flow.py`. Evidence: `tests/e2e/upgrade_portal/journeys/test_crosscut_journeys.py`.
- [x] T086 Test an AP-only selection. Evidence: `tests/e2e/upgrade_portal/journeys/test_upj_multisite_journeys.py`.
- [x] T087 Test a switch-only selection. Evidence: `tests/e2e/upgrade_portal/journeys/test_upj_multisite_journeys.py`.
- [x] T088 Test a gateway-only selection. Evidence: `tests/e2e/upgrade_portal/journeys/test_upj_multisite_journeys.py`.
- [x] T089 Test a mixed selection. Evidence: `tests/e2e/upgrade_portal/journeys/test_upj_multisite_journeys.py`.
- [ ] T090 Test the confirmation gate and stale confirmation refusal. Open: no issue yet. The tests cover the typed word, but no browser test covers a stale confirmation page.
- [x] T091 Test progress after a browser reload. Evidence: `tests/e2e/upgrade_portal/test_org_start_double_click.py`.
- [x] T092 Test cancellation with partial and unknown results. Evidence: `tests/e2e/upgrade_portal/test_org_ended_child_cancel_journey.py`. Evidence: `tests/e2e/upgrade_portal/test_org_cancel_outcomes_journey.py`.

## Phase 12: Validation

- T093 Run the focused unit, contract, and integration tests. Retired: this was a delivery step, and the change is merged. Proof: PR #2500.
- T094 Run the Playwright suite with network stand-ins. Retired: this was a delivery step, and the change is merged. Proof: PR #2500.
- T095 Run the full offline portal suite. Retired: this was a delivery step, and the change is merged. Proof: PR #2500.
- [x] T096 Verify that the socket guard blocks outbound traffic. Evidence: `tests/contract/upgrade_portal/test_health.py`.
- T097 Grade every changed Markdown file with the STE linter. Retired: this was a delivery step, and the change is merged. Proof: PR #2500.
- T098 Confirm that no live Mist write ran. Retired: this was a delivery step, and the change is merged. Proof: PR #2500.

## Dependency Order

Complete T001 through T005 before route implementation.

Complete T006 through T012 before submission work.

Complete T013 through T023 before the confirmation UI.

Complete T033 through T050 before cancellation work.

Complete all implementation tasks before T093 through T098.
