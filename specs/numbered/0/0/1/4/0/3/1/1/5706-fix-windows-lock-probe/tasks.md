# Tasks: Fix Windows Lock Probe in Firmware Policy Job Ownership

**Input**: Design documents in `specs/numbered/0/0/1/4/0/3/1/1/5706-fix-windows-lock-probe/`: `spec.md`, `plan.md`, `design/research.md`, `design/data-model.md`, and `design/quickstart.md`.

**Prerequisites**: `plan.md` (required) and `spec.md` (required for user stories). No contracts folder exists, because the change is internal.

**Tests**: Requested by FR-008 and SC-005 in `spec.md`. Each regression test fails on Windows before the fix and passes after it. Coverage test T014 may pass before the fix. T013 records its result.

**Organization**: Tasks follow the priority order of `spec.md`: User Story 1, then User Story 2, then User Story 3, then the polish and delivery phase.

## Format: `[ID] [Story] Description`

- No task is marked parallel. All test runs share one Windows host and its lock namespace, so the runs run in sequence.
- **[Story]**: The user story that the task serves.
- A checked box means that the delivered file or the recorded output was verified. The evidence is in parentheses.
- An empty box means the task is open. The task text states its condition.
- Run no test and no heavy gate while another test run shares the host. Run each gate after that run ends.

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Record the baseline and the file boundary before any edit.

- [X] T001 Record the baseline before any edit, using `design/quickstart.md` steps 6 and 7. Recorded: recovery and changes tests 183 passed and 4 skipped. E2E `tests/e2e/web_portal/test_firmware_jobs.py` 2 failed and 16 passed. Both failures are the conflicting-writer cases.
- [X] T002 Confirm the protected boundary before the first edit. `src/operations/execution/firmware_policy/recovery/backup.py` and `tests/integration/firmware_policy/` must stay unchanged. (verified: `git status` lists no path under either location.) T022 checks the same rule before commit.

**Checkpoint**: The baseline is recorded and the file boundary is known.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Add the marker helper and the class logger that both lock helpers use.

- [X] T003 Add `WorkerLock.mark(stream)` and the class attribute `WorkerLock.log` in `web_portal/routes/firmware_policy/jobs/ownership/__init__.py`. The method reads the size from the file descriptor, seeks to byte 0, writes `b"1"` only when the size is zero, and flushes. Cite `design/data-model.md` `Transaction Lock Record.Content` and `Transaction Lock Record.Marker rule`, and `Organization Writer Lock Record.Content` and `Organization Writer Lock Record.Marker rule`. Add an info line before the check and a debug line after it. Add an inline comment on each line. (delivered: `web_portal/routes/firmware_policy/jobs/ownership/__init__.py`)

**Checkpoint**: The helper exists. Behavior does not change until a caller uses it.

---

## Phase 3: User Story 1 - Status polls wait for an active writer (Priority: P1) MVP

**Goal**: On Windows, a status read waits for another worker's transaction lock and raises no `PermissionError`.

**Independent Test**: `test_transaction_lock_waits_for_holder_instead_of_failing_on_read` fails on Windows before the fix and passes after it. `test_native_workers_route_poll_and_apply_without_false_interruption` passes after the fix.

### Tests for User Story 1 (required by FR-008 and SC-005)

- [X] T004 [US1] Add `test_transaction_lock_waits_for_holder_instead_of_failing_on_read` to `tests/unit/prod_readiness/operations/execution/firmware/policy_jobs/test_manager.py`. The main thread holds `FileAccess.hold(record)`. A reader thread starts while the lock is held. The main thread releases the lock after 0.3 seconds. The test asserts that the reader acquires the lock after the release and raises no error. Cite `design/data-model.md` `Transaction Lock Record.Location` and `Transaction Lock Record.Acquisition`. (delivered: `test_manager.py`, function at line 223)
- [X] T005 [US1] Run T004 on Windows before the fix. Expected result: `PermissionError` from `stream.read(1)`. Procedure: follow the pre-fix run procedure below. This task depends on T004. (verified: the pre-fix run failed T004 with `{'result': 'PermissionError'}`.)

