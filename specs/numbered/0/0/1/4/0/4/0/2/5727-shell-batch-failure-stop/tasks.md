# Tasks: Stop Shell Batch Polling After Child Failure

**Input**: Numeric records from `specs/numbered/0/0/1/4/0/4/0/2/5727-shell-batch-failure-stop/`

**Prerequisites**: plan.md (required), spec.md (required for user stories), design/research.md, design/data-model.md, design/quickstart.md

**Tests**: Requested. The user asked for a focused regression test that fails before the fix, and the constitution Testing rules apply. The Mist transport contract tests do not apply, because this feature owns no WebSocket transport (plan.md, Constitution Check, Technology & Compatibility).

**Organization**: Tasks are grouped by user story so that each story can be verified on its own.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on an incomplete task).
- **[Story]**: The user story that the task serves (US1, US2).
- A ticked task has an evidence note in the form `(delivered: path)`.
- A task that needs a live system or a human decision stays unchecked, and its text states the condition.

## Path Conventions

Single project. Source is under `src/`, tests under `tests/`, and the feature record under `specs/numbered/0/0/1/4/0/4/0/2/5727-shell-batch-failure-stop/`. The short names below refer to these roots.

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Prepare the validation environment and the feature record.

- [x] T001 Create the worktree virtual environment with `uv run --no-project --python 3.15.2 python scripts/bootstrap_worktree.py --public-lock-index`. The configured index did not match `uv.lock`, so the per-run option was used. (delivered: .venv\Scripts\python.exe)
- [x] T002 [P] Create the numbered spec record and its checklist. (delivered: specs/numbered/0/0/1/4/0/4/0/2/5727-shell-batch-failure-stop/spec.md, specs/numbered/0/0/1/4/0/4/0/2/5727-shell-batch-failure-stop/design/checklists/requirements.md)
- [x] T003 [P] Write the plan and the design artifacts. (delivered: specs/numbered/0/0/1/4/0/4/0/2/5727-shell-batch-failure-stop/plan.md, specs/numbered/0/0/1/4/0/4/0/2/5727-shell-batch-failure-stop/design/research.md, specs/numbered/0/0/1/4/0/4/0/2/5727-shell-batch-failure-stop/design/data-model.md, specs/numbered/0/0/1/4/0/4/0/2/5727-shell-batch-failure-stop/design/quickstart.md)

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: The coordination gate that blocks every test command.

- [x] T004 Wait for the coordinator message that reports the #5705 agent completion. Run no test, lint, or compile command before that message arrives. (delivered: coordinator notice that the #5705 test window was released)

**Checkpoint**: The hold is released, and the focused #5727 commands ran.

---

## Phase 3: User Story 1 - Refused shell target stops promptly (Priority: P1) MVP

**Goal**: A shell batch target whose device refuses the shell open records as failed, stops reading its terminal history, releases its transport slot, and lets the parent batch reach FAILED within 5 seconds.

**Independent Test**: `.venv\Scripts\python.exe -m pytest tests\unit\websocket_streams\live\sessions\test_ws_session_manager.py -k "refused_shell_batch or child_outcome_closes" -q` fails before the fix and passes after it.

### Tests for User Story 1

- [x] T005 [US1] Add the `_real_factory(api, cloud, settings=None)` helper, and route `_real_manager` through it with unchanged arguments. (delivered: tests/unit/websocket_streams/live/sessions/test_ws_session_manager.py, method `_real_factory`)
- [x] T006 [US1] Add `test_refused_shell_batch_target_stops_polling_and_releases_its_slot`, parametrized over statuses 403 and 503. It asserts that the parent reaches FAILED within 5 seconds, that the scheduler thread ends within 5 seconds, that a probe acquisition of the one-slot transport pool succeeds, and that the refused target counts as `ShellBatchTarget.state` = failed. It uses `FakeApiSession` and `FakeMistCloud` only, so it makes no live request and uses no credential. (delivered: tests/unit/websocket_streams/live/sessions/test_ws_session_manager.py, test `test_refused_shell_batch_target_stops_polling_and_releases_its_slot`)
- [x] T007 [US1] Add `test_child_outcome_closes_its_terminal_history`, parametrized over the `fail`, `completed`, and `stopped` outcomes. It asserts that `TargetTerminalHistory.closed` is true after the final outcome, and that late output is refused. (delivered: tests/unit/websocket_streams/live/sessions/test_ws_session_manager.py, test `test_child_outcome_closes_its_terminal_history`)
- [x] T008 [US1] Run the focused regression command on the unmodified factory.py. Expect the refused cases and the history cases to fail. (delivered: design/quickstart.md section 7, row 2: `5 failed, 32 deselected`)

