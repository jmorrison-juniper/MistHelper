# Tasks: Container DNS Preflight Runs And Reports

**Input**: Feature records from `specs/numbered/0/0/1/3/3/4/2/3/5488-container-dns-preflight/` (numeric record, managed route).

**Prerequisites**: `plan.md` (required), `spec.md` (required for user stories), `design/research.md`, `design/data-model.md`, `design/contracts/` (three files), `design/quickstart.md`.

**Tests**: Tests are required in this feature. FR-017, SC-007, SC-008, and each story's independent test need automated checks.

**Organization**: Tasks are grouped by user story (US1 to US4) so that each story can be implemented and tested independently.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies).
- **[Story]**: Which user story this task belongs to (US1, US2, US3, US4).
- Include exact file paths in descriptions.
- Tick a task only after you verify the delivered file. Add an evidence note in this form: `(delivered: path/to/file.py)`.
- If a task needs a live system or a human decision, keep the box unchecked and explain the condition in the task text.

## Implementation Handoff (read first)

- **Status**: The specification, plan, tasks, and analysis are complete. Implementation is complete for each checked task. The Delivery Evidence section names the delivered file for each checked task. Unchecked tasks name the open condition.
- **Gate**: T001. Do not edit `container/scripts/start.sh` before the file handoff from the coordinated #5473 session.
- **Owned files**: an implementer changes only these files.
  1. `container/scripts/start.sh`, lines 92 to 117 only, after T001.
  2. `src/foundation/runtime/bootstrap/dns_preflight.py`.
  3. `compose.yml`, line 135 only.
  4. `tests/unit/config/foundation/runtime/startup/bootstrap/preflight/test_dns_preflight.py`.
  5. `documentation/container-deployment.md`.
  6. `README.md`, one sentence only.
  7. `changelog.d/issue-5488-container-dns-preflight.md`, a new file.
- **Exact sources**: `design/contracts/start-script-dns-block.md` (the block), `design/contracts/dns-result-line.md` (exact text), `design/contracts/dns-fallback-setting.md` (setting rules), `design/data-model.md` (constraints).
- **Work order**: T001 and T002 first. Then T003 and T004. T005 can run beside T008 to T012 after T001. Then US2 module tasks, US3, US4, and the Polish phase.
- **Branch and state rules**: work on the worktree branch `jmorrison-juniper-dns-preflight-specification`. Before any commit, restore `.specify/feature.json` to `specs/numbered/0/0/1/3/0/1/1/0/5030-msp-picker`, or leave the file out of the commit. That file belongs to another owner.
- **Commands**: T002 runs the preflight test file. T026 runs the local gates. T032 runs the quickstart checks.
- **Definition of done**: every task is verified; the preflight test file passes; the gates in T026 to T031 are recorded; SC-005 is measured in T032; the deployment pipeline in T034 finishes with every required check green.

## Phase 1: Setup (blocking gate and baseline)

**Purpose**: Clear the handoff gate and record the baseline.

- [x] T001 Confirm that the file handoff from the coordinated #5473 session has arrived. Check the handoff against `design/contracts/start-script-dns-block.md` before any edit to `container/scripts/start.sh`.
- [x] T002 Record the baseline result of `python -m pytest tests/unit/config/foundation/runtime/startup/bootstrap/preflight/test_dns_preflight.py -q` in the issue comment. Expected: every existing test passes before any change. The existing tests cover FR-008 to FR-011.

**Checkpoint**: The handoff gate is clear and the baseline is recorded.

---

## Phase 2: Foundational (blocking prerequisites)

**Purpose**: The shared test helper and the shared report fields that every story uses.

- [x] T003 [P] Change the test helper `_repair` in `tests/unit/config/foundation/runtime/startup/bootstrap/preflight/test_dns_preflight.py` so that its default fallback resolver list is `(PODMAN_PROXY,)`. The held address adds no candidate, so the host-only expectations stay valid. Cites `FallbackResolverList.servers`.
- [x] T004 [P] Add the field `DnsRepairReport.refused` (default `()`) and the field `DnsRepairReport.probe_rejected` (default `False`) to `DnsRepairReport` in `src/foundation/runtime/bootstrap/dns_preflight.py`, with docstring entries. Cites `DnsRepairReport.refused`, `DnsRepairReport.probe_rejected`.

