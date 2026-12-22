# Tasks: Data Folder Access for the Service and SSH Accounts

**Input**: Numeric records from `specs/numbered/0/0/1/3/3/3/4/3/5473-data-folder-access/`.

**Prerequisites**: plan.md (required), spec.md (required for user stories), design/research.md, design/data-model.md, design/contracts/share-data-group.md, design/quickstart.md, design/checklists/requirements.md

**Tests**: Required. FR-013 in spec.md requires automated checks that fail on the previous startup behavior and pass on the repaired behavior. Write each test before the code that it checks, and run it to see the failure.

**Organization**: Tasks are grouped by user story. Priorities come from spec.md: US1 (P1), US2 (P2), US3 (P3).

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies).
- **[Story]**: The user story that the task serves (US1, US2, US3).
- Each task names its file path.
- Tick a task only after the delivered file is verified. Add an evidence note in this form: `(delivered: path/to/file)`.

---

## Phase 1: Setup (Baseline)

**Purpose**: Record the state of the affected checks before any edit.

- [ ] T001 Record the baseline. Run `python -m pytest tests/unit/prod_readiness/operations/exporting/container/runtime tests/guardrails/test_container_account_identifiers.py tests/guardrails/test_container_build_trigger.py tests/contract/packaging/test_compose_rebuild_warning.py -q` before any edit. Keep the exact summary line for the pull request body.

**Checkpoint**: The baseline summary line is recorded.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: The shared group, the helper skeleton, and the image input lists must exist before any story starts.

- [ ] T002 Add the shared group line to `Containerfile`, directly after `RUN groupadd -g 1000 misthelper && useradd -u 1000 -g 1000 -m -s /bin/bash misthelper`. The new line is `RUN groupadd -g 1500 misthelper-data && usermod -aG misthelper-data misthelper`. Add a comment above it that cites issue 5473 and explains the pinned identifier. Keep it after the 1000 line, because `tests/guardrails/test_container_account_identifiers.py` reads the first `groupadd -g` match. Constraint sources: `data-model.md` `Shared group.GID` (1500) and `Service account` (supplementary group `misthelper-data`).

- [ ] T003 [P] Create `tests/unit/prod_readiness/operations/exporting/container/runtime/test_share_data_group_script.py`. Reuse the `bash_support` skip marker and the stub-PATH runner pattern from `tests/unit/prod_readiness/operations/exporting/container/runtime/test_write_session_env_script.py`. Write two tests first: `test_the_script_parses_under_bash` (runs `bash -n` on the helper) and `test_an_invalid_account_name_is_refused_without_echo` (an invalid SSH account name exits with status 2, records no stub call, and never prints the name). Run them. They must fail, because the helper does not exist yet.

- [ ] T004 Create `container/scripts/share-data-group.sh`. Give it a header comment with the purpose, the usage, and the reason. Add `set -u`, then read four positional arguments: the SSH account, the service account, the shared group, and the data root. Check each name against `^[a-z_][a-z0-9_-]{0,31}$` with a bash `[[ =~ ]]` test. Check that the data root is an existing directory. On an invalid name, print `[DATA] ERROR: an account or group name is not valid. Nothing changed.` and exit with status 2. On a missing directory, print `[DATA] ERROR: the data folder is missing. Nothing changed.` and exit with status 1. Constraint sources: `data-model.md` `Configured SSH account.name` and the `Name rule` section. Give every executable line an inline comment. Depends on T003.

- [ ] T005 [P] Add `container/scripts/share-data-group.sh` to the `$ImageInputPaths` list in `scripts/compose.ps1`, directly after `container/scripts/write-session-env.sh`.

- [ ] T006 [P] Add `container/scripts/share-data-group.sh` to the `_IMAGE_INPUT_PATHS` tuple in `tests/contract/packaging/test_compose_rebuild_warning.py`, directly after `container/scripts/write-session-env.sh`.

- [ ] T007 In `Containerfile`, add `COPY container/scripts/share-data-group.sh /usr/local/bin/share-data-group.sh` directly after the `COPY container/scripts/write-session-env.sh` line. Change the chmod line to `RUN chmod +x /start.sh /usr/local/bin/write-session-env.sh /usr/local/bin/share-data-group.sh`. Depends on T002 and T004.