### Implementation for User Story 1

- [x] T009 [US1] In src/mist/realtime/websocket_streams/live/sessions/manager/factory.py, add the nested class `BatchRunner.TerminalClosure` with a content-free logger and a `close(terminal)` method. `SinkBase.__init__` creates one instance. The method logs at INFO before it closes the private terminal, logs at DEBUG after the close, and returns at once when `terminal` is None. The close follows `TargetTerminalHistory.closed` in design/data-model.md. The class sits outside `Outcomes` because the structural guard limits a class to five methods. (delivered: src/mist/realtime/websocket_streams/live/sessions/manager/factory.py, `BatchRunner.TerminalClosure` and `SinkBase.__init__`)
- [x] T010 [US1] In src/mist/realtime/websocket_streams/live/sessions/manager/factory.py, call `self._closure.close(self.terminal)` in `BatchRunner.Outcomes._record_outcome` after `self._parent.add_message(...)` and before `self.finished.set()`. The close runs only after `ShellBatchTarget.state` records a terminal value, and `ShellBatchTarget.ended_at` keeps the value of the first terminal transition (design/data-model.md). (delivered: src/mist/realtime/websocket_streams/live/sessions/manager/factory.py, `_record_outcome`)
- [x] T011 [US1] Rerun the focused regression command. Expect every case to pass. (delivered: design/quickstart.md section 7, row 3: `5 passed, 32 deselected`)

**Checkpoint**: The refused-target regression and the history invariant fail before the fix and pass after it.

---

## Phase 4: User Story 2 - Successful shell targets keep their results (Priority: P2)

**Goal**: A shell batch target that completes its command list keeps its `completed` outcome, its saved output, and its stop behavior. The change alters none of them.

**Independent Test**: The sessions test module and the hardware acceptance test module pass with no changed expectation.

### Tests for User Story 2

- [x] T012 [P] [US2] Run the sessions test module. (delivered: design/quickstart.md section 7, row 4: `37 passed`)
- [x] T013 [P] [US2] Run the hardware acceptance test module. (delivered: design/quickstart.md section 7, row 4: `42 passed`)

### Review for User Story 2

- [x] T014 [US2] Review `BatchRunner.Outcomes._record_outcome` in src/mist/realtime/websocket_streams/live/sessions/manager/factory.py. A completed target keeps `ShellBatchTarget.state` = completed, `ShellBatchTarget.completion` = collected, `ShellBatchTarget.reason_code` = null, and `ShellBatchTarget.target_key` as its only lookup key. The close after `completed()` changes no published output (design/research.md, Decision 3). The completed-path tests pass in T012 and T013. (delivered: src/mist/realtime/websocket_streams/live/sessions/manager/factory.py, `_record_outcome`)
- [x] T015 [US2] Review `BatchRunner.Targets.run` in src/mist/realtime/websocket_streams/live/sessions/manager/factory.py. The `finally` block still releases the transport slot after `_run_target`, and `ParentBatch` finishes only after every target worker returns (design/data-model.md, validation rules 4 and 5). The code is unchanged, and the scheduler tests pass in T012. (delivered: src/mist/realtime/websocket_streams/live/sessions/manager/factory.py, `Targets.run`)
- [x] T016 [P] [US2] Confirm that `BatchRunner.INITIAL_SECONDS` and `BatchRunner.COMMAND_SECONDS` remain 30.0 (FR-005). (delivered: src/mist/realtime/websocket_streams/live/sessions/manager/factory.py, lines 290 and 291)