**Checkpoint**: The helper and the report fields exist, and the existing tests still pass.

---

## Phase 3: User Story 1 - The DNS preflight runs with the image interpreter (Priority: P1) MVP

**Goal**: The start script runs the preflight with `/usr/local/bin/python3` and writes one result line.

**Independent Test**: The static checks pass on the block. The subprocess run with a stub interpreter writes exactly one result line and exits with 0.

- [x] T005 [P] [US1] Replace lines 92 to 117 of `container/scripts/start.sh` with the block in `design/contracts/start-script-dns-block.md`. Depends on T001. Cites `DnsResultLine.outcome`, `DnsDetailLine.prefix`.
- [x] T006 [US1] Add the class `TestStartScriptDnsBlock` to `tests/unit/config/foundation/runtime/startup/bootstrap/preflight/test_dns_preflight.py`. Assert these facts: the block names `/usr/local/bin/python3` and never `python3.13`; the module invocation line has no `2>/dev/null`; the comment above the block names no host resolver mount (FR-015); the SNMP and metrics lines still name `/usr/local/bin/python3` (FR-018). Include failing samples that prove the check fails on `python3.13` and on a module invocation with `2>/dev/null` (FR-017). Depends on T005.
- [x] T007 [US1] Add the class `TestStartScriptDnsBlockRuns` to the same test file. Extract the block by its markers, replace the interpreter path with a stub path, replace `cd /app` with a temporary directory, and stub `log_container_event`. Assert one result line (counting rule) and exit 0. Skip with a reason on Windows and when `bash` is absent. Cites `DnsResultLine.outcome`, `DnsDetailLine.prefix`. Depends on T005.

**Checkpoint**: US1 works alone. The block runs the image interpreter and logs one result line.

---

## Phase 4: User Story 2 - A failed run names its cause (Priority: P1) MVP

**Goal**: Each failure shows its cause in one line. A refused write, an invalid `MIST_HOST`, and a missing interpreter each produce one clear line. Module warnings reach the log.

**Independent Test**: A refused write reports "write was refused" and stops the walk. An invalid `MIST_HOST` sends no DNS query. A missing interpreter gives one `process_failed` line with the exit status and the last error line. Module warnings appear as detail lines.

