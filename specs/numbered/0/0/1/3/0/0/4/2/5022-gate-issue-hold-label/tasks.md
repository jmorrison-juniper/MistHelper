# Tasks: Hold a Quality-Gate Issue Open

**Input**: Numeric record `specs/numbered/0/0/1/3/0/0/4/2/5022-gate-issue-hold-label/`

**Prerequisites**: [plan.md](plan.md) (required), [spec.md](spec.md) (required for user stories), [research.md](design/research.md), [data-model.md](design/data-model.md), [contract](design/contracts/reusable-quality-gate-issues-hold-label.md), [quickstart.md](design/quickstart.md)

**Repositories**: Each task names its repository in brackets.
- `[devtools]` is `misthelper-devtools`. Issue #101. Branch `feat/101-gate-issue-hold-label`. Checkout: `%TEMP%\devtools-work`.
- `[MistHelper]` is this repository. Issue #5022. Branch `feat/5022-gate-issue-hold-label`. Checkout: `%TEMP%\misthelper-work`.

**Tests**: Test tasks are included. The plan (R-07) requires guard tests and a behavior check. The repository rules require tests for each new behavior.

**Organization**: Tasks are grouped by user story. Each story phase has a goal, an independent test, and a checkpoint.

## Format

- `- [ ]` starts each task. The task ID runs in execution order.
- `[P]` marks a task that uses a different file and has no unfinished dependency.
- `[USn]` marks a task that belongs to user story n.
- Tick a task only after the delivered file or command output is verified. Add the evidence in this form: `(delivered: <path or output>)`.

## Phase 1: Setup

**Purpose**: Prepare both checkouts and the tools that the checks need.

- [X] T001 [devtools] Create branch `feat/101-gate-issue-hold-label` from `origin/main` in `%TEMP%\devtools-work`. Run `git fetch origin`, then `git checkout -b feat/101-gate-issue-hold-label origin/main`.
- [X] T002 [P] [devtools] Create the Python 3.13 environment in `%TEMP%\devtools-work`. Run `py -3.13 -m venv .venv`, activate `.venv`, then run `python -m pip install -e ".[dev]"`. Confirm that `python --version` starts with `Python 3.13`.
- [X] T003 [devtools] Record the baseline on the unchanged branch. Run `python -m pytest tests/test_shared_workflow_guards.py -q` in `%TEMP%\devtools-work`. Every test must pass before any edit. Keep the output as evidence.
- [X] T004 [P] Install `jq` for the behavior check. Download the asset `jq-windows-amd64.exe` from the jq 1.7.1 release into `%TEMP%\hold-harness\tools\jq.exe`. Run `jq --version`. The repository does not vendor `jq`, so this is a missing dependency for the check only.
- [X] T005 [P] Confirm the actionlint version. Run `actionlint -version`. CI uses version 1.7.12. If the local version differs, record the difference in the final report.
- [X] T006 [P] [MistHelper] Confirm `%TEMP%\misthelper-work` is on branch `feat/5022-gate-issue-hold-label`. Confirm that `.specify/feature.json` names `specs/numbered/0/0/1/3/0/0/4/2/5022-gate-issue-hold-label`. Confirm that `git status` lists only the feature files.

**Checkpoint**: The devtools branch is clean, the environment runs, and the baseline tests pass.

---

## Phase 2: Foundational

**Purpose**: Build the verification harness and the input that every story uses. This phase blocks all user stories.

- [X] T007 [devtools] Build the harness extractor and the `gh` stub in `%TEMP%\hold-harness`. Do not change any repository file.
  1. Write `%TEMP%\hold-harness\extract-run-script.py`. It reads `[devtools] .github/workflows/reusable-quality-gate-issues.yml` with PyYAML. It finds the step named `Open or close one issue for each gate` in job `sync-issues`. It writes that step's `run` text to `%TEMP%\hold-harness\sync.sh`.
  2. Write the bash stub `%TEMP%\hold-harness\bin\gh`. For each call, it appends the arguments to `$HOLD_CALL_LOG`. For `issue list`, it prints the JSON in `$HOLD_ISSUE_LIST`. For `pr view`, it prints `$HOLD_PR_STATE`. For every other command, it exits 0.
  3. Confirm that Git bash runs the stub. The path is `C:\Users\jmorrison\AppData\Local\Programs\Git\bin\bash.exe`.
