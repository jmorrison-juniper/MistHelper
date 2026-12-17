# Tasks: MSP Organization Snapshot Completeness

**Input**: Design documents from `specs/numbered/0/0/1/3/2/0/0/4/5254-msp-snapshot-completeness/` (`spec.md`, `plan.md`, `design/checklists/requirements.md`)
**Prerequisites**: `spec.md` and `plan.md` complete. No `data-model.md` exists, so the constrained fields cite `spec.md` FR IDs instead.

**Tests**: Requested. The two confirmed defects have failing transport reproductions.
The historical logs use the original test locations.
The final paging and grant tests reside in `tests/integration/web_portal/licensing_comparison/access/test_snapshot_completeness.py`.

**Organization**: Phase 1 writes the red reproduction. Phase 2 applies the shared structural change. Phases 3 and 4 map to the two P1 user stories. Phase 5 covers the P2 valid-evidence story. The final phase covers documentation, gates, and analysis.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: The task edits a different file and depends on no incomplete task.
- **[Story]**: Required only in user story phases.

## Phase 1: Setup and Red Reproduction

**Purpose**: Capture the failing evidence before any source edit.

- [X] T001 Record a baseline. It ran after the reproduction tests were present, and it records 2 failed and 65 passed by running `python -m pytest tests/integration/web_portal/licensing_comparison/access/test_transport_contract.py -q` in `C:\Users\jmorrison\.copilot\session-state\f667cb84-8966-47db-a012-863ebef4bd79\files\msp-completeness-worktree` and save the output to `C:\Users\jmorrison\.copilot\session-state\f667cb84-8966-47db-a012-863ebef4bd79\files\logs\5254-red-baseline.txt`
- [X] T002 [US1] Add a red test for FR-003. The first page declares total 3 and one row with a continuation. The second page declares total 2, page 2, and one row with no continuation. Expect zero choices and one explicit paging error.
- [X] T003 [US1] Add a sequence test for FR-001 in the final snapshot test module. The first page declares page 2. Expect zero choices and one explicit paging error.
- [X] T004 [US1] Add a sequence test for FR-002 in the final snapshot test module. A later page declares page 3 after page 1. Expect zero choices and one explicit paging error.
- [X] T005 [US1] Add a sequence test for FR-003 in the final snapshot test module. The second page declares limit 2 after page 1 declared limit 1. Expect zero choices and one explicit paging error.
- [X] T006 [US1] Add a sequence test for FR-004 in the final snapshot test module. The final page supplies too few rows. T029 covers excess rows separately.
- [X] T007 [US2] Add a red test for FR-006 and FR-011 in `tests/integration/web_portal/licensing_comparison/access/test_transport_contract.py`. The profile holds one valid MSP grant and one MSP grant whose `msp_id` is `None`. Expect zero choices and one explicit grant error.
- [X] T008 [US2] Add a service test for FR-007 in `tests/integration/web_portal/licensing_comparison/test_service.py`. The profile holds one valid MSP grant and one malformed MSP grant. The selected organization from the valid grant must not be read. Deviation: added after the source edit. See `design/analysis.md`.
- [X] T009 Run the new red tests with `python -m pytest tests/integration/web_portal/licensing_comparison/access/test_transport_contract.py tests/integration/web_portal/licensing_comparison/test_service.py -q -k "snapshot or malformed or paging_order"` and save the output to `C:\Users\jmorrison\.copilot\session-state\f667cb84-8966-47db-a012-863ebef4bd79\files\logs\5254-red.txt`. Only the two confirmed reproductions must fail before the source edit. The remaining new tests pin behavior that already passes.

**Checkpoint**: Each reproduction test fails against the unchanged `api.py`. Confirmed red results gate Phase 2.

## Phase 2: Foundational Structure (blocks all user stories)

**Purpose**: Apply the shared change from D1 and D2 in `plan.md`. No user story work starts before this phase finishes.

- [X] T010 Preserve `urlsplit` in `ContinuationLinks.target` in `src/interfaces/portals/licensing_comparison/api.py`. Inline the character check and reject non-string links before parsing. Remove only the `plain` helper to retain five class members. This applies FR-009.
- [X] T011 Reduce `PageState` to five fields in `src/interfaces/portals/licensing_comparison/api.py`. Remove `seen_org_ids`, add `frame: tuple[int, int] | None`, and derive the seen identifiers from `choices` in `MspPages.read`. This applies the five-member rule from `plan.md`.
- [X] T012 Run the existing transport contract tests with `python -m pytest tests/integration/web_portal/licensing_comparison/access/test_transport_contract.py -q` and confirm that all previously passing tests still pass.

**Checkpoint**: The refactor keeps all existing behavior. Only the two confirmed reproduction tests fail.

## Phase 3: User Story 1 - Refuse an inconsistent multi-page organization list (Priority: P1) 🎯 MVP

**Goal**: The read refuses an inconsistent sequence of pages, and accepts a consistent one.

**Independent Test**: Each inconsistent sequence in `spec.md` User Story 1 returns zero choices and one explicit error. The consistent two-page sequence returns both rows.

