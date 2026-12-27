# Tasks: Windows Restore Verification Cost

**Input**: `spec.md` and `plan.md` in this directory. Evidence is in `design/evidence.md`.

## Phase 1: Evidence

- [x] T001 Record the uninstrumented baseline with test call 282.15 seconds and exit code 0. (delivered: design/evidence.md)
- [x] T002 Record the profile rows and the microbenchmark medians. (delivered: design/evidence.md)

## Phase 2: User Story 1 - Load Windows libraries once (Priority: P1)

- [x] T003 [US1] Add a cross-platform test that counts Windows library constructions in tests/unit/prod_readiness/operations/execution/firmware/policy/recovery/selection/test_windows_access.py (delivered: tests/unit/prod_readiness/operations/execution/firmware/policy/recovery/selection/test_windows_access.py)
- [x] T004 [US1] Add the library pair class to src/operations/execution/firmware_policy/recovery/backup.py (delivered: src/operations/execution/firmware_policy/recovery/backup.py)
- [x] T005 [US1] Use the library pair in the ACL reader, SID conversion, and reparse-point open in src/operations/execution/firmware_policy/recovery/backup.py (delivered: src/operations/execution/firmware_policy/recovery/backup.py)

## Phase 3: User Story 2 - Check the source once before each write (Priority: P1)

- [x] T006 [US2] Add the verification-count test in tests/integration/firmware_policy/test_preparation.py (delivered: tests/integration/firmware_policy/test_preparation.py)
- [x] T007 [US2] Add the source-change-during-read test in tests/integration/firmware_policy/test_preparation.py (delivered: tests/integration/firmware_policy/test_preparation.py)
- [x] T008 [US2] Remove the pre-read freshness check from RestoreWorkflow._write in src/operations/execution/firmware_policy/recovery/workflow.py (delivered: src/operations/execution/firmware_policy/recovery/workflow.py)

## Phase 4: User Story 3 - Keep digest bytes identical (Priority: P2)

- [x] T009 [US3] Add the digest equivalence test in tests/unit/prod_readiness/operations/execution/firmware/policy/changes/test_backup.py (delivered: tests/unit/prod_readiness/operations/execution/firmware/policy/changes/test_backup.py)
- [x] T010 [US3] Change PolicyBackup.digest to one encoder call per record in src/operations/execution/firmware_policy/recovery/backup.py (delivered: src/operations/execution/firmware_policy/recovery/backup.py)

## Phase 5: Measurement and documentation

- [x] T011 Run one uninstrumented scale test after T004 to T008 and record the duration in design/evidence.md (delivered: design/evidence.md, one combined run that also included T010)
- [x] T012 Run one uninstrumented scale test after T010 and record the duration in design/evidence.md (delivered: design/evidence.md, same combined run as T011)
- [x] T013 [US4] Add a test-specific budget only if T012 exceeds 120 seconds, with the measured duration in the test docstring (delivered: tests/integration/firmware_policy/test_scale.py)
- [x] T014 Correct the Windows reader sentence in documentation/backup-restoration.md (delivered: documentation/backup-restoration.md)
- [x] T015 Add changelog.d/issue-5705-windows-backup-check-cost.md (delivered: changelog.d/issue-5705-windows-backup-check-cost.md)

## Phase 6: Gates

- [x] T016 Run the focused tests and the relevant gates named in plan.md (delivered: design/evidence.md, "Focused and gate results")
- [ ] T017 Commit one issue-focused change and open a pull request that references #5705