- [ ] T008 Copy `Containerfile` over `Dockerfile` with `Copy-Item Containerfile Dockerfile -Force`, as the header comment of both files requires. Confirm that the SHA-256 hashes match. Depends on T007.

- [ ] T009 Run the foundational guards with `python -m pytest tests/guardrails/test_container_account_identifiers.py tests/guardrails/test_container_build_trigger.py tests/contract/packaging/test_compose_rebuild_warning.py -q`. Depends on T005, T006, and T008.

**Checkpoint**: The image definition and the helper skeleton exist, and the guards pass.

---

## Phase 3: User Story 1 - Services start with a custom SSH account (Priority: P1) MVP

**Goal**: The container starts with a custom SSH account. The three services keep running. The SSH account and the service account both write the data folder.

**Independent Test**: Run `python -m pytest tests/unit/prod_readiness/operations/exporting/container/runtime -q`. The membership, data-root, session-umask, and startup-guard tests pass. The container run in T031 confirms the behavior end to end.

### Tests for User Story 1 (write first)

- [ ] T010 [US1] In `tests/unit/prod_readiness/operations/exporting/container/runtime/test_share_data_group_script.py`, add two tests that must fail before T011. `test_a_custom_account_joins_the_shared_group` checks that a stub `usermod` records `-aG misthelper-data <account>`. `test_the_data_root_gets_the_service_owner_and_the_set_group_bit` checks that a stub `chown` records `<service>:misthelper-data <root>`, and that a real `chmod` leaves the mode at 2775. Skip the mode assertion on Windows, and state the reason in the skip. Depends on T004.

### Implementation for User Story 1

- [ ] T011 [US1] In `container/scripts/share-data-group.sh`, implement the membership and data-root steps. Run `usermod -aG` for the SSH account and for the service account. Run `chown <service>:<group> <root>`. Run `chmod 2775 <root>`. Print a `[DATA] ...` line before and after each action. Constraint sources: `data-model.md` `Data root` (owner: service account, group: shared group, mode: 2775) and `Shared group.GID`. Depends on T010.

- [ ] T012 [US1] In `container/scripts/start.sh`, add `DATA_GROUP="misthelper-data"` and `SHARE_DATA_SCRIPT="${MISTHELPER_SHARE_DATA_SCRIPT:-/usr/local/bin/share-data-group.sh}"` beside the account variables. In the `if ! id "$USERNAME"` block, keep `useradd` and `usermod -aG sudo`. Remove the `for session_path` loop and the `chown "$USERNAME" /app/data` line. After the block, run `"$SHARE_DATA_SCRIPT" "$USERNAME" misthelper "$DATA_GROUP" /app/data`, and send its report through `log_container_event`. Constraint source: `data-model.md` `Shared group` (name: `misthelper-data`). Depends on T011.

- [ ] T013 [US1] In `container/scripts/start.sh`, add `umask 0002` directly before `# Start Gunicorn web portal in the background`. Add an inline comment that says the services create group-writable files. Keep the three `su misthelper -c` launch lines unchanged, because `tests/guardrails/test_metrics_gateway_container_contract.py` and `tests/contract/container/gunicorn_control_support.py` read them. Depends on T012.

- [ ] T014 [P] [US1] In `tests/unit/prod_readiness/operations/exporting/container/runtime/test_misthelper_session_script.py`, add a test that runs the real session script with a stub MistHelper. The stub writes the result of `umask` to a file, and the test asserts `0002`. The test must fail before T015.

- [ ] T015 [US1] In `container/scripts/misthelper-session.sh`, add `umask 0002` directly after `set -e`. Add an inline comment that says the session creates group-writable files for the service account. Depends on T014.

- [ ] T016 [US1] Update `tests/unit/prod_readiness/operations/exporting/container/runtime/test_startup_no_recursive_chown.py` to the shared-group contract. Assert that `container/scripts/start.sh` no longer contains `chown "$USERNAME" /app/data`, that it calls `share-data-group.sh` with `/app/data`, and that `umask 0002` appears before the first `su misthelper` line. Keep the guard against a recursive walk of the data root. Depends on T013.