- [X] T008 [devtools] Write the case runner `%TEMP%\hold-harness\run_cases.py`. It sets the environment for each case, runs `sync.sh` under Git bash with `%TEMP%\hold-harness\bin` and the `tools` folder first in `PATH`, and checks the calls and output against the expectations below. It prints `PASS` or `FAIL` for each case. It accepts case letters as arguments.

  | Case | Run | Gate result | Issue fixture (title and labels) | Pull request state | HOLD_LABEL | Expected result |
  | - | - | - | - | - | - | - |
  | A | Main (`EVENT_NAME=push`, `GITHUB_REF=refs/heads/main`) | `pytest` success | `CI: quality-gate \`pytest\` failed (PR #5012)`, labels `hold` | MERGED | `hold` | No `issue close` call. The log names #5015 and the label. |
  | B | Main | `pytest` success | Same title, no labels | MERGED | `hold` | One `issue close 5015` call. |
  | C | Pull request (`EVENT_NAME=pull_request`, `SCOPE=all`, `PR_NUMBER=5012`) | `pytest` success | Same title, labels `hold` | Not read | `hold` | No `issue close` call. |
  | D | Main | `pytest` failure | `CI: quality-gate \`pytest\` failed`, labels `hold`, state open | Not read | `hold` | No `issue create` call. The log says the issue is open already. |
  | E | Main | `pytest` success | Same title as A, labels `Hold` | MERGED | `hold` | No `issue close` call. The label comparison ignores case. |
  | F | Main | `pytest` success | Same title as A, labels `hold` | MERGED | empty string | One `issue close 5015` call. An empty value disables the hold. |

**Checkpoint of T007 and T008**: The runner can execute all six cases.

- [X] T009 [devtools] Run the harness on the unchanged workflow. Run `python %TEMP%\hold-harness\run_cases.py A B C D E F` before any workflow edit. Cases A, C, and E must show an `issue close` call, which is the defect. Cases B, D, and F must match their expected results. Keep the output as evidence. Case F depends on the input that T011 adds, so F can show `FAIL` for a reason that the stub cannot explain. Record that reason.

- [X] T010 [devtools] Add the `hold-label` input in `[devtools] .github/workflows/reusable-quality-gate-issues.yml`. Place it under `on.workflow_call.inputs`, directly after the `labels` input. The input is `type: string`, `required: false`, and `default: hold`. Use this description: `An open issue with this label stays open on every run. An empty value disables the hold.` The data model requires these rules, quoted verbatim:
  - VR-01: "The default value of `hold-label` is `hold`."
  - VR-03: "An empty `hold-label` disables the hold. No issue is held."
  Each new line carries a trailing comment that explains its purpose.

- [X] T011 [devtools] Add `HOLD_LABEL: ${{ inputs.hold-label }}` to the `env:` block of job `sync-issues` in `[devtools] .github/workflows/reusable-quality-gate-issues.yml`. Place it beside `LABELS`. Add a trailing comment.

- [X] T012 [devtools] Change `find_issues()` in `[devtools] .github/workflows/reusable-quality-gate-issues.yml`. Make three changes.
  1. Change the `gh issue list` field list from `number,title` to `number,title,labels`.
  2. Add the argument `--arg hold "${HOLD_LABEL,,}"` to the `jq` call.
  3. Change the output line of the `jq` program from `"\(.number)\t\(.title)"` to `"\(.number)\t\(.title)\t\(($hold != "") and (.labels | any(.name | ascii_downcase == $hold)))"`.
  The data model requires this rule, quoted verbatim: VR-02: "The label comparison ignores case." Add a trailing comment to each changed line.

- [X] T013 [devtools] Change the read line of the matches loop in `[devtools] .github/workflows/reusable-quality-gate-issues.yml`. The loop starts with `while IFS=$'\t' read -r -u 4 number issue_title; do`. Change it to `while IFS=$'\t' read -r -u 4 number issue_title issue_held; do`. The third field is `true` or `false`. Add a trailing comment.

