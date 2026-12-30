# Tasks: Data Folder Access for the Service and SSH Accounts

**Input**: Numeric records from `specs/numbered/0/0/1/3/3/3/4/3/5473-data-folder-access/`.

**Prerequisites**: plan.md (required), spec.md (required), design/research.md, design/data-model.md, design/contracts/data-folder-sharing-block.md, design/quickstart.md, design/checklists/requirements.md

**Status legend**:

- `[X]` The task is done, and its delivered file is verified. The note names the file.
- `[ ]` with **Superseded**: The task was replaced by a different design. The reason names the replacement. The task is not done as written.
- `[ ]` without a note: The task is still open.

**Design change**: The first design put the sharing into a separate helper script that the image copied. The pinned output-defaults contract forbids any change to `Containerfile`, `Dockerfile`, and `misthelper-session.sh`. The final design uses a marked function block in `start.sh`, and a forced-command umask. See `design/research.md` sections 2, 4, and 10.

---

## Phase 1: Setup (Baseline)

- [ ] T001 Record the baseline before any edit. **Not done as written**: the first test runs happened after the first edits, so no pre-change baseline exists. The post-change slice in T029 replaces it.

---

## Phase 2: Foundational

- [ ] T002 Add the shared group line to `Containerfile`. **Superseded**: the startup creates the group at run time (`ensure_shared_group`). `Containerfile` is a pinned input (research section 10).
- [ ] T003 Write the helper test skeleton. **Superseded**: the test module targets the block, `test_startup_data_folder_sharing.py`. Tests for the block were written after the block, and the earlier helper tests were red first. This order is a deviation from test-first, and it is recorded here.
- [ ] T004 Create `container/scripts/share-data-group.sh`. **Superseded**: the logic is the marked block in `container/scripts/start.sh`. The name check, the no-op, the missing-folder refusal, and the redaction carry over.
- [ ] T005 Add the helper to `scripts/compose.ps1` `$ImageInputPaths`. **Superseded**: no new image input exists. The file is reverted.
- [ ] T006 Add the helper to `tests/contract/packaging/test_compose_rebuild_warning.py`. **Superseded**: no new image input exists. The file is reverted.
- [ ] T007 Add the helper `COPY` and the chmod entry to `Containerfile`. **Superseded**: `Containerfile` is a pinned input (research section 10).
- [ ] T008 Copy `Containerfile` over `Dockerfile`. **Superseded**: neither file changes.
- [ ] T009 Run the foundational guards. The guards that apply to the final design run in T029.

**Checkpoint**: The image definition is unchanged. The guard for the pinned build files passes.

---

## Phase 3: User Story 1 - Services start with a custom SSH account (Priority: P1) MVP

**Goal**: The container starts with a custom SSH account. The three services keep running. The SSH account and the service account both write the data folder.

- [X] T010 Write the membership and data-root tests. (delivered: `tests/unit/prod_readiness/operations/exporting/container/runtime/test_startup_data_folder_sharing.py`, `test_each_step_runs_once_and_only_top_level_files_change_group` and `test_the_folder_gets_the_set_group_bit_and_files_get_group_write`). Red evidence: against the pre-change `start.sh`, 16 test cases of the two issue 5473 modules fail, 3 pass, and 2 POSIX-mode cases skip on Windows.
- [X] T011 Implement the membership and data-root steps. (delivered: `container/scripts/start.sh`, functions `join_shared_group` and `share_data_root`). Constraint sources: `design/data-model.md` `Data root.Mode` (2775), `Data root.Owner` (service account), and `Shared group.GID` (1500).
- [X] T012 Replace the old startup chown with the shared-group call. (delivered: `container/scripts/start.sh`, the call `share_data_folder /app/data /app/sessions` after the account step, and no `chown "$USERNAME" /app/data`). Constraint sources: `design/data-model.md` `Service account.Supplementary group` and `Configured SSH account.Supplementary group`.
- [X] T013 Set `umask 0002` before the service launches. (delivered: `container/scripts/start.sh`, the `umask 0002` line before the web portal launch; the three `su misthelper -c` launch lines are unchanged)
- [X] T014 Test the forced-command mask. (delivered: `test_startup_data_folder_sharing.py`, class `TestSessionUmask`)
- [ ] T015 Add `umask 0002` to `container/scripts/misthelper-session.sh`. **Superseded**: the session script is a pinned input (research section 10). The session mask comes from the forced command in `apply_session_umask` (T014).
- [X] T016 Update the startup guard. (delivered: `tests/unit/prod_readiness/operations/exporting/container/runtime/test_startup_no_recursive_chown.py`)
- [X] T017 Add static order guards. (delivered: `test_startup_no_recursive_chown.py`, tests `test_the_startup_shares_the_data_root_after_the_account_exists`, `test_the_session_mask_is_applied_before_sshd_starts`, and `test_the_service_mask_is_applied_before_the_services_start`)

**Checkpoint**: US1 passes its tests. The startup runs the block, and the services and sessions write group-writable files.

---

## Phase 4: User Story 2 - Both accounts share the data folder without wider access (Priority: P2)

**Goal**: Top-level data files get the shared group and group write. The per-host log folder and the session folder keep owner-only semantics. The block makes no recursive change, sets no world-writable mode, and names each failed step.