- [x] T008 [US2] Update `ContainerDnsRepair.repair()` in `src/foundation/runtime/bootstrap/dns_preflight.py`. Stop the candidate walk after a refused write, and store the answering address in `DnsRepairReport.refused`. Extract a helper if the 25-line limit requires it. Cites `DnsRepairReport.refused`, `DnsRepairReport.added`, `DnsRepairReport.rejected`, `DnsRepairReport.already_working`. Depends on T004.
- [x] T009 [US2] Update `DnsRepairReport.describe()` in `src/foundation/runtime/bootstrap/dns_preflight.py` to use the exact texts in `design/contracts/dns-result-line.md`. Branch order: invalid probe host, already working, added, refused, no answer, no candidate. Cites `DnsResultLine.outcome`, `DnsRepairReport.probe_rejected`. Depends on T008.
- [x] T010 [US2] Add the probe host rule to `src/foundation/runtime/bootstrap/dns_preflight.py`. Add a static method `is_bare_host_name` that accepts ASCII letters, digits, and hyphens in dot-separated labels. Each label holds 1 to 63 characters and does not start or end with a hyphen. The whole name holds 253 characters or fewer. In `repair()`, return `probe_rejected=True` before any socket call when the rule fails, and log a warning that does not echo the value. Cites `ProbeHost.name`, `DnsRepairReport.probe_rejected`. Depends on T008.
- [x] T011 [US2] Add unit tests to `tests/unit/config/foundation/runtime/startup/bootstrap/preflight/test_dns_preflight.py`. Assert these facts: a refused write reports the text "write was refused" and never "no resolver answered"; a refused write stops the walk, which the test proves by counting probes; `added` and `refused` are never both set. Cites `DnsRepairReport.refused`, `DnsRepairReport.added`, `DnsRepairReport.resolved`. Depends on T009.
- [x] T012 [US2] Add a parametrized test to the same file for the probe host rule. Accept bare names such as `api.mist.com`, `api.eu.mist.com`, and `localhost`. Reject a scheme, a slash, a port, a space, non-ASCII text, an empty label, a label of 64 characters, a name longer than 253 characters, and a leading hyphen. For each rejected value, `query` and `add_nameserver` are never called, and the report has `probe_rejected` set. Cites `ProbeHost.name`, `DnsRepairReport.probe_rejected`. Depends on T010.
- [x] T013 [US2] Add a subprocess test to the same file for the failure path. An interpreter path that does not exist must give exactly one `process_failed` line with exit status 127 and the last non-empty error line, and the block must still exit 0. Cites `DnsResultLine.outcome`. Depends on T007.
- [x] T014 [US2] Add a subprocess test to the same file. A stub that writes several stderr lines must give one detail line for each stderr line, with the prefix `[DNS] Detail: `. A final stderr line without a trailing newline must still appear. No detail line counts as a result line. Cites `DnsDetailLine.prefix`, `DnsResultLine.outcome`. Depends on T007.
- [x] T015 [US2] Add an ASCII test to the same file. Every outcome text and every detail text, built from ASCII inputs and from a rejected probe host, contains only ASCII characters and no newline (Principle V). Cites `DnsResultLine.text`, `DnsResultLine.outcome`. Depends on T009.

**Checkpoint**: US2 works alone. Each failure names its cause in one line, and no invalid probe host reaches the network.

---

## Phase 5: User Story 3 - The fallback repair adds a working resolver (Priority: P2)

**Goal**: The fallback resolver list comes from `DNS_FALLBACK_SERVERS` with the documented unset, blank, and list rules.

**Independent Test**: An unset variable gives the default list. A blank variable gives no candidate, even when the host resolver list exists. The compose default uses the `-` operator.

- [x] T016 [US3] Update `ContainerDnsRepair.from_environment()` in `src/foundation/runtime/bootstrap/dns_preflight.py`. An unset variable uses `DEFAULT_FALLBACK_SERVERS = ("1.1.1.1", "8.8.8.8")`. A blank variable gives an empty tuple. Validate each entry with `ipaddress.IPv4Address`. Drop an invalid entry with a warning that names it. Cites `FallbackResolverList.servers`, `FallbackResolverList.source_default`. Depends on T004.
- [x] T017 [US3] Update `ContainerDnsRepair.candidates()` in `src/foundation/runtime/bootstrap/dns_preflight.py` to return an empty tuple when the fallback resolver list is empty, so that the host resolver list is not used either. Update the module docstring and the `from_environment` docstring to state this rule. Cites `FallbackResolverList.servers`, `ContainerResolverFile.nameservers`. Depends on T016.
- [x] T018 [US3] Update the no-candidate text in `DnsRepairReport.describe()` in `src/foundation/runtime/bootstrap/dns_preflight.py` to the text in `design/contracts/dns-result-line.md`. Cites `DnsResultLine.outcome`. Depends on T009.
- [x] T019 [US3] Add unit tests to `tests/unit/config/foundation/runtime/startup/bootstrap/preflight/test_dns_preflight.py`. Assert these facts: an unset variable gives the default list; a blank variable gives no candidate even when the host resolver list exists; an invalid entry is dropped with a logged warning (caplog); a blank `MIST_HOST` gives `api.mist.com`. Cites `FallbackResolverList.servers`, `FallbackResolverList.source_default`, `ProbeHost.name`. Depends on T003, T017.
- [x] T020 [P] [US3] Change line 135 of `compose.yml` to `DNS_FALLBACK_SERVERS=${DNS_FALLBACK_SERVERS-1.1.1.1,8.8.8.8}`. Add a comment above the line that says `:-` would replace a blank value with the default. Cites `FallbackResolverList.servers`.
- [x] T021 [US3] Add a guard to `tests/unit/config/foundation/runtime/startup/bootstrap/preflight/test_dns_preflight.py`. Assert that the compose default uses the `-` operator and that its list equals `DEFAULT_FALLBACK_SERVERS`. Include a failing sample that uses `:-`, and prove that the guard fails on it. Cites `FallbackResolverList.servers`, `FallbackResolverList.source_default`. Depends on T016, T020.