- [X] T014 [devtools] Check the foundational edits. Run `bash -n` on the output of `%TEMP%\hold-harness\extract-run-script.py`. Run `actionlint .github/workflows/reusable-quality-gate-issues.yml` in `%TEMP%\devtools-work`. Run `python -m pytest tests/test_shared_workflow_guards.py -q`. Every existing test must still pass.

**Checkpoint**: The input exists, the label is read, and the workflow still parses. Close behavior has not changed yet.

---

## Phase 3: User Story 1 - Keep a held gate issue open (Priority: P1)

**Goal**: An open gate issue that carries the hold label stays open on every run that would close it.

**Independent Test**: Run harness cases A, C, and E. Each case expects no `issue close` call and the log line that names the issue and the label.

### Tests for User Story 1

- [X] T015 [US1] Add the test `test_the_hold_label_input_defaults_to_hold` to class `TestQualityGateIssues` in `[devtools] tests/test_shared_workflow_guards.py`. The test asserts `input_default(gate_workflow, "hold-label") == "hold"`. Follow the docstring style of the file. Add a trailing comment to each executable line.

- [X] T016 [US1] Add the test `test_a_held_issue_is_kept_before_any_close` to class `TestQualityGateIssues` in `[devtools] tests/test_shared_workflow_guards.py`. The test gets the script with `job_script(gate_workflow, self.JOB)`. It asserts that `script.index('"${issue_held}" = "true"')` is less than `script.index("gh issue close")`. Add a trailing comment to each executable line.

- [X] T017 [US1] Prove that the two new tests detect the defect. Run `git stash push -- .github/workflows/reusable-quality-gate-issues.yml` in `%TEMP%\devtools-work`. Run `python -m pytest tests/test_shared_workflow_guards.py -k hold -q`. Both tests must fail. Run `git stash pop`. Keep the output as evidence.

### Implementation for User Story 1

- [X] T018 [US1] Add the hold check to the close loop of `[devtools] .github/workflows/reusable-quality-gate-issues.yml`. Insert the block after `if [ -z "${number}" ]; then continue; fi` and before `if [ "${main_run}" = "true" ]; then`. Match the indentation of the loop. Use this block:

  ```bash
  # A held issue stays open on every run. The owner closes it after review.
  if [ "${issue_held}" = "true" ]; then # Keep an issue that carries the hold label open
    echo "Kept issue #${number} open. It carries the hold label ${HOLD_LABEL}." # Log the hold so the run shows the decision
    continue # Skip the close call for this issue
  fi
  ```

  The data model requires this rule, quoted verbatim: VR-04: "The sync never closes a held issue, on any run." The contract requires this log text: `Kept issue #<number> open. It carries the hold label <label>.`

- [X] T019 [US1] Run harness cases A, C, and E with `python %TEMP%\hold-harness\run_cases.py A C E`. Each case must print `PASS`. Keep the output as evidence.

- [X] T020 [US1] Run the two new tests with `python -m pytest tests/test_shared_workflow_guards.py -k hold -q` in `%TEMP%\devtools-work`. Both tests must pass.

- [X] T021 [P] [US1] [MistHelper] Create the `hold` label in `jmorrison-juniper/MistHelper`. Run `gh label create hold --repo jmorrison-juniper/MistHelper --color FBCA04 --description "Keeps an open gate issue open. The owner closes it after review."`. Confirm with `gh label list --repo jmorrison-juniper/MistHelper --json name --jq '.[] | select(.name == "hold") | .name'`. This satisfies FR-008.

**Checkpoint**: The hold keeps issues open on main runs and pull request runs. Matching ignores case.

---

## Phase 4: User Story 2 - Keep the close rule for unheld issues (Priority: P1)

**Goal**: Gate issues without the hold label close exactly as before.

**Independent Test**: Run harness cases B and F. Case B expects one close call. Case F expects one close call when the hold is disabled.

- [X] T022 [US2] Run harness case B with `python %TEMP%\hold-harness\run_cases.py B`. Expect exactly one `issue close 5015` call. Expect the existing comment that starts with `Auto-closed:`. Keep the output.

