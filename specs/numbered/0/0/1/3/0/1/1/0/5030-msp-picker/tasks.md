# Tasks: MSP Picker for License Export

**Input**: Feature documents under `specs/numbered/0/0/1/3/0/1/1/0/5030-msp-picker/`.

**Prerequisites**: `plan.md`, `spec.md`, `design/research.md`, `design/data-model.md`, `design/contracts/menu-238.md`, and `design/quickstart.md`.

**Tests**: The specification and constitution require unit, integration-path, and edge-case tests. Mock the Mist SDK in every test.

**Organization**: Tasks follow User Story 1. The setup environment is ready, and no shared foundation change is required.

## Format

- `[P]` marks work that can run in parallel in different files.
- `[US1]` maps a task to User Story 1.
- Keep each test and implementation task in the listed order.

## Phase 1: Setup

**Purpose**: Prepare the project environment.

The worktree uses Python 3.15.2 and the locked development dependencies. The bootstrap completed before task generation.

## Phase 2: Foundational

**Purpose**: Confirm shared prerequisites.

No shared source module, API transport, or data schema change is required.

## Phase 3: User Story 1 - Select an MSP for License Export (Priority: P1)

**Goal**: Let the operator select an MSP by name when the current session contains MSP grants.

**Independent Test**: Provide two unique grants, choose the second item, and verify that menu 238 uses the second MSP ID. Also verify the single-grant, no-grant, portal-ID, cancel, and invalid-choice paths.

### Tests for User Story 1

- [ ] T001 [US1] Add tests for one grant, multiple grants, displayed names and roles, duplicate IDs, portal ID input, and manual fallback in `tests\unit\export\test_msp_license_exporter.py`. Run them before source changes.
- [ ] T002 [US1] Add tests for missing IDs, missing names, cancellation, and invalid choices in `tests\unit\export\test_msp_license_exporter.py`. Assert valid selection makes no discovery request and aborted selection makes no license request or write.

### Implementation for User Story 1

- [ ] T003 [US1] Add grant validation and numbered selection helpers in `src\operations\exporting\export\msp_license_exporter.py`. Cite `design/data-model.md` for `MSP Grant.msp_id`, `MSP Grant.msp_name`, `MSP Grant.role`, and `MSP Choice.msp_id`. Add inline comments and before-and-after action logs.
- [ ] T004 [US1] Update `MSPLicenseExporter.licenses` in `src\operations\exporting\export\msp_license_exporter.py` to use the selection result, keep the manual fallback and portal ID input, and stop before export on cancellation. Add comments and action logs for the new prompt.
- [ ] T005 [P] [US1] Add the issue release note in `changelog.d\issue-5030-msp-picker.md` with one `###` heading and one bullet for issue #5030.

**Checkpoint**: Menu 238 must select a known MSP, keep the portal ID answer, and stop safely on cancellation.

## Phase 4: Polish and Cross-Cutting Checks

**Purpose**: Verify the user story and preserve repository gates.

- [ ] T006 Run `python -m pytest tests\unit\export\test_msp_license_exporter.py tests\unit\web_portal\test_portal_required_answers.py`.
- [ ] T007 Run the changed-file quality gates for `src\operations\exporting\export\msp_license_exporter.py` and `tests\unit\export\test_msp_license_exporter.py`.
  - `python -m ruff check src\operations\exporting\export\msp_license_exporter.py tests\unit\export\test_msp_license_exporter.py`
  - `python -m black --check src\operations\exporting\export\msp_license_exporter.py tests\unit\export\test_msp_license_exporter.py`
  - `python -m py_compile src\operations\exporting\export\msp_license_exporter.py`
  - `python -m mypy src/ MistHelper.py wsgi.py scripts/mist_ideas_analyzer_pkg/__init__.py scripts/mist_ideas_distiller_v2_pkg/__init__.py --config-file pyproject.toml`
  - `radon cc src\operations\exporting\export -j | complexity-gate --max 10`
  - `bandit -c pyproject.toml -r src\operations\exporting\export -q`
  - `symbol-diff --base origin/main src\operations\exporting\export\msp_license_exporter.py`
- [ ] T008 Run `python -B -m pytest -p no:cacheprovider -s -q tests\guardrails\local_test_quality_loop\test_guidance.py::TestLiveGuides`. After commit and rebase, run `test-quality-analyzer --gate --config .github\test-quality-config.toml --baseline .github\test-quality-baseline.json --changed-from origin/main --full-gate-path .github\workflows\ci.yml --full-gate-path requirements-dev.txt` before push.
- [ ] T009 Run `ste-linter --config .ste-linter.toml --min-score 80` on `spec.md`, `plan.md`, `tasks.md`, `design\research.md`, `design\data-model.md`, `design\quickstart.md`, `design\contracts\menu-238.md`, and `design\checklists\requirements.md`. Verify the relative links in `plan.md` and `design\checklists\requirements.md`.
- [ ] T010 Run the Spec Kit consistency analysis on `spec.md`, `plan.md`, `tasks.md`, and files under `specs\numbered\0\0\1\3\0\1\1\0\5030-msp-picker\design\`.
- [ ] T011 Commit the feature source, tests, and `changelog.d\issue-5030-msp-picker.md` with a Conventional Commit message. Include the required co-author trailer.
- [ ] T012 Rebase `3924-msp-picker` on `origin/main`, rerun affected gates, and run the changed-test gate from `.github\copilot-instructions.md` before push.
- [ ] T013 Push the feature branch and open a pull request with `.github\PULL_REQUEST_TEMPLATE.md`. Include `Closes #5030` and local gate results.
- [ ] T014 Run `gh pr checks <number> --watch` for required checks in `.github\workflows\ci.yml` and `.github\workflows\codeql.yml`. Follow the serial merge policy. Squash only after checks pass and the owner approves.
- [ ] T015 After merge, wait for `.github\workflows\container-build.yml` and verify the image revision matches the merged commit.
- [ ] T016 Deploy the image from `compose.yml` and verify product health. Keep this task blocked until the user approves production deployment.

## Dependencies and Execution Order

### Phase Dependencies

- Setup is complete.
- No shared foundational work blocks User Story 1.
- Polish checks depend on the User Story 1 implementation.

### User Story Dependencies

- User Story 1 is the only story and has no dependency on another story.
- T003 and T004 depend on the failing tests in T001 and T002.
- T005 can run in parallel with T001 and T002 because it changes a separate file.
- T006 through T010 run after T001 through T005.
- T011 follows the local test and quality gates.
- T012 depends on T011 and the latest `origin/main` commit.
- T013 follows T012. T014 follows the required PR checks.
- T015 follows the squash merge. T016 requires user approval.

### Parallel Opportunities

- Run T005 while another contributor adds T001 and T002.
- Do not run T001 and T002 in parallel because both change the same test file.
- Run static quality checks in T007 after the implementation tasks finish.
- Run T005 while the source and tests change because it edits a separate file.

## Parallel Example: User Story 1

```text
Task T005: Add the issue release note in changelog.d\issue-5030-msp-picker.md
Task T001: Add selection tests in tests\unit\export\test_msp_license_exporter.py
```

## Implementation Strategy

1. Keep User Story 1 as the MVP.
2. Add and run the selection tests before the source change.
3. Implement the selector and keep the existing manual-ID and portal-ID paths.
4. Run the focused tests and applicable local gates.
5. Complete the test-quality ratchet before push.
6. Follow the required pull request and deployment pipeline. Get user approval before production deployment.