**Checkpoint**: US3 works alone. The fallback rules match the contract, and the compose default keeps an empty value.

---

## Phase 6: User Story 4 - An operator reproduces the result by hand (Priority: P3)

**Goal**: The operator guide lists the outcomes, the setting rules, the probe host rule, and the reproduction command.

**Independent Test**: The docs guard passes, and the section exists in the guide.

- [x] T022 [P] [US4] Add the section "DNS name resolution repair" to `documentation/container-deployment.md` before "Corporate proxy and TLS certificates". Include the three setting states, the outcome table from `design/contracts/dns-result-line.md`, the probe host rule, the optional Linux-only host resolver mount with a note that the shipped compose file does not mount it, and the reproduction command from quickstart Q5. Review step: confirm that the section meets FR-015 and FR-016. Cites `DnsResultLine.outcome`, `FallbackResolverList.servers`, `ProbeHost.name`.
- [x] T023 [P] [US4] Add one sentence and a link to the section from T022 under "Run as a container" in `README.md`. Keep the sentence in Simplified Technical English, because `README.md` is in the STE gate.
- [x] T024 [P] [US4] Add the release-note fragment `changelog.d/issue-5488-container-dns-preflight.md`. Use one `###` heading, a `Fixed` bullet for the silent skip, and a `Changed` bullet for the empty-value rule. Name issue #5488 in each bullet.
- [x] T025 [US4] Add a docs guard to `tests/unit/config/foundation/runtime/startup/bootstrap/preflight/test_dns_preflight.py`. Assert that `documentation/container-deployment.md` and `README.md` never say that the shipped compose file mounts `/etc/resolv.conf.host`. Include a failing sample. Depends on T022, T023.

**Checkpoint**: US4 works alone. The operator can check the result by hand.

---

## Phase 7: Polish & Cross-Cutting Concerns

**Purpose**: Gates, reviews, measurement, and the deployment pipeline.

- [x] T026 [P] Run and record the output of each local gate: `python -m py_compile src/foundation/runtime/bootstrap/dns_preflight.py`, `python -m ruff check`, `python -m black --check`, `python -m mypy` with `MYPY_PATHS` from `.github/workflows/ci.yml`, the test file from T002, and `bash -n` on the block extracted from `container/scripts/start.sh`.
- [x] T027 [P] Run and record the code quality checks on `src/foundation/runtime/bootstrap/dns_preflight.py`: `radon cc src/foundation/runtime/bootstrap -j | complexity-gate --max 10`, `bandit -c pyproject.toml -r src/foundation/runtime/bootstrap -q`, `pylint src/foundation/runtime/bootstrap/dns_preflight.py --max-args=5 --max-branches=5 --max-statements=25`, `vulture` with `VULTURE_PATHS` from `ci.yml`, `pydocstyle` and `interrogate` for the module, and `symbol-diff --base origin/main src/foundation/runtime/bootstrap/dns_preflight.py`. The 25-line limit is checked in review.
- [x] T028 Review the implementation against Principles VI and VII. Every changed line of the module, the block, the compose line, and the tests has an inline comment on the same line. Every action logs before and after. Record the review in the issue comment.
- [x] T029 Review that `PROBE_TIMEOUT_SECONDS` stays at 3.0 in `src/foundation/runtime/bootstrap/dns_preflight.py` (FR-014). This is a review step. Do not add a constant-only test.
- [x] T030 Run `ste-linter --config .ste-linter.toml --min-score 80` on `README.md` and on each feature Markdown file. Record each score. Each file must score 80 or above.
- [x] T031 Run the test quality procedure in `.github/copilot-instructions.md`. Commit the intended tests first. Expected: `gate: 0 new findings vs baseline`.
- [x] T032 Run quickstart Q3, Q3b, Q4, Q5, Q7, and Q8. Record each output and the measured worst case (SC-005). If the worst case is above 30 seconds, follow research R9 and record the decision.
- [x] T033 Run quickstart Q9. Remove only the ephemeral containers named `misthelper-tmp-issue5488-*`.
- [ ] T034 Run the deployment pipeline from Principle IV. Commit with the subject `fix(container): run the DNS preflight with the image Python`. Rebase, push the branch, open the pull request, wait for every required check, squash merge, verify the image revision label, deploy, and check health. Do not add an Agent assessment block, because that setting is turned off.
- [x] T035 File the remediation issue for the 349 children of `changelog.d/`, as Principle I requires. Filing needs approval from the parent first. Keep this box unchecked until the issue exists.