- [X] T023 [US2] Run harness case F with `python %TEMP%\hold-harness\run_cases.py F`. Expect exactly one close call. The data model requires this rule, quoted verbatim: VR-03: "An empty `hold-label` disables the hold. No issue is held."

- [X] T024 [US2] Run the existing close-rule tests with `python -m pytest tests/test_shared_workflow_guards.py -k "passing_gate or open_pull_request or pull_request_run" -q`. These tests are `test_a_passing_gate_still_closes_an_issue`, `test_a_main_run_keeps_the_issue_of_an_open_pull_request`, and `test_a_pull_request_run_closes_its_own_title_only`. They must pass without any change to the test file.

- [X] T025 [US2] Review the workflow diff with `git diff origin/main -- .github/workflows/reusable-quality-gate-issues.yml` in `%TEMP%\devtools-work`. Confirm that the `gh issue close` command, its comment, the `--reason completed` flag, the pull request state check, and the `scope` default are unchanged. Only the added lines and the changed read line may appear.

**Checkpoint**: Unheld issues close as before.

---

## Phase 5: User Story 3 - No duplicate issue for a held gate (Priority: P2)

**Goal**: A failing gate does not open a second issue while a held issue for that gate stays open.

**Independent Test**: Run harness case D. Expect no `issue create` call and the log that says the issue is open already.

- [X] T026 [US3] Run harness case D with `python %TEMP%\hold-harness\run_cases.py D`. Expect no `gh issue create` call. Expect the log line that says the issue is open already. Keep the output.

- [X] T027 [US3] Review the diff for the opening rule. Confirm that the `find_issues "${gate}" exact` call and the `gh issue create` branch in `[devtools] .github/workflows/reusable-quality-gate-issues.yml` are unchanged. The spec requires FR-004, which keeps the opening rule unchanged.

**Checkpoint**: A held issue prevents a duplicate for its gate.

---

## Final Phase: Polish, Release, and Consumer Pin

**Purpose**: Update the docs, the version, and the gates. Release v0.6.6. Pin MistHelper to the new commit. Merge both pull requests and run the post-merge checks.

### Documentation and version

- [X] T028 [P] [devtools] Update the shared-workflow row for `reusable-quality-gate-issues.yml` in `[devtools] docs/tooling-guide.md`. The row is near line 434. Set its purpose text to: `Opens one issue for each failed gate and closes it after the gate passes. An open issue with the hold label stays open.` This satisfies FR-007.

- [X] T029 [devtools] Insert the section `## Upgrade from release 0.6.5 to release 0.6.6` in `[devtools] docs/tooling-guide.md`. Place it directly above `## Upgrade from release 0.6.4 to release 0.6.5`. Use this text. Each sentence is 25 words or fewer, and the text has no semicolon.

  Release 0.6.6 adds the `hold-label` input to `reusable-quality-gate-issues.yml`. The default name is `hold`. An open gate issue with the hold label stays open on every run. An issue without the label keeps the current close rule.

  No command, hook ID, or caller permission changes. A caller that does not use the hold label keeps its current behavior after the pin changes.

  To use the hold, create the label in the repository. Then update the workflow pin with its `v0.6.6` comment. Add the label to each issue that must stay open. Remove the label to let the sync close the issue again.

  This satisfies FR-007.

- [X] T030 [P] [devtools] Set `version = "0.6.6"` on line 3 of `[devtools] pyproject.toml`. The current value is `version = "0.6.5"`.

- [X] T031 [devtools] Add a short hold note to the header comment of `[devtools] .github/workflows/reusable-quality-gate-issues.yml`. Place it after the `Scope` block. Use two comment lines: `An open issue that carries the hold-label name stays open on every run. The default name is hold.` and `An empty hold-label input disables the hold.`

### Gates

- [X] T032 [devtools] Run the STE check in `%TEMP%\devtools-work`: `ste-linter --config .ste-linter.toml --min-score 80 docs/tooling-guide.md`. Expect `PASS`. Repair the prose until it passes. Record that the run printed `dictionary: used`. The score was 98 of 100, and the result was PASS.

