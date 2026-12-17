# Feature Specification: Dependency Roll-up

**Feature Branch**: `5182-dependency-rollup`

**Created**: 2026-12-17

**Status**: Draft

**Input**: User description:

```text
"Brainstorm an attempt to resolve all the dependency conflicts that you have listed above them independently, but try to do one big merge and see what you can accomplish or what needs filtered out. I still think that's too many dependencies"
```

## User Scenarios & Testing

### User Story 1 - Review one compatible roll-up (Priority: P1)

As a maintainer, I want one pull request for compatible updates so I can review and validate them together.

**Why this priority**: One pull request reduces separate reviews and avoids a burst of merges.

**Independent Test**: Review the proposed pull request and confirm that it contains only compatible updates with their required tests.

**Acceptance Scenarios**:

1. **Given** compatible Pylint and Astroid updates, **When** the roll-up is prepared, **Then** both updates appear together with refreshed dependency exports.
2. **Given** the workflow pin update, **When** the roll-up is prepared, **Then** the guard that checks the pin accepts the new value.

---

### User Story 2 - Filter incompatible updates (Priority: P1)

As a maintainer, I want incompatible updates excluded with evidence so the roll-up does not weaken dependency constraints.

**Why this priority**: The candidate set must not add version conflicts or override required versions.

**Independent Test**: Compare each excluded update with its dependent package constraints and confirm the stated conflict.

**Acceptance Scenarios**:

1. **Given** a candidate that conflicts with a required version, **When** the roll-up scope is reviewed, **Then** the candidate is excluded with the exact constraint recorded.
2. **Given** a candidate that has no unresolved constraint conflict, **When** its dependent checks pass, **Then** it remains eligible for the roll-up.

---

### User Story 3 - Validate the combined change (Priority: P2)

As a maintainer, I want the combined change checked before source pull requests are replaced so I can preserve working updates.

**Why this priority**: Validation must show whether the combined change works before overlapping source pull requests are closed.

**Independent Test**: Run the focused dependency and guardrail checks on the roll-up branch and inspect their results.

**Acceptance Scenarios**:

1. **Given** the combined branch, **When** the focused checks run, **Then** each check reports its result and no unresolved dependency conflict remains.
2. **Given** a failed check, **When** the change is reviewed, **Then** the affected update is repaired or filtered out before a roll-up pull request is proposed.

## Edge Cases

- If the dependency resolver cannot satisfy all included pins, exclude or repair the smallest conflicting update before continuing.
- If an exported requirements file differs from the lock file, regenerate the exports and verify both again.
- If a guardrail still expects the old workflow pin, update the guardrail in the same roll-up.
- If a source pull request contains changes outside the roll-up scope, preserve those changes and do not close that pull request.
- If project policy blocks automatic merging of a workflow change, leave the roll-up for manual merge after required checks pass.

## Requirements

### Functional Requirements

- **FR-001**: The roll-up MUST include Pylint 4.2.0 with Astroid `>=4.4.1,<=4.5`.
- **FR-002**: The roll-up MUST refresh the lock file and exported requirements so they agree with the included development-tool versions.
- **FR-003**: The roll-up MUST include the reusable workflow pin update and the guardrail change that validates that pin.
- **FR-004**: The roll-up MUST exclude packaging 26.4 while Kombu 5.7.0 requires packaging 26.3.
- **FR-005**: The roll-up MUST exclude the proposed python-dateutil 4.0.0 update to `mist-ops-platform/requirements.txt` because Celery 5.7.0 requires python-dateutil 2.9.0.post0. The existing root `requirements.txt` version MUST remain unchanged.
- **FR-006**: The roll-up MUST exclude mando 0.8.2 while Radon 6.0.1 requires mando below 0.8.
- **FR-007**: Each included update MUST pass its relevant dependency, lock-export, and guardrail checks before a pull request is proposed.
- **FR-008**: The roll-up MUST preserve the source changes before any overlapping source pull request is closed.
- **FR-009**: The roll-up MUST use one pull request for the compatible set and MUST NOT merge the source updates as separate changes.
- **FR-010**: Automatic merging MUST occur only after the branch is current with its target and all required checks pass. If project policy blocks automatic merging, the pull request MUST remain for manual merge.

## Success Criteria

### Measurable Outcomes

- **SC-001**: One proposed pull request contains every included compatible update and no excluded conflicting update.
- **SC-002**: Each included package version satisfies its declared compatibility requirements.
- **SC-003**: All project checks that apply to the included changes pass before the pull request is proposed.
- **SC-004**: Every excluded update has a recorded version constraint that explains why it is not included.
- **SC-005**: No source pull request is closed before its in-scope changes are present in the roll-up branch.

## Assumptions

- The known compatible set is Pylint 4.2.0 with Astroid `>=4.4.1,<=4.5`, plus the workflow pin and its guardrail update.
- The packaging, python-dateutil, and mando updates remain excluded unless their dependent package constraints change.
- Pull request #4208 is unrelated and is outside this roll-up.
- A source pull request remains open until its in-scope changes are preserved in the roll-up branch.
- The roll-up follows the repository's merge safeguards, including manual merge when automatic merging is not allowed.
