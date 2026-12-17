# Tasks: Licensing comparison parity

**Input**: [Specification](spec.md), [plan](plan.md), and the artifacts under `design/`.

**Tests**: The user requires focused regression, integration, and browser tests.
Mark a task complete only after its files and applicable evidence exist.
Optional commit hooks remain deferred until a coherent change passes the local gates.
No mandatory task hook is enabled.

## Phase 1: Setup

- [x] T001 Pin source behavior and source fixture evidence in `design/research.md`. (delivered: design/research.md)
- [x] T002 Define the report, input, and account boundaries in `design/contracts/comparison.md`. (delivered: design/contracts/comparison.md)

## Phase 2: Foundational

- [x] T003 Add incomplete MSP page regression tests under `tests/integration/web_portal/licensing_comparison/access/` for FR-002 and FR-003.
- [x] T004 Implement strict SDK continuation in `src/interfaces/portals/licensing_comparison/api.py` for FR-002 and FR-003.
- [x] T005 Refuse incomplete discovery before organization reads in `src/interfaces/portals/licensing_comparison/service.py`, per `design/data-model.md`, Comparison input.organization_ids, for FR-003 and FR-019.

## Phase 3: User Story 1 - Equal organization values

**Goal**: Preserve complete access and equal license and inventory values.
**Independent test**: Two synthetic organizations show distinct usage and entitlement, with explicit incomplete totals after a failed read.

- [x] T006 [US1] Test sparse maps and inventory classes in `tests/e2e/web_portal/licensing_comparison/shared_views/test_layout.py` for FR-005 through FR-007 and FR-014.
- [x] T007 [US1] Correct count normalization and device totals in `src/interfaces/portals/licensing_comparison/static/licensing_comparison.js`, per `design/data-model.md`, Organization result.summary and Organization result.entitled.

## Phase 4: User Story 2 - One purchase pool

**Goal**: Match the pinned source purchase fixture without copying unsafe parsing.
**Independent test**: Purchases four, entitlement five, and usage three produce minus one.

- [x] T008 [P] [US2] Test separate manual entitlement and invalid values in `tests/integration/web_portal/licensing_comparison/test_service.py` for FR-012 and FR-013.
- [x] T009 [US2] Validate manual entitlement in `src/interfaces/portals/licensing_comparison/service.py`, per `design/data-model.md`, Comparison input.manual_rows.
- [x] T010 [US2] Preserve manual entitlement in `src/interfaces/portals/licensing_comparison/comparison.py`, per `design/data-model.md`, Organization result.summary and Organization result.entitled.
- [x] T011 [US2] Test source bundle and direct overlap fixtures in `tests/e2e/web_portal/licensing_comparison/shared_views/test_layout.py` for FR-008 through FR-011.
- [x] T012 [US2] Replace per-organization purchase controls with a global pool in `src/interfaces/portals/licensing_comparison/static/licensing_comparison.js`, per `design/data-model.md`, Comparison input.purchased_amounts and Purchase calculation.
- [x] T013 [US2] Add distinct manual entitlement controls and versioned state in `src/interfaces/portals/licensing_comparison/static/licensing_comparison.js`, per `design/data-model.md`, Browser working state.
- [x] T014 [US2] Explain purchase-minus-entitlement and automatic MSP access in `src/interfaces/portals/licensing_comparison/templates/licensing_comparison.html` for FR-009 and FR-020.

## Phase 5: User Story 3 - Export and usability

**Goal**: Export the visible report and preserve the usable browser workflow.
**Independent test**: Three visible organization rows, totals, and remaining counts match the downloaded CSV at desktop and narrow widths.

- [x] T015 [P] [US3] Test flat CSV validation, formulas, quoting, and private output in `tests/integration/web_portal/licensing_comparison/access/test_licensing_comparison_export_rows.py` for FR-015 and FR-016.
- [x] T016 [US3] Validate flat reports and dynamic columns in `src/interfaces/portals/licensing_comparison/export/__init__.py`, per `design/data-model.md`, Normalized report.
- [x] T017 [US3] Export visible table cells in `src/interfaces/portals/licensing_comparison/static/licensing_comparison.js` for FR-015.
- [x] T018 [US3] Verify saved state, invalidation, logout, and 390-pixel controls in `tests/e2e/web_portal/licensing_comparison/shared_views/test_layout.py` for FR-004, FR-017 through FR-020, and FR-024.

## Phase 6: Verification and delivery

- [x] T019 Document intentional source differences in `documentation/licensing-comparison.md` and one `changelog.d/issue-5233-licensing-parity.md` fragment for FR-023.
- [x] T020 Execute `design/quickstart.md`, the operator/history regressions, and applicable local gates. Record actual results in `analysis.md`.
- [x] T021 Complete non-destructive Spec Kit analysis of `spec.md`, `plan.md`, and `tasks.md`.
- [ ] T022 Commit explicit feature files, create the protected pull request, and monitor CI for FR-022.
- [ ] T023 Merge the exact validated head and deploy that revision, with evidence in `analysis.md`, for SC-006.

## Dependencies and execution order

T001 and T002 precede implementation.
T003 precedes T004 and T005.
US1 depends on the foundational boundary.
US2 depends on US1 count normalization.
US3 depends on US2 calculations.
Verification and delivery depend on every story.

The discovery implementation can proceed independently of browser implementation after setup.
US2 manual service tests can proceed alongside browser tests.
US3 CSV validation tests can proceed alongside browser journey work.
Do not edit the same file concurrently.

## Implementation strategy

The minimum useful increment is complete discovery with correct organization values.
Next, restore aggregate calculations and distinct manual entitlement.
Then export the same visible report.
Deliver all requested increments together after local and protected remote checks.

The task list has 23 tasks: two setup, three foundation, two US1, seven US2, four US3, and five delivery tasks.
Every task follows the checkbox, identifier, story-label, and path format.