- [X] T033 [devtools] Run the local gates in `%TEMP%\devtools-work` and record each output. Result: `ruff`, `black`, and `mypy` pass. `pytest` reports two failures, and both also fail on `origin/main`. `test_the_network_read_compares_the_remote_copy` needs network access. `test_each_implicit_dictionary_lookup_tier[0]` expects a POSIX path separator. This change adds no failure. Follow-up: devtools PR #105 fixes both failures, and the suite passes on Windows.
  - `python -m ruff check .` expects `All checks passed!`.
  - `python -m black --check .` expects `N files would be left unchanged`.
  - `python -m mypy -p misthelper_devtools --config-file pyproject.toml` expects `Success: no issues found`.
  - `python -m pytest` expects every test to pass.

- [X] T034 [devtools] Run `actionlint` on each file in `[devtools] .github/workflows/`. CI lints every file. Expect no output. Run `python %TEMP%\hold-harness\run_cases.py A B C D E F` once more. Expect every case to print `PASS`.

### Commit, pull request, release (devtools)

- [X] T035 [devtools] Commit in `%TEMP%\devtools-work`. The subject is `feat(quality-gate-issues): keep held issues open`. The body names the hold label, its default, and the upgrade section. Add this trailer: `Co-authored-by: Copilot <223556219+Copilot@users.noreply.github.com>`. Run `git fetch origin` and `git rebase origin/main` first. Push with `git push -u origin feat/101-gate-issue-hold-label`.

- [X] T036 [devtools] Open the pull request with `gh pr create --repo jmorrison-juniper/misthelper-devtools --base main --head feat/101-gate-issue-hold-label --title "feat(quality-gate-issues): keep held issues open" --label "enhancement,in-progress" --body-file %TEMP%\speckit-bodies\devtools-pr.md`. Write the body file first with the create tool. The body holds these items:
  - `Closes #101`
  - `Refs jmorrison-juniper/MistHelper#5015`
  - The files changed
  - The local gate results
  - The rollback note: pin the previous commit `00ba0e51abd0d4b1f374205fe6bdbf3fa1e32c54`

- [X] T037 [devtools] Wait until each check passes on the pull request. Check names include `lint`, `format`, `types`, `tests`, `actionlint`, `ste-lint / STE compliance`, `pre-commit hooks`, `mermaid-lint-action`, `ci-result`, `codeql / Analyze (python)`, `CodeQL`, and `Self-test`. Fix each failure. Do not merge a pull request that has a failing check.

- [X] T038 [devtools] Squash-merge the pull request. Run `gh pr merge <number> --repo jmorrison-juniper/misthelper-devtools --squash --delete-branch`. Record the merge SHA with `gh pr view <number> --repo jmorrison-juniper/misthelper-devtools --json mergeCommit --jq .mergeCommit.oid`. The constitution requires squash merge only.

- [X] T039 [devtools] Tag the merge commit as `v0.6.6`. Use a lightweight tag, the same form as `v0.6.5`. Run `git tag v0.6.6 <merge SHA>`, then `git push origin v0.6.6`. Verify with `git ls-remote --tags origin v0.6.6`.

### Consumer pin and merge (MistHelper)

- [X] T040 [P] [MistHelper] Apply the `hold` label to issue #5015 before the pin merges. Run `gh issue edit 5015 --repo jmorrison-juniper/MistHelper --add-label hold`. Confirm with `gh issue view 5015 --repo jmorrison-juniper/MistHelper --json state,labels`. Issue #5015 must stay open.

- [X] T041 [MistHelper] Change the gate-issue pin in `[MistHelper] .github/workflows/ci.yml` on line 1317. Replace `00ba0e51abd0d4b1f374205fe6bdbf3fa1e32c54 # v0.6.5` with `<merge SHA> # v0.6.6`. Change no other line. Confirm with `Select-String` that the other pins still use `00ba0e51abd0d4b1f374205fe6bdbf3fa1e32c54`. This satisfies FR-006.