**Checkpoint**: Successful, stopped, and failed targets keep their outcomes, and each slot is released.

---

## Final Phase: Polish & Cross-Cutting Concerns

**Purpose**: The release note, the README sentence, the guards, the local gates, and delivery.

- [x] T017 [P] Add the changelog fragment for issue #5727. (delivered: changelog.d/issue-5727-shell-polling.md)
- [x] T018 [P] Add one README sentence about the refused-target behavior, because the constitution requires README updates for behavior changes. (delivered: README.md, line 12)
- [x] T019 [P] Run the guards in design/quickstart.md section 5. (delivered: design/quickstart.md section 7, row 5: `80 passed, 2 skipped`)
- [x] T020 Run each local gate in design/quickstart.md section 6 that applies, and record each result in that table. The pylint file score (9.22) is below 9.5, but it was 9.23 before the change. The gate over `src/` scores 9.91. (delivered: design/quickstart.md section 6)
- [x] T021 Restore `.specify/feature.json` to its committed text. (delivered: `git status --short` no longer lists `.specify/feature.json`)
- [x] T022 Verify the commit manifest. The manifest lists README.md, factory.py, the test module, the changelog fragment, and the spec record. It lists no path that belongs to #5714 or #5705. (delivered: `git status --short`)
- [ ] T023 Stage the explicit manifest by path. Commit with the subject `fix(websocket-streams): stop shell batch polling after child failure`. The body contains `Closes #5727` and `Relates to #4208`. Depends on T022.
- [ ] T024 Run the test-quality gate from AGENTS.md after the commit. Expect `gate: 0 new findings vs baseline`. Depends on T023.
- [ ] T025 Fetch `origin/main`, rebase the branch, and rerun each gate that the rebase affects. Depends on T024.
- [ ] T026 Push the branch. Open a pull request into `main` that closes #5727 and relates #4208. The body lists the changed files, the local gate results, and the deployment notes. Depends on T025.
- [ ] T027 Wait for every required check on the latest commit, and fix each failure at its cause. Depends on T026.
- [ ] T028 Merge only after the local checks and the remote checks pass. Use one squash merge. Depends on T027.
- [ ] T029 After the merge, wait for `.github/workflows/container-build.yml` on the merged `main` revision, verify the image revision label, and report the deployment outcome. Depends on T028.

---

## Phase 5: Discovered Issue (follow-up)

**Purpose**: Track a defect found during analysis, outside the scope of #5727.

- [x] T030 File a GitHub issue for the completion defect in `BatchRunner.TargetSink.finish`. A device close frame after output maps to `completed` with `completion=collected`, even when the command list did not finish. The issue is filed as found by code reading, and its runtime reproduction is pending. Work it in its own session, because this worktree holds issue #5727 and the workspace rules forbid a second branch here. This task is independent of T005 to T029. (delivered: GitHub issue 5730)

---

## Dependencies & Execution Order

- **Setup (Phase 1)** and **Foundational (Phase 2)** are complete. The Foundational gate blocked every test command until its notice arrived.
- **User Story 1 (Phase 3)** is the MVP. Its reproduction (T008) ran before the code change (T009, T010).
- **User Story 2 (Phase 4)** reruns the test modules after the fix (T011), so it depends on US1.
- **Final Phase** depends on both stories. Delivery tasks T023 to T029 run in order.
- **Discovered Issue (Phase 5)** is independent of this change.

## Implementation Strategy

1. Reproduce the defect first (T008), then apply the fix (T009, T010).
2. Confirm the regressions and the focused modules pass (T011, T012, T013).
3. Review the successful and stop paths (T014, T015, T016).
4. Run the guards and the local gates (T019, T020), then commit by explicit path (T021 to T023).
5. Run the test-quality gate, rebase, open the pull request, and merge only when every check passes (T024 to T029).

## Notes

- A `[P]` task uses different files, or it runs as an independent command.
- Record each command result in design/quickstart.md section 7. Do not tick a verification task without that record.
- Do not commit `.specify/feature.json`. It is the local selector for this run and it names another owner's feature.