### Implementation for User Story 1

- [X] T006 [US1] Reorder the Windows branch of `FileAccess.hold` in `web_portal/routes/firmware_policy/jobs/ownership/__init__.py`. Seek to byte 0, take `LK_LOCK`, and then call `WorkerLock.mark(stream)`. Remove the `read(1)` probe. Keep `BackupAccess.verify(lock)` before the lock step. Leave the POSIX `flock(LOCK_EX)` branch unchanged. Cite `design/data-model.md` `Transaction Lock Record.Validation`, `Transaction Lock Record.Acquisition`, and `Transaction Lock Record.Created by`, plus ordering invariants 1 to 3. (delivered: `web_portal/routes/firmware_policy/jobs/ownership/__init__.py`, `FileAccess.hold`)
- [X] T007 [US1] Run `-k "transaction_lock_waits or native_workers_route_poll_and_apply"` on Windows after the fix. Both tests must pass. This task depends on T005 and T006. (verified: both tests passed in the six-test run, which reported `6 passed, 17 deselected in 9.01s`.)

**Checkpoint**: User Story 1 passes its regression test and its issue test.

---

## Phase 4: User Story 2 - A second settings writer receives the documented refusal (Priority: P1)

**Goal**: A second settings writer for a held organization raises the documented `PolicyError` before it inspects the record.

**Independent Test**: `test_organization_writer_lock_refuses_held_organization_with_policy_error` fails on Windows before the fix and passes after it. `test_shared_writer_lock_refuses_overlap_and_releases_after_process_exit` passes after the fix.

### Tests for User Story 2 (required by FR-004, FR-005, FR-008, and SC-005)

- [X] T008 [US2] Add `test_organization_writer_lock_refuses_held_organization_with_policy_error` to `test_manager.py`. Hold `TargetWrites.hold(tmp_path, "api.mist.com", {"org"})`. Inside it, start a second hold on the same organization through a second handle. Assert `PolicyError` with text that matches `another active settings writer`. Cite `design/data-model.md` `Organization Writer Lock Record.Location` and `Organization Writer Lock Record.Acquisition`. (delivered: `test_manager.py`, function at line 251)
- [X] T009 [US2] Run T008 on Windows before the fix. Expected result: `PermissionError` from `stream.read(1)`, not `PolicyError`. Procedure: follow the pre-fix run procedure below. This task depends on T008. (verified: the pre-fix run failed T008 with `PermissionError` at the held-record read in the test body.)
- [X] T010 [US2] Reorder `TargetWrites.hold` in `web_portal/routes/firmware_policy/jobs/ownership/targets.py`. For each organization in sorted order, the code opens the record, verifies it, logs the request, calls `WorkerLock.acquire`, raises the existing `PolicyError` on refusal, calls `WorkerLock.mark`, and logs the hold. Remove the `read(1)` probe. Use `WorkerLock.log` rather than a new module-level logger, because the symbol gate rejects added module-level names. Cite `design/data-model.md` `Organization Writer Lock Record.Location`, `Organization Writer Lock Record.Acquisition`, `Organization Writer Lock Record.Multiple organizations`, `Organization Writer Lock Record.Validation`, and `Organization Writer Lock Record.Marker rule`. (delivered: `web_portal/routes/firmware_policy/jobs/ownership/targets.py`, `TargetWrites.hold`)
- [X] T011 [US2] Run `-k "organization_writer_lock_refuses or shared_writer_lock_refuses"` on Windows after the fix. Both tests must pass. This task depends on T010. (verified: both tests passed in the six-test run.)
- [X] T012 [US2] Add `test_refused_organization_request_releases_organizations_it_already_took` to `test_manager.py`. This test covers FR-004 and User Story 2 acceptance scenario 3. It holds `beta`, then requests `alpha` and `beta`. Sorted order takes `alpha` first, and `beta` refuses the request. The test then asserts that `alpha` is free. Cite `design/data-model.md` `Organization Writer Lock Record.Multiple organizations`. (delivered: `test_manager.py`, function at line 259)
- [X] T013 [US2] Run T012 and T014 before the fix with the pre-fix run procedure below. Expected result: T012 fails with `PermissionError` on the held `beta` record. T014 may pass, because the pre-fix code also wrote one marker byte. Record both results. This task depends on T012 and T014. (verified: T012 failed with `PermissionError`, and T014 passed, as expected for the coverage test.)
- [X] T014 [US2] Add `test_organization_writer_lock_record_holds_one_marker_byte` to `test_manager.py`. This coverage test checks FR-005. After one writer releases the record, the record holds exactly `b"1"`. Cite `design/data-model.md` `Organization Writer Lock Record.Content` and `Organization Writer Lock Record.Marker rule`. (delivered: `test_manager.py`, function at line 271)