**Checkpoint**: Every gate result is recorded, and the pipeline is complete.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: no dependencies. T001 gates every start-script change.
- **Foundational (Phase 2)**: depends on Setup. Blocks US2 and US3.
- **US1 (Phase 3)**: depends on T001. Its start-script work does not depend on the module.
- **US2 (Phase 4)**: depends on T004 and T007.
- **US3 (Phase 5)**: depends on T004 and T009.
- **US4 (Phase 6)**: documentation. T025 depends on T022 and T023.
- **Polish (Phase 7)**: depends on every story.

### User Story Dependencies

- US1 is independent of the module tasks, but it depends on T001.
- US2 and US3 share `src/foundation/runtime/bootstrap/dns_preflight.py`, so their module tasks run in order.
- US4 documents behavior, so it runs after that behavior is final.

### Within Each User Story

- Static checks and the block (US1) come before the subprocess checks.
- Report fields (T004) come before repair logic (T008 and T010).
- Describe text (T009) comes before its tests (T011 and T015).

### Parallel Opportunities

- T003 and T004 edit different files.
- T005 can run beside T008 to T012, because the block and the module are different files, after T001.
- T020, T022, T023, and T024 edit different files.
- T026 and T027 use different tools and do not share writes.

## Parallel Example: User Story 2

```bash
# After T001 clears the handoff and T008 is done, these edit different files and can run in parallel:
Task: "Replace lines 92 to 117 of container/scripts/start.sh with the block in design/contracts/start-script-dns-block.md"  # T005
Task: "Update DnsRepairReport.describe() in src/foundation/runtime/bootstrap/dns_preflight.py"                             # T009
```

## Implementation Strategy

### MVP First (User Story 1 and User Story 2)

US1 and US2 are both P1. US1 alone fixes the silent skip, but a fix without failure reporting leaves the operator without a cause. So the MVP is US1 and US2 together.

1. Complete Phase 1 (T001 gate and baseline).
2. Complete Phase 2 (T003, T004).
3. Complete Phase 3 (US1) and Phase 4 (US2).
4. Stop and validate: the test file passes, and the block gives one result line.

### Incremental Delivery

1. Setup and Foundational: the foundation is ready.
2. Add US1 and US2: test independently, then merge as the MVP.
3. Add US3: fallback rules and compose default, test independently.
4. Add US4: documentation and changelog, test independently.
5. Polish: gates, measurement, and the deployment pipeline.

## Notes

- Tests are required here. FR-017, SC-007, SC-008, and each story's independent test need automated checks.
- Each task names the constrained fields it cites, with the exact `Entity.field` from `design/data-model.md`.
- FR-014 has no test by design. T029 is the review step for it.
- Add no file to `tests/guardrails/`, which already has 79 direct children.

## Delivery Evidence