- [ ] T017 [US1] In `tests/unit/prod_readiness/operations/exporting/container/runtime/test_share_data_group_script.py`, add two static guards. The first checks that `umask 0002` appears before the first `su misthelper` line in `container/scripts/start.sh`. The second checks that the `DATA_GROUP` value in `container/scripts/start.sh` equals the group name that `Containerfile` creates. Depends on T013 and T002.

**Checkpoint**: US1 passes its tests. The startup calls the helper, and the session writes group-writable files.

---

## Phase 4: User Story 2 - Both accounts share the data folder without wider access (Priority: P2)

**Goal**: Top-level data files get the shared group and group write. The per-host log folder and the session folder keep owner-only semantics. The helper makes no recursive change, sets no world-writable mode, and names each failed step.

**Independent Test**: The top-level file, folder-owner, and failure-reporting tests pass. No test sees a recursive change or a `777` mode.

### Tests for User Story 2 (write first)

- [ ] T018 [US2] In `tests/unit/prod_readiness/operations/exporting/container/runtime/test_share_data_group_script.py`, add tests that must fail before T019. A regular file directly in the data root appears in a stub `chgrp` record with the shared group, and it gains group write under a real `chmod`. A file in a subfolder appears in no stub record. No stub call includes `-R`. No recorded `chmod` argument contains `777` or `o+w`. Depends on T011.

### Implementation for User Story 2

- [ ] T019 [US2] In `container/scripts/share-data-group.sh`, add the top-level file step. Run `find "$DATA_ROOT" -maxdepth 1 -type f -exec chgrp "$SHARED_GROUP" {} +`, then `find "$DATA_ROOT" -maxdepth 1 -type f -exec chmod g+rw {} +`. Do not follow symbolic links. Print a line before and after the step. Constraint source: `data-model.md` `Top-level data file` (group: shared group, group write: on, owner: unchanged). Depends on T018.

- [ ] T020 [US2] In `tests/unit/prod_readiness/operations/exporting/container/runtime/test_share_data_group_script.py`, add tests that must fail before T021. An existing `per-host-logs` directory gets `chown <ssh-account> <dir>` with no `-R`. A missing `per-host-logs` directory is skipped with no failure. The session directory named by `MISTHELPER_SESSION_DIRECTORY` gets the same owner change. No output line contains the SSH account name. Depends on T019.

- [ ] T021 [US2] In `container/scripts/share-data-group.sh`, add the per-host-logs and session-directory owner steps. Run `chown "$SSH_ACCOUNT" "$DATA_ROOT/per-host-logs"` and `chown "$SSH_ACCOUNT" "$SESSION_DIRECTORY"` only when each directory exists. Never pass `-R`. The session directory defaults to `/app/sessions`, and `MISTHELPER_SESSION_DIRECTORY` overrides it. Constraint sources: `data-model.md` `Per-host log folder` and `Session folder` (owner changes without recursion). Depends on T020.

- [ ] T022 [US2] In `tests/unit/prod_readiness/operations/exporting/container/runtime/test_share_data_group_script.py`, add a test that must fail before T023. When a stub `usermod` fails, the helper exits with status 1, prints one `[DATA] WARNING` line that names the failed step, and still runs the remaining steps. Depends on T021.

- [ ] T023 [US2] In `container/scripts/share-data-group.sh`, count the failed steps. Print a named `[DATA] WARNING` line for each failed step. Exit with status 1 when the count is above zero. In `container/scripts/start.sh`, keep logging the report, and add a `[DATA] WARNING` line that says the startup continues when the helper exits non-zero. Depends on T022.

**Checkpoint**: US2 passes its tests.

---

## Phase 5: User Story 3 - The default account and existing data stay stable (Priority: P3)

**Goal**: The default account changes nothing. A data folder that an earlier failed start left behind is repaired without data loss.

**Independent Test**: The default-account test records no stub call and exits with status 0. The repair test shows the owner, the group, and the mode corrected, and the existing content unchanged.

### Tests for User Story 3 (write first)

- [ ] T024 [US3] In `tests/unit/prod_readiness/operations/exporting/container/runtime/test_share_data_group_script.py`, add tests that must fail before T025. With the default account name `misthelper`, the helper exits with status 0, prints one line that says nothing changed, and records no stub call. With a data root that an earlier failed start left behind (owner set to another account, mode 755), a custom account run records `chown misthelper:misthelper-data <root>`, sets mode 2775, and leaves an existing file's content unchanged. Depends on T023.