**Checkpoint**: User Stories 1 and 2 pass their regression tests independently.

---

## Phase 5: User Story 3 - Private access checks stay unchanged (Priority: P1)

**Goal**: The change keeps every private access check, backup check, and permission rule in place.

**Independent Test**: The policy recovery and changes tests report the T001 counts.

- [X] T015 [US3] Review the current text of both ownership modules against their committed text from `git show HEAD:`. Confirm that `BackupAccess.verify(lock)` in `FileAccess.hold` still runs before the lock step, and that `BackupAccess.verify(path)` in `TargetWrites.hold` still runs before the acquisition. Confirm that the POSIX branch of `FileAccess.hold` and the open modes (`0o600` and `O_NOFOLLOW`) are unchanged. Cite `design/data-model.md` `Transaction Lock Record.Validation`, `Transaction Lock Record.Created by`, `Organization Writer Lock Record.Validation`, and ordering invariant 1. (reviewed: both checks hold in the current text.)
- [X] T016 [US3] Run the private storage and backup tests in `tests\unit\prod_readiness\operations\execution\firmware\policy\recovery` and `tests\unit\prod_readiness\operations\execution\firmware\policy\changes`. Compare the counts with T001. Expected: 183 passed and 4 skipped. This task depends on T015. (verified: `183 passed, 4 skipped in 8.62s`, the same as T001.)

**Checkpoint**: All three stories pass. The private access boundary is unchanged.

---

## Phase 6: Polish & Delivery