- [X] T013 [US1] Add `ContinuationLinks.snapshot` in `src/interfaces/portals/licensing_comparison/api.py`. The method requires `page == walk.page_number`, sets `walk.frame` on the first page, requires an equal `frame` on later pages, and requires `len(walk.choices) <= total`. This applies FR-001, FR-002, FR-003, and FR-004.
- [X] T014 [US1] Call `snapshot` from `ContinuationLinks.paging` in `src/interfaces/portals/licensing_comparison/api.py` and return `refuse` when it returns `False`. Keep `paging` under 25 lines and complexity 10. This applies FR-009 and FR-011.
- [X] T015 [US1] Pass `walk` to `paging` from `MspPages.read` in `src/interfaces/portals/licensing_comparison/api.py`. Keep `read` under 25 lines.
- [X] T016 [US1] Rerun the sequence tests from T002 through T006 with `python -m pytest tests/integration/web_portal/licensing_comparison/access/test_transport_contract.py -q -k "snapshot or paging_order"` and save the output to `C:\Users\jmorrison\.copilot\session-state\f667cb84-8966-47db-a012-863ebef4bd79\files\logs\5254-green-us1.txt`. Each test must pass.

**Checkpoint**: User Story 1 works independently.

## Phase 4: User Story 2 - Refuse a grant list that contains a malformed MSP grant (Priority: P1)

**Goal**: A malformed MSP grant prevents selected comparison reads and prevents unverified MSP selections in history exports.

**Independent Test**: A profile with one valid grant and one malformed grant returns zero choices and one grant error, and no license read happens.

- [X] T017 [US2] Change `DiscoveryRows.granted_msp_ids` in `src/interfaces/portals/licensing_comparison/api.py` to return `None` when a privilege is not a dict, or when a dict has `scope == "msp"` and an identifier that fails the rule. Remove the silent filter. This applies FR-006.
- [X] T018 [US2] Confirm that `OrganizationAccess.discover` returns the direct choice and one error when `granted_msp_ids` returns `None`, and that no MSP read happens. Keep `discover` at its existing length.
- [X] T019 [US2] Rerun the malformed tests from T007 and T008 with `python -m pytest tests/integration/web_portal/licensing_comparison/access/test_transport_contract.py tests/integration/web_portal/licensing_comparison/test_service.py -q -k "malformed"` and save the output to `C:\Users\jmorrison\.copilot\session-state\f667cb84-8966-47db-a012-863ebef4bd79\files\logs\5254-green-us2.txt`. Each test must pass.

**Checkpoint**: User Story 2 works independently.

## Phase 5: User Story 3 - Keep valid evidence accepted (Priority: P2)

**Goal**: Valid reads keep their current result.

**Independent Test**: A valid zero-total page and a valid two-page sequence still complete as before.

- [X] T020 [P] [US3] Confirm the existing valid zero-total test and the two-page accumulation test still pass with `python -m pytest tests/integration/web_portal/licensing_comparison/access/test_transport_contract.py -q -k "complete_empty or accumulates"`.
- [X] T021 [P] [US3] Cite the existing positive test `test_msp_discovery_accumulates_every_page` in `tests/integration/web_portal/licensing_comparison/access/test_transport_contract.py`. No new positive test was added. Expect two rows and no error. This keeps FR-008 under test.

**Checkpoint**: Valid evidence still passes every check.

## Phase 6: Polish and Cross-Cutting Concerns

- [X] T022 Update `documentation/licensing-comparison.md` with the MSP completeness rules, the malformed grant refusal, and the honesty boundary from `spec.md`. Write short STE sentences with no semicolons.
- [X] T023 Create `changelog.d/issue-5254-msp-snapshot-completeness.md` with one `###` heading and one bullet per change type that names issue 5254.
- [X] T024 Run Ruff, Black, mypy, Bandit, and the complexity gate on each changed source and test file. Save the output to `C:\Users\jmorrison\.copilot\session-state\f667cb84-8966-47db-a012-863ebef4bd79\files\logs\5254-gates.txt`.
- [X] T025 Run the licensing integration, E2E, unit history, and worker selection. Save the output to `C:\Users\jmorrison\.copilot\session-state\f667cb84-8966-47db-a012-863ebef4bd79\files\logs\5254-regression.txt`.
- [X] T026 Write `design/analysis.md` in the managed feature directory with the cross-artifact consistency check across `spec.md`, `plan.md`, and `tasks.md`.
- [X] T027 Move the new tests into the bounded snapshot test module. Preserve the existing transport helpers and service helpers. Record the structural correction for analysis finding C1.
- [X] T028 Clarify FR-007 and the operator guide. Preserve independent direct grants in history exports. Record the scope correction for analysis finding I1.
- [X] T029 Add an excess-row parameter to the existing transport row-count test. Add a history export assertion for all three formats. Verify the three focused test files. Result: 104 passed in `5254-final-focused.txt`.
- [ ] T030 Commit the explicit feature manifest. Run the required post-commit preflight and both quality ratchets. Build the exact local candidate and open its pull request.
- [ ] T031 Require current-main checks and CodeQL on the exact candidate. Complete the protected squash merge and verify its tree.
- [ ] T032 Verify the main image revision. Replace only the application container. Restore the restricted local forwarding connection and verify portal health.

T030 depends on T024 through T029.
T031 depends on T030, and T032 depends on T031.
Record final merge and deployment evidence on the issue after the pull request closes.
Do not commit to a merged feature branch merely to change these task markers.

## Dependencies & Execution Order

- Phase 1 (red) runs first, and it gates every source edit.
- Phase 2 blocks Phases 3 through 5.
- Phases 3 and 4 are independent of each other after Phase 2, but both edit `api.py`, so run them in sequence.
- Phase 5 depends on Phase 3.
- Phase 6 depends on every earlier phase.

## Parallel Example

After Phase 2, one reader can draft T022 and T023 while the implementer completes T013 through T015.

## Implementation Strategy

1. Complete Phase 1. Confirm that the two defect reproductions fail before the source repair.
2. Complete Phase 2 and confirm the existing tests still pass.
3. Complete User Story 1 as the MVP. Run its tests.
4. Complete User Story 2, then User Story 3.
5. Complete Phase 6 and write the analysis.