### Implementation for User Story 3

- [ ] T025 [US3] In `container/scripts/share-data-group.sh`, place the early exit for an SSH account equal to the service account before any `usermod`, `chown`, `chmod`, `chgrp`, or `find` call. Confirm that a second run makes no observable change. Constraint sources: `data-model.md` `Startup states` (default account row) and `Invariants`. Depends on T024.

**Checkpoint**: All three stories pass their tests.

---

## Phase 6: Polish & Cross-Cutting Concerns

**Purpose**: Documentation, the changelog, the validation runs, cleanup, and the pull request.

- [ ] T026 [P] Update `documentation/container-deployment.md`, section `## The data folder`. Add one paragraph. The paragraph names the shared group `misthelper-data` with GID 1500, says that the configured SSH account joins it, says that the service account keeps ownership of the data folder, and says that the default account needs no change. Write in Simplified Technical English. Do not add a `chown` command that names an identifier other than 1000:1000.

- [ ] T027 [P] Update `documentation/SSH_GUIDE.md` near line 207, where the data-folder permission text appears. Add one sentence about a custom SSH account and the shared group.

- [ ] T028 [P] Add `changelog.d/issue-5473-data-folder-access.md`. Use one `###` heading and one `- **Fixed**:` bullet that names issue #5473. Follow `changelog.d/README.md`.

- [ ] T029 Run the focused tests and guards from `design/quickstart.md` sections 1 and 2. Keep the exact summary lines. Depends on T025 and T028.

- [ ] T030 Run the local gates from `design/quickstart.md` section 3 for the changed files. The gates are `python -m py_compile MistHelper.py`, `ruff check`, `black --check`, the Containerfile and Dockerfile hash comparison, and the Simplified Technical English check of each changed Markdown file. Keep the exact results. Depends on T029.

- [ ] T031 Run the container validation in `design/quickstart.md` section 4 through the compose group. Build the image from the working tree. Start the service in a new volume named `misthelper-tmp-issue5473-<slug>`. Supply the custom SSH account name from the environment, and never print it. Check every row of the table. Depends on T030.

- [ ] T032 Remove the ephemeral container, volume, and network by exact name, as `design/quickstart.md` section 5 describes. Remove the reproduction container and volume named `misthelper-tmp-issue5473-repro`. Confirm that the listings are empty. Depends on T031.

- [ ] T033 Stage an explicit file manifest. Commit with a Conventional Commit subject and the required Co-authored-by trailer. Rebase onto `origin/main`, and rerun the affected gates. Push the branch. Open a draft pull request for issue #5473. The pull request body names `Closes #5473`, the changed-file summary, the exact gate results, and the deployment and rollback notes. Add no Agent assessment block. Do not merge. Depends on T032.

**Checkpoint**: Ready for review.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: No dependencies.
- **Foundational (Phase 2)**: Depends on Setup. Blocks all user stories.
- **User Stories (Phases 3-5)**: Depend on Foundational. Run in priority order. US2 extends the helper that US1 creates. US3 extends the helper that US2 extends.
- **Polish (Phase 6)**: Depends on the user stories.

### User Story Dependencies

- **US1 (P1)**: Depends on Foundational only.
- **US2 (P2)**: Depends on T011, the helper core from US1. Its tests check the helper that US1 creates.
- **US3 (P3)**: Depends on T023, the failure reporting from US2.

### Within Each User Story

- Tests come first and must fail.
- The helper change comes next.
- The startup change comes after the helper change.

---

## Parallel Examples

- T005 and T006 run together. They edit different files.
- T014 runs while T010 through T013 proceed. They edit different files.
- T026, T027, and T028 run together after T025. They edit different files.

---

## Implementation Strategy

### MVP First (User Story 1)

1. Complete Phase 1 and Phase 2.
2. Complete Phase 3 (US1).
3. Stop. Validate US1 with the runtime test folder and the container run in T031.

### Incremental Delivery

After US1, deliver US2 and then US3. Each story adds its tests first. Run the focused tests after each story.

---

## Notes

- A bash test skips when no bash can open a Windows path. Run those tests on Linux, or install Git for Windows, before you accept a pass.
- Do not print the configured SSH account name in any output, log, report, issue, or pull request text.