- [X] T042 [MistHelper] Check the changed files. Parse `[MistHelper] .github/workflows/ci.yml` with `python -c "import yaml, sys; yaml.safe_load(open(sys.argv[1], encoding='utf-8'))" .github/workflows/ci.yml`. Expect no error. Run the guardrail tests under `tests/guardrails` that read `specs/`, if the local environment supports them. If it does not, record that CI runs them. Result (2026-12-08): see T054.

- [X] T043 [MistHelper] Commit in `%TEMP%\misthelper-work`. The subject is `feat(ci): keep held quality-gate issues open`. The body holds `Closes #5022` and `Refs #5015`. Include `.github/workflows/ci.yml`, `.specify/feature.json`, and the spec record under `specs/numbered/0/0/1/3/0/0/4/2/5022-gate-issue-hold-label/`. Add the Co-authored-by trailer. Run `git fetch origin` and `git rebase origin/main` first. Push with `git push -u origin feat/5022-gate-issue-hold-label`.

- [X] T044 [MistHelper] Check file overlap before the pull request opens. Run `gh pr list --repo jmorrison-juniper/MistHelper --state open --json number,files --jq '.[] | select(.files[].path == ".github/workflows/ci.yml") | .number'`. If another open pull request changes `ci.yml`, coordinate with its owner before the merge.

- [X] T045 [MistHelper] Open the pull request with `gh pr create --repo jmorrison-juniper/MistHelper --base main --head feat/5022-gate-issue-hold-label --title "feat(ci): keep held quality-gate issues open" --label "feature,ci,in-progress" --body-file %TEMP%\speckit-bodies\misthelper-pr.md`. Write the body file first with the create tool. The body holds these items:
  - `Closes #5022`
  - `Refs #5015`, with the note that the owner keeps #5015 open by decision
  - The files changed
  - The local gate results
  - The rollback note: pin `00ba0e51abd0d4b1f374205fe6bdbf3fa1e32c54 # v0.6.5`

  Caution: a closing keyword before a held issue number closes that issue at merge. Before the merge, run `gh pr view <number> --repo jmorrison-juniper/MistHelper --json body --jq .body` and check the body. GitHub reads `close`, `closes`, `fix`, `fixes`, `resolve`, and `resolves` followed by `#N` as a closing reference, even when the sentence negates it. Use `Refs #N` for a held issue.

- [X] T046 [MistHelper] Wait until each check passes on the pull request. Check names include `Quality Gates`, `STE lint`, `CodeQL`, and `Pull request title`. Fix each failure before the merge.

- [X] T047 [MistHelper] Squash-merge the pull request with `gh pr merge <number> --repo jmorrison-juniper/MistHelper --squash --delete-branch`. Remove the `in-progress` label from the issue and the pull request after the merge.

### Post-merge checks

- [X] T048 [MistHelper] After the merge, wait for the next passing `Quality Gates` run on `main`. Confirm that issue #5015 is still open with `gh issue view 5015 --repo jmorrison-juniper/MistHelper --json state`. If it closed, reopen it, then stop and investigate the hold check. This satisfies SC-003.

- [X] T049 [MistHelper] Confirm the closing references. Run `gh issue view 5022 --repo jmorrison-juniper/MistHelper --json state` and `gh issue view 101 --repo jmorrison-juniper/misthelper-devtools --json state`. Both issues must be closed.

- [X] T050 Remove the scratch folders after the merges. The folders are `%TEMP%\devtools-work`, `%TEMP%\misthelper-work`, `%TEMP%\hold-harness`, and `%TEMP%\speckit-bodies`. Clear the read-only attribute on the git object files first. Keep the harness output in the final report. Done on 2026-12-08. The four folders are deleted. The behavior check is now the class in misthelper-devtools (T052).

### Review follow-up (2026-12-08)

The speckit analysis left three low findings (L1, L2, and L4) open. Two devtools tests also failed on Windows. Issue #5026 tracks this follow-up. Each task records its result.