The [issue record](https://github.com/jmorrison-juniper/MistHelper/issues/5488#issuecomment-7997681755) gives the commands, outputs, and limits of the isolated smoke test.

- T001: Gate cleared. The coordinator relayed that the PR #5496 author handed off `container/scripts/start.sh` and will not edit it again. PR #5496 changes that file at lines 22, 124 to 148, 150, 165, and 215 of `main`. No change reaches lines 92 to 117.
- T002: Baseline before any change: 34 passed.
- T003, T004, T008 to T018: `src/foundation/runtime/bootstrap/dns_preflight.py`. The focused test file gives 71 passed.
- T005: `container/scripts/start.sh` lines 92 to 117 replaced by the marked block. `bash -n container/scripts/start.sh` exits 0.
- T006, T007, T013, T014: `tests/unit/config/foundation/runtime/startup/bootstrap/preflight/test_dns_preflight.py`. The subprocess tests run under Git Bash through `tests/unit/prod_readiness/operations/exporting/container/build_support/bash_support.py`. They skip with a reason when no capable bash exists.
- T011, T012, T015, T019, T021, T025: `tests/unit/config/foundation/runtime/startup/bootstrap/preflight/test_dns_preflight.py`.
- T008 and T009: `repair()` sets `DnsRepairReport.resolved` only for an existing resolution or a successful write. `describe()` supplies `DnsResultLine.text`. See [the data model](design/data-model.md) and T011 and T015.
- T020: `compose.yml` uses the `-` operator. Both protected hashes in `tests/unit/container/output_defaults/contract.py` match the file. The inline comment changes no parsed value.
- T022: `documentation/container-deployment.md`, section "DNS name resolution repair".
- T023: `README.md`, one sentence in "Run as a container".
- T024: `changelog.d/issue-5488-container-dns-preflight.md`.
- T026: Compilation, Ruff, Black, mypy (941 files), and Bash syntax checks passed. The 71 DNS tests covered 94.05% of the module. The shell harness uses a private temporary directory and proves that the next command runs.
- T027: Complexity, Bandit, Vulture and pydocstyle passed. Pylint scored 10.00/10. Interrogate reported 100%. Against `origin/main`, `symbol-diff` reports five intended additions and no loss. It exits 1 for additions. No module-level name changed after `fa7afe62c`.
- T028: The issue record covers 90 module statements, 172 DNS test statements, the startup block, the Compose setting and both hash entries. The review covered logging before and after each action. It does not replace reviewer approval.
- T029: `PROBE_TIMEOUT_SECONDS` remains 3.0 in the module.
- T030: The STE threshold is 80. Scores: README 98, deployment 97, fragment 96, plan 97, specification 96, tasks 97, data model 99, quickstart 99, research 98, checklist 95. The fallback, result, and startup contracts scored 96, 99, and 96.
- T031: The preflight validated four inputs after commit `14afac151`. Against `origin/main`, the analyzer checked one changed test file and found no findings. The full scan checked 1,329 files and 384 findings. Both reported `gate: 0 new findings vs baseline`.
- T032: Q3 used `localhost`. Q3b rejected a URL without a lookup. Q4 confirmed Python 3.15.2 and no Python 3.13. Q5 returned one result and status 0. Q7 preserved blank, explicit and unset values.
- T032, SC-005: [Q8](design/quickstart.md) used two fallback resolvers and one simulated host resolver. Five UDP queries received no reply. The worktree module took 19.139 seconds and the startup block took 19.121 seconds. With Compose, the times were 27.543 and 26.182 seconds. Both met the 30-second limit. R9 keeps the 3.0-second timeout. A separate repair preserved the original resolver. A new process resolved the test name to `192.0.2.99`.
- T033: Q9 found no remaining test container, volume, network, or pod under `misthelper-tmp-issue5488-dns5501`.
- T034: Open. The required `pip-audit (CVE scan)` reports Pillow 13.0.0, CVE-2026-137940 (#5408). The isolated test stopped after the DNS block. Live service startup, release image verification, deployment, and health checks remain open. The draft PR must not merge.
- T035: Done. The release coordinator approved the separate folder remediation issue, and the issue is filed with the labels `refactor` and `docs`. Issue link: https://github.com/jmorrison-juniper/MistHelper/issues/5658. The 16 requirements checklist entries remain with the reviewer.
