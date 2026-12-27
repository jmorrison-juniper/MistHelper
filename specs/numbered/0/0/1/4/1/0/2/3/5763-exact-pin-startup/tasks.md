# Tasks: Preserve Exact Dependency Pins

**Input**: `spec.md`, `plan.md`, and the supporting documents in `design/`.

**Tests**: The repository requires focused regression and edge-case tests.

**Organization**: Tasks follow the independent user stories in `spec.md`.

## Phase 1: Setup

No project setup changes are required.

## Phase 2: Foundational

No blocking infrastructure changes are required.

## Phase 3: User Story 1 - Preserve a Matching Exact Pin (Priority: P1)

**Goal**: Keep an installed package unchanged when it meets one exact version pin.

**Independent Test**: Provide a matching exact pin and a newer published version. Confirm no installer call occurs and the skip log names the package and pin.

### Tests for User Story 1

- [x] T001 [US1] Add a regression test for a matching exact pin with a newer version in `tests/unit/config/foundation/runtime/startup/bootstrap/dependency/test_dependency_check_paths.py`. (delivered: tests/unit/config/foundation/runtime/startup/bootstrap/dependency/test_dependency_check_paths.py)

### Implementation for User Story 1

- [x] T002 [US1] Skip the latest-version upgrade and log the exact pin in `src/foundation/runtime/bootstrap/dependency_check.py` after T001 fails. (delivered: src/foundation/runtime/bootstrap/dependency_check.py)

## Phase 4: User Story 2 - Preserve Other Dependency Behavior (Priority: P2)

**Goal**: Keep repair behavior for a mismatched exact pin and upgrade behavior for a flexible requirement.

**Independent Test**: Confirm a mismatched exact pin uses the repair path and a flexible requirement still attempts its latest-version upgrade.

### Tests for User Story 2

- [x] T003 [US2] Test a mismatched exact pin and a wildcard equality rule, then confirm the existing flexible-requirement and no-new-version tests in `tests/unit/config/foundation/runtime/startup/bootstrap/dependency/test_dependency_check_paths.py`. (delivered: tests/unit/config/foundation/runtime/startup/bootstrap/dependency/test_dependency_check_paths.py)

## Phase 5: Polish and Cross-Cutting Concerns

- [x] T004 [P] Add the required issue release note in `changelog.d/issue-5763-exact-pin-startup.md`. (delivered: changelog.d/issue-5763-exact-pin-startup.md)
- [x] T005 Run the focused pytest, compile, Ruff, and Black commands in `specs/numbered/0/0/1/4/1/0/2/3/5763-exact-pin-startup/design/quickstart.md`. (delivered: specs/numbered/0/0/1/4/1/0/2/3/5763-exact-pin-startup/design/quickstart.md)
- [x] T006 Document the startup dependency pin behavior in `README.md`. (delivered: README.md)

## Dependencies and Execution Order

### Phase Dependencies

- Setup and Foundational require no changes.
- User Story 1 can start immediately.
- User Story 2 tests follow the implementation because they share the same test file.
- Polish validation follows all implementation and documentation changes.

### User Story Dependencies

- User Story 1 (P1) has no story dependency.
- User Story 2 (P2) depends on User Story 1 because both use the same test file and dependency classifier.

### Parallel Opportunities

- T004 can run alongside T001 because it changes a different file.
- No other tasks can run in parallel because the remaining tasks share files or depend on earlier work.

## Parallel Example: User Story 1

```text
Run T001 and T004 in parallel because they edit different files.
```

## Implementation Strategy

### MVP First

1. Complete T001 and confirm it fails for the current behavior.
2. Complete T002 and validate User Story 1 independently.
3. Complete T003 to verify repair and flexible-requirement behavior.
4. Complete T004 and T005.

### Incremental Delivery

Deliver User Story 1 first. Then verify User Story 2 without changing its existing behavior.

## Notes

- Check off a task only after you verify its delivered file.
- Record the delivered file path beside each completed task.
- Keep each test offline and use mocked package versions.
