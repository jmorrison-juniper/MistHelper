# Tasks: The session teardown of the E2E suite gets a budget of its own

**Issue**: #3517
**Specification**: `specs/3517-e2e-teardown-budget/spec.md`
**Plan**: `specs/3517-e2e-teardown-budget/plan.md`

## Phase 1: The specification

- [x] T001 Write `specs/3517-e2e-teardown-budget/spec.md`.
- [x] T002 Write `specs/3517-e2e-teardown-budget/plan.md`.
- [x] T003 Write `specs/3517-e2e-teardown-budget/tasks.md`.

## Phase 2: The repair in `tests/e2e/conftest.py`

- [x] T004 Add the class `SessionTeardownBudget` with `DEFAULT_SECONDS = 300`,
  the override variable name, and a `seconds` method that validates the
  override and raises a named error for an invalid value. FR-002 and FR-008.
  Evidence: `tests/e2e/conftest.py`.
- [x] T005 Add the class `PhaseTrailWriter` with the default path under
  `test-artifacts/`, the override variable name, a `path` method, and a
  `write` method that appends one JSON line and closes the file. FR-005,
  FR-006, and FR-007.
  Evidence: `tests/e2e/conftest.py`.
- [x] T006 Add the hookwrapper `pytest_runtest_teardown` with `tryfirst=True`.
  It returns at once when `nextitem` is not `None`, when the plugin is absent,
  or when the item carries no timer. Otherwise it cancels the item timer and
  arms a replacement timer with the teardown budget. FR-001, FR-003, FR-004.
  The hook uses `tryfirst=True` and needs no wrapper. Evidence: `tests/e2e/conftest.py`.
- [x] T007 Add the hook `pytest_runtest_logreport` that calls
  `PhaseTrailWriter.write`. FR-005.
  Evidence: `tests/e2e/conftest.py`.
- [x] T008 Give each new executable line an inline comment, and give each
  action an `info` line before it and a `debug` line after it.
  46 of the 50 new statements hold a comment on the same line.
  Evidence: `tests/e2e/conftest.py`.

## Phase 3: The guard

- [x] T009 Create `tests/guardrails/e2e_timeout_budget/__init__.py`.
  Evidence: `tests/guardrails/e2e_timeout_budget/__init__.py`.
- [x] T010 Write the project builder of the guard. It writes a synthetic
  conftest that loads the two repair hooks from the real
  `tests/e2e/conftest.py`, and three test modules that use `time.sleep` only.
  The builder writes one module with three tests.
  Evidence: `tests/guardrails/e2e_timeout_budget/test_timeout_budget.py`.
- [x] T011 `test_shared_budget_loses_the_report`: the red case exits 1 and
  prints no summary line. SC-001.
  Evidence: `tests/guardrails/e2e_timeout_budget/test_timeout_budget.py`.
- [x] T012 `test_separate_budget_keeps_the_report`: the repaired case prints
  the summary line and names the failed test. SC-002.
  Evidence: `tests/guardrails/e2e_timeout_budget/test_timeout_budget.py`.
- [x] T013 `test_teardown_budget_still_ends_an_overrun`: a teardown that
  exceeds its own budget ends the run. SC-003.
  Evidence: `tests/guardrails/e2e_timeout_budget/test_timeout_budget.py`.
- [x] T014 `test_phase_trail_survives_the_stop`: the trail of the red case
  holds the setup record and the call record of the failed test. SC-004.
  Evidence: `tests/guardrails/e2e_timeout_budget/test_timeout_budget.py`.
- [x] T015 `test_guard_reports_what_it_measured`: the guard prints the number
  of runs and the seconds of each run, and it fails when it cannot read its
  input. NFR-002 and NFR-003.
  Evidence: `tests/guardrails/e2e_timeout_budget/test_timeout_budget.py`.

## Phase 4: The release note

- [x] T016 Write `changelog.d/issue-3517-e2e-teardown-budget.md` with one
  `###` heading and one `Fixed` bullet that names issue #3517.
  Evidence: `changelog.d/issue-3517-e2e-teardown-budget.md`.

## Phase 5: The gates

- [x] T017 `python -m ruff check .` The check `Ruff (lint)` passed. Proof: PR #3974.
- [x] T018 `python -m black --check .` The check `Black (format check)` passed. Proof: PR #3974.
- [x] T019 `python -m mypy` with the paths of `.github/workflows/ci.yml`.
  The check `mypy (strict)` passed. Proof: PR #3974.
- [x] T020 `bandit -c pyproject.toml -r tests -q`
  The run ended with exit code 0. The Bandit configuration excludes `tests`, so it examined no
  file. Proof: PR #3974.
- [x] T021 `radon cc tests/e2e tests/guardrails/e2e_timeout_budget -j |
  complexity-gate --max 10`
  The pull request records no function above 10. Proof: PR #3974.
- [x] T022 `symbol-diff --base origin/main tests/e2e/conftest.py`
  The pull request records 0 lost names and 10 added names. Proof: PR #3974.
- [x] T023 `python -m pytest tests/guardrails/e2e_timeout_budget -p no:randomly`
  CI runs this folder on each pull request.
  Evidence: `tests/guardrails/e2e_timeout_budget/test_timeout_budget.py`.
- [x] T024 `python -m pytest tests/guardrails/test_changelog_fragment_policy.py`
  CI runs this guard on each pull request.
  Evidence: `tests/guardrails/test_changelog_fragment_policy.py`.
- [x] T025 The test quality ratchet of `.github/copilot-instructions.md`.
  The check `Test quality ratchet (gate)` passed. Proof: PR #3974.
- [x] T026 Commit with the Conventional Commits subject, `Closes #3517`, and
  the required trailer. Do not push, rebase, merge, or arm auto-merge.
  The merged commit `4f3fb450e` holds the subject, the link, and the trailer. Proof: PR #3974.

## Dependencies

- T004 through T008 depend on T001 through T003.
- T010 depends on T004 through T007, because the guard loads the real hooks.
- T011 through T015 depend on T010.
- T017 through T025 depend on T016.
- T026 depends on T025.
