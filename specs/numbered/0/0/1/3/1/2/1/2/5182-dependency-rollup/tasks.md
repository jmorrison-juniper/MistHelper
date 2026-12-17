# Tasks: Dependency Roll-up

**Input**: `spec.md`, `plan.md`, `design/research.md`, `design/data-model.md`, and `design/quickstart.md`

**Tests**: Run the existing dependency and workflow guardrails. Do not add a test unless a current guard cannot prove the required behavior.

**Organization**: Tasks are grouped by user story. Each story has an independent validation step.

## Phase 1: Setup

**Purpose**: Prepare an isolated environment for dependency and quality checks.

- [X] T001 Create the Python 3.15.2 environment for this worktree with `scripts/bootstrap_worktree.py`.

---

## Phase 2: Foundational

**Purpose**: Confirm the accepted scope before changing dependency files.

- [X] T002 Verify the candidate decisions and evidence in `design/research.md` and `design/data-model.md`.

**Checkpoint**: The included and excluded updates have verified version constraints.

---

## Phase 3: User Story 1 - Review one compatible roll-up (Priority: P1)

**Goal**: Update Pylint with a compatible Astroid version and consistent lock exports.

**Independent Test**: The lock check, export guard, and declaration parity guard pass for the updated development dependencies.

### Implementation for User Story 1

- [X] T003 [US1] Update the Pylint pin in `pyproject.toml` to 4.2.0.
- [X] T004 [US1] Resolve the compatible Astroid version in `uv.lock` and regenerate `requirements-dev.txt` from the lock.

### Validation for User Story 1

- [X] T005 [US1] Run the dependency lock, export, and declaration parity checks in `tests/guardrails/test_dependency_lock_file.py`, `tests/guardrails/test_dependency_export.py`, and `tests/guardrails/test_dependency_declaration_parity.py`.
- [X] T006 [US1] Run the project Pylint gate against `src/` and filter out the Pylint update if it requires unrelated source changes.

**Checkpoint**: Pylint and Astroid satisfy their declared constraints, and the dependency checks pass.

---

## Phase 4: User Story 2 - Filter incompatible updates (Priority: P1)

**Goal**: Keep conflicting package updates out of the roll-up and record their constraints.

**Independent Test**: The candidate decision record names the constraint and evidence for each excluded pull request.

### Implementation for User Story 2

- [X] T007 [US2] Confirm PRs #5035, #4890, and #4888 remain excluded in `design/data-model.md` and preserve the current constraints in `requirements.txt` and `mist-ops-platform/requirements.txt`.
- [X] T008 [US2] Confirm `design/research.md` cites the Kombu, Celery, and Radon constraints that block the excluded versions.

**Checkpoint**: No excluded update weakens or bypasses a verified dependency constraint.

---

## Phase 5: User Story 3 - Validate the combined change (Priority: P2)

**Goal**: Update the reusable workflow pin and its exact-commit guard together.

**Independent Test**: The auto-merge workflow guard passes with the new full commit.

### Implementation for User Story 3

- [X] T009 [P] [US3] Update the reusable workflow commit in `.github/workflows/auto-merge.yml`.
- [X] T010 [P] [US3] Update `VERIFIED_MERGE_RECOVERY_COMMIT` in `tests/guardrails/test_auto_merge_issue_close.py` to the same full commit.
- [X] T011 [US3] Run `tests/guardrails/test_auto_merge_issue_close.py` and confirm that the guard accepts the new pin.

**Checkpoint**: The workflow and guard name the same full commit.

---

## Phase 6: Polish and Cross-Cutting Concerns

**Purpose**: Validate the full candidate set and preserve source changes before replacing overlapping pull requests.

- [X] T012 Run each command in `design/quickstart.md` and record the actual result.
- [X] T013 Compare `pyproject.toml`, `requirements-dev.txt`, and `.github/workflows/auto-merge.yml` on the roll-up branch with PRs #5037 and #5038 before closing either source pull request.
- [X] T014 Restore `.specify/feature.json` to `specs/numbered/0/0/1/3/0/1/1/0/5030-msp-picker` before publishing the branch.
- [X] T015 Rebase the roll-up branch on current `main` and verify `.github/workflows/auto-merge.yml` retains the tested commit.
- [X] T016 Push the rebased branch with the changes to `pyproject.toml`, `uv.lock`, `requirements-dev.txt`, `.github/workflows/auto-merge.yml`, and `tests/guardrails/test_auto_merge_issue_close.py`.
- [X] T017 Open one pull request for issue #5182 using `.github/PULL_REQUEST_TEMPLATE.md`.
- [ ] T018 Wait for required checks, then close source PRs #5037 and #5038 with preservation notes for `.github/workflows/auto-merge.yml`, `pyproject.toml`, and `requirements-dev.txt`.
- [ ] T019 Enable automatic merge after required checks pass, if repository policy permits the change to `.github/workflows/auto-merge.yml`.

---

## Dependencies and Execution Order

### Phase Dependencies

- **Setup**: No prerequisites.
- **Foundational**: Depends on Setup.
- **User Stories 1, 2, and 3**: Depend on the Foundational phase. They can proceed independently after scope verification.
- **Polish**: Depends on all three user stories.

### User Story Dependencies

- **User Story 1 (P1)**: Independent after the Foundational phase.
- **User Story 2 (P1)**: Independent after the Foundational phase.
- **User Story 3 (P2)**: Independent after the Foundational phase.

### Parallel Opportunities

- T009 and T010 can run in parallel because they change separate files.
- The US1 dependency update can proceed in parallel with the US3 workflow-pin update after T002.
- US2 constraint review can proceed in parallel with both code changes.
- T012 starts after all three user stories finish. T013 through T019 must then run in order.

## Parallel Example: User Story 3

```text
Task: Update .github/workflows/auto-merge.yml to the new full commit.
Task: Update tests/guardrails/test_auto_merge_issue_close.py to the same full commit.
```

## Implementation Strategy

### MVP

Complete User Story 1 and User Story 3. Validate each story independently. Keep the conflicting updates excluded.

### Incremental Delivery

1. Verify the candidate decisions.
2. Update and validate the Pylint dependency set.
3. Update and validate the workflow pin and guard.
4. Confirm the excluded updates remain outside the roll-up.
5. Rebase and propose one pull request after all local checks pass.