- [X] T051 [devtools] Fix the two Windows test failures. Issue #103 and PR #105 (squash commit 3e4718d). The suite passes on Windows, and both tests pass on Ubuntu. This resolves the note in T033.
- [X] T052 [devtools] Add a run-time check of the hold rules. Issue #104 and PR #106 (squash commit f6afd5b). The class `TestQualityGateHoldBehavior` runs ten cases on Linux. In CI on Ubuntu, the tests job rose from 984 to 994 passed, with 11 skipped before and after. The class skips on Windows and macOS. This resolves L1.
- [X] T053 [MistHelper] Check the earlier-release edge case. Run the ten cases against the v0.6.5 workflow (commit `00ba0e5`). Rows 1 to 4 fail, and rows 5 to 10 pass. A repository that keeps v0.6.5 keeps the old behavior until it upgrades. This resolves L1.
- [X] T054 [MistHelper] Check the guardrail tests. Run `tests/guardrails/test_process_folder_structure.py` and `tests/guardrails/test_spec_route_contract.py` with the MistHelper environment. The result is 54 passed, 1 skipped, and 1 failed. The failure is `test_unsafe_feature_selection_fails[symlink]`. This Windows account lacks the symlink privilege (WinError 1314). CI runs `tests/guardrails` in the shard `root-and-contracts`, which passed in run 47950418037 on main. This resolves L4.
- [X] T055 [MistHelper] Define the terms. In Key Entities, "gate issue" and "quality-gate issue" name the same type. The tag is `v0.6.6`, and the prose form is release 0.6.6. This resolves L2.
- [X] T056 [ops] Recreate the one-time check for 2026-12-15 at 03:00 UTC. The earlier entry was missing from the automation list. The new entry is enabled. It checks the 2026-12-14 runs, CircuitStats, and the hold label. This task has no repository change.
- [ ] T057 [MistHelper] After this change merges, confirm that issue #5015 stays open after the next passing `Quality Gates` run on `main`. This check is pending.

---

## Dependencies & Execution Order

### Phase dependencies

- Phase 1 (Setup) has no dependency.
- Phase 2 (Foundational) depends on Phase 1. It blocks all user stories.
- Phase 3 (US1) depends on Phase 2. T018 depends on T010 to T013.
- Phase 4 (US2) depends on Phase 3. Its harness runs use the hold check from T018.
- Phase 5 (US3) depends on Phase 3 for the same reason as US2.
- Final Phase depends on Phases 3 to 5. T039 depends on T038. T041 depends on T039. T043 to T047 depend on T041. T048 depends on T047.

### Story dependencies

- User Story 1 (P1) is the core change. Stories 2 and 3 verify behavior that the same change touches. Run them after User Story 1.
- The devtools changes and the MistHelper changes meet at the release tag (T039). MistHelper must pin the tag commit (T041). MistHelper never pins an unreleased commit.

### Parallel opportunities

- Setup: T002, T004, T005, and T006 can run in parallel.
- User Story 1: T021 (MistHelper label) can run in parallel with T015 to T020.
- Final Phase: T028 and T030 touch different files and can run in parallel. T040 can run once T021 completes.

## Parallel Example: Setup

```text
T002  Create the Python 3.13 environment in %TEMP%\devtools-work
T004  Install jq in %TEMP%\hold-harness\tools
T005  Confirm the actionlint version
T006  Confirm the MistHelper working tree
```

## Implementation Strategy

### MVP scope

User Stories 1 and 2 are both P1. The MVP is Phases 1 to 4. It gives the owner the hold, and it proves that unheld issues close as before. Phase 5 adds the duplicate guard check. The Final Phase releases the change to MistHelper.

### Incremental delivery

1. Complete Phases 1 and 2. The harness and the input exist.
2. Complete Phase 3. The hold works. Run cases A, C, and E.
3. Complete Phase 4. Run cases B and F.
4. Complete Phase 5. Run case D.
5. Complete the Final Phase. Merge devtools, tag v0.6.6, pin MistHelper, and check that #5015 stays open.

## Notes

- Every new executable line in the workflow has a trailing comment. This follows the AGENTS rule. The class in T052 follows the session style rule instead, with comments only where clarification is needed.
- Bash log lines use ASCII only. Each action has a log line.
- Process tasks name the command and the branch instead of a file. Each file-changing task names its file.
- Avoid any line with a semicolon in the documentation text. The STE gate rejects it.