- [X] T018 Write the top-level file tests. (delivered: `test_startup_data_folder_sharing.py`, `test_each_step_runs_once_and_only_top_level_files_change_group` and `test_the_folder_gets_the_set_group_bit_and_files_get_group_write`)
- [X] T019 Implement the top-level file step. (delivered: `container/scripts/start.sh`, function `share_top_level_files`, one `find -maxdepth 1 -type f` listing). Constraint source: `design/data-model.md` `Top-level data file.Group write` (on).
- [X] T020 Write the owner-folder tests. (delivered: `test_startup_data_folder_sharing.py`, the `chown` assertions for `per-host-logs` and the session folder in `test_each_step_runs_once_and_only_top_level_files_change_group`)
- [X] T021 Implement the owner steps. (delivered: `container/scripts/start.sh`, function `share_session_folders`, with no `-R` flag)
- [X] T022 Write the failure test. (delivered: `test_startup_data_folder_sharing.py`, `test_a_failed_step_is_counted_and_never_names_the_account`)
- [X] T023 Implement failure counting. (delivered: `container/scripts/start.sh`, `share_step` and the final `WARNING` line in `share_data_folder`)

**Checkpoint**: US2 passes its tests.

---

## Phase 5: User Story 3 - The default account and existing data stay stable (Priority: P3)

**Goal**: A data folder that an earlier failed start left behind is repaired, and its files keep their content. The default-account case is superseded by Phase 7.

- [X] T024 Write the default-account and repair tests. (delivered: `test_startup_data_folder_sharing.py`, `test_an_earlier_failed_start_is_repaired_without_losing_content`. Its default-account case was replaced in T035.)
- [X] T025 Implement the early exit. (delivered: `container/scripts/start.sh`, function `data_sharing_applies`, which returns before any change for an invalid name or a missing folder. Its default-account exit was replaced in T036.) Constraint source: `design/data-model.md` `Configured SSH account.name` (name rule).

**Checkpoint**: All three stories pass their tests.

---

## Phase 6: Polish & Cross-Cutting Concerns

- [X] T026 Update `documentation/container-deployment.md`, section "Shared access for a custom SSH account". (delivered: `documentation/container-deployment.md`)
- [X] T027 Update `documentation/SSH_GUIDE.md`, the custom SSH account paragraph. (delivered: `documentation/SSH_GUIDE.md`)
- [X] T028 Add the changelog fragment. (delivered: `changelog.d/issue-5473-data-folder-access.md`, one `###` heading and one `Fixed` bullet)
- [X] T029 Run the focused tests and the regression slice from `design/quickstart.md` sections 1 and 2. Keep the exact summary lines. (delivered: focused modules, 19 passed and 2 skipped on Windows; final regression slice, 292 passed and 8 skipped)
- [X] T030 Run the local gates from `design/quickstart.md` section 3, and the Simplified Technical English check of each changed Markdown file. (delivered: `py_compile` on `MistHelper.py` exit 0; `ruff check` and `black --check` pass on the runtime test folder; `bash -n` on `start.sh` exit 0; the pinned build files are unchanged. The Simplified Technical English linter is not installed on this machine, so it did not run.)
- [X] T031 Run the container validation in `design/quickstart.md` section 4 on a rebuilt image. (delivered: candidate `localhost/misthelper:issue5473-candidate2`, run through the compose group with an isolated override. The data-folder steps reported Done, no permission error appeared, and the gateway stopped at the credential stage. The sharing probe confirmed ownership and appends in both directions.) The first candidate predates the final design and is superseded.
- [X] T032 Remove the ephemeral container, volume, and network by exact name, as `design/quickstart.md` section 5 describes. (delivered: resource diff against the pre-run snapshot is empty.)
- [X] T033 Run the speckit analysis, and write `analysis.md`. (delivered: `analysis.md`)
- [ ] T034 Stage an explicit file manifest. Commit with a Conventional Commit subject and the Co-authored-by trailer. Push the branch, and open a draft pull request for issue #5473. Do not merge.

**Checkpoint**: Ready for review.

---

## Phase 7: Default-account owner repair (follow-up)

**Goal**: With the default account, the startup gives the data folder owner to the service account and gives the owner write access. A folder that an earlier run left under another owner then accepts the service writes.

- [X] T035 Write the default-account repair tests. (delivered: `test_startup_data_folder_sharing.py`, `test_the_default_account_repairs_only_the_data_root_owner` and `test_the_default_repair_restores_owner_write_and_keeps_every_entry`; `test_startup_no_recursive_chown.py`, `test_the_share_call_reaches_the_default_account_repair`. The red run failed four cases against the previous `start.sh`.)
- [X] T036 Implement `repair_service_data_root`, and remove the default branch from `data_sharing_applies`. (delivered: `container/scripts/start.sh`). Constraint source: `design/data-model.md` `Data root.Owner` (service account).
- [X] T037 Update the contract, the data model, the quickstart, the plan, the research notes, the operator guide, and the changelog fragment. (delivered: `design/contracts/data-folder-sharing-block.md`, `design/data-model.md`, `design/quickstart.md`, `design/research.md` section 12, `plan.md`, `documentation/container-deployment.md`, `changelog.d/issue-5473-data-folder-access.md`)
- [ ] T038 Run the focused tests and the applicable gates. Push the commit to the existing pull request, and wait for its required checks. Do not merge.

**Checkpoint**: The default account repairs the data root owner, and the existing custom-account behavior stays unchanged.

---

## Dependencies & Execution Order

- Phases 1 and 2 are superseded. Their replacements are in phases 3 to 5.
- US2 depends on the block from US1. US3 depends on the failure counting from US2.
- Phase 6 depends on every story. T031 depends on T029 and T030. T034 depends on T031 and T032.
- Phase 7 depends on phases 5 and 6. T038 depends on T035, T036, and T037.