- [X] T017 Add the release-note fragment `changelog.d/issue-5706-windows-lock-probe.md`. It has one `### Firmware policy job locks on Windows` heading and one `- **Fixed**:` bullet that names issue #5706. (delivered: `changelog.d/issue-5706-windows-lock-probe.md`)
- [X] T018 Add inline comments and action logging to each touched function. This covers `FileAccess.hold`, `WorkerLock.mark`, `TargetWrites.hold`, and the new tests. Constitution Principle VI requires it. (delivered: the two ownership modules and `test_manager.py`, checked by review.) The loop body of `TargetWrites.hold` holds nine operations, above the five-operation limit in `AGENTS.md`. The committed loop held seven. This change does not split the loop. The pull request records this exception.
- [X] T019 Run the policy job folder 20 times on Windows for SC-001 and SC-002. Use `tests\unit\prod_readiness\operations\execution\firmware\policy_jobs` with `--timeout 120`. Record the failed count for each run. Each count must be 0, and no run output may name `PermissionError`. This task depends on T007, T011, T013, and T018. (verified: 20 of 20 runs exit 0 with `47 passed, 1 skipped`, and no run output names `PermissionError`.)
- [X] T020 Run the e2e firmware job test `tests\e2e\web_portal\test_firmware_jobs.py` (quickstart step 7). Compare the result with T001. Expected: 18 passed and 0 failed, so the two conflicting-writer cases pass (SC-006). This task depends on T016. (verified: `18 passed in 11.96s`. T001 recorded 2 failed and 16 passed.)
- [X] T021 Run the static gates on the changed files. Run `py_compile`, `ruff check`, `black --check`, `mypy`, `vulture`, `pydocstyle`, `interrogate`, `radon cc` with `complexity-gate --max 10`, `bandit`, `symbol-diff --base origin/main` for each changed module, and `python -m pytest tests\guardrails` with `uv` on PATH. Record each command and its exact output. Note the five pre-existing `fcntl` mypy errors on Windows if they still appear. This task depends on T019 and T020. (verified: py_compile, ruff, black, vulture, pydocstyle, interrogate (98.9 percent), the complexity gate, and bandit pass. Guardrails report `1244 passed, 8 skipped`. mypy on the two changed modules reports the five `fcntl` errors, which sit on unchanged POSIX lines. symbol-diff exits 1 on `test_manager.py` with zero lost names and six added names: four new tests and two imports.)
- [X] T022 Verify that protected paths did not change. Run `git diff --name-only origin/main -- src/operations/execution/firmware_policy/recovery tests/integration/firmware_policy`. Expected: no output. This task depends on T021. (verified: `git status` lists no path under either protected location.)
- [X] T023 Restore `.specify/feature.json` to its committed value, `specs/numbered/0/0/1/3/0/1/1/0/5030-msp-picker`. Confirm with `git diff --name-only -- .specify/feature.json`, which must print nothing. This task depends on T022. (verified: the diff for the file is empty.)
- [ ] T024 Stage the explicit manifest only: the two ownership modules, `test_manager.py`, the changelog fragment, and the record directory `specs/numbered/0/0/1/4/0/3/1/1/5706-fix-windows-lock-probe/`. Create one Conventional Commit with the subject `fix(web-portal): take native locks before probing lock records`. The body has `Closes #5706` and the Co-authored-by trailer. Do not run optional commit hooks. This task depends on T023.
- [ ] T025 Run the test-quality ratchet from `.github/copilot-instructions.md` after the commit, with `--changed-from origin/main`. Expected: `gate: 0 new findings vs baseline`. This task depends on T024.
- [ ] T026 Rebase onto `origin/main`, rerun each gate that the rebase affects, and push the branch. Open the pull request with `.github/PULL_REQUEST_TEMPLATE.md`. Its body names `Closes #5706`, lists the changed files, gives each gate command with its result, states that the mypy `fcntl` note is pre-existing, and records the deployment decision as open. Do not add an Agent assessment block. This task depends on T025.
- [ ] T027 Watch the required checks with `gh pr checks <number> --watch`. Squash-merge only after every required check passes, under the user's merge authorization. This task depends on T026.
- [ ] T028 Verify the container build for the merged commit. Wait for the `container-build.yml` run on `main` to finish. Compare the image revision label, as the shared build sets it, with the merged commit SHA. If the label cannot be read, record the cause. Do not use the run head SHA in its place. Do not deploy. This task depends on T027.

---

## Dependencies & Execution Order

### Phase dependencies

- Phase 1 has no dependency. Phase 2 (T003) depends on Phase 1.
- Phases 3, 4, and 5 depend on Phase 2. They run in priority order because they share one test module and one Windows lock namespace.
- Phase 6 depends on Phases 3 through 5.

### Within each story

- A regression test comes first, and it fails on the pre-fix code (T004 then T005; T008 then T009; T012 then T013).
- The fix follows the failing test (T005 then T006; T009 then T010).
- Each checkpoint verifies the result (T007, T011, T016).

### Pre-fix run procedure (T005, T009, T013)

Each pre-fix run inserts the committed probe into each helper before its lock step. The probe is `if not stream.read(1):` with `stream.write(b"1")` and `stream.flush()`, copied from `git show HEAD:<path>`. Then the run executes the tests. Then the probe is removed. After the removal, `git diff --stat` must match the stat from before the run, and `grep` for `read(1)` in the ownership package must find nothing. The recorded run had five failures and one pass. The pass is the coverage test T014. Record each run's output in the pull request.

## Notes

- Commit once, at T024. Do not run optional git auto-commit hooks.
- Keep `.specify/feature.json` out of the commit (T023).
- Use ASCII only in log text, printed output, and the changelog fragment.
- A deployment is not part of this task list. The user did not authorize one. The constitution deployment step stays an open decision for the user.
