# Feature Specification: Hold a Quality-Gate Issue Open

**Feature Branch**: `feat/5022-gate-issue-hold-label`

**Created**: 2026-12-07

**Status**: Draft

**Input**: User description: "Keep an open quality-gate issue open when it has a hold label. The shared gate-issue workflow in misthelper-devtools skips closing any issue that carries the hold label, on main runs and pull request runs. Pin MistHelper to the new devtools release. MistHelper issue 5015 is the first use."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Keep a held gate issue open (Priority: P1)

A maintainer adds the hold label to an open quality-gate issue. A later passing gate run does not close that issue. The maintainer closes the issue after review.

**Why this priority**: The owner decides when a held issue closes. The current rule closes the issue without a decision, so the owner loses control of the review.

**Independent Test**: Add the hold label to one open gate issue whose named pull request is merged. Run the gate with a passing result on the default branch. The issue stays open, and the run log names the hold label.

**Acceptance Scenarios**:

1. **Given** an open gate issue with the hold label, **When** the gate passes on the default branch, **Then** the issue stays open.
2. **Given** an open gate issue with the hold label, **When** the gate passes on a pull request run that names the issue, **Then** the issue stays open.

---

### User Story 2 - Keep the close rule for unheld issues (Priority: P1)

An open gate issue without the hold label closes as it does today.

**Why this priority**: The hold changes only issues that carry the label. Other issues keep the cleanup that the sync performs now.

**Independent Test**: Use one open gate issue without the hold label whose named pull request is merged. Run the gate with a passing result on the default branch. The issue closes with the same comment as today.

**Acceptance Scenarios**:

1. **Given** an open gate issue without the hold label and a merged pull request in its title, **When** the gate passes on the default branch, **Then** the issue closes.
2. **Given** an open gate issue without the hold label and an open pull request in its title, **When** the gate passes on the default branch, **Then** the issue stays open.

---

### User Story 3 - Keep the open-issue rule for failing gates (Priority: P2)

A gate fails on the default branch while a held issue for that gate is open. The sync does not open another issue for that gate.

**Why this priority**: A duplicate issue adds review work. The owner must then close two issues for one gate.

**Independent Test**: Hold one open gate issue for a gate that failed on the default branch. Run that gate with a failing result on the default branch. The number of open issues for that gate does not change.

**Acceptance Scenarios**:

1. **Given** a held open gate issue for a gate that failed on the default branch, **When** the same gate fails again on the default branch, **Then** no new issue opens for that gate.

---

### Edge Cases

- What happens when the repository has no issue with the hold label? The sync applies the current close rule to every issue.
- What happens when a person closes a held issue? The sync does nothing. The issue stays closed.
- What happens when the owner removes the hold label from an open issue? The next passing run applies the current close rule to that issue.
- What happens when a repository keeps an earlier release? That repository keeps its current behavior until it changes its pin.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The gate-issue sync MUST keep open each issue that carries the hold label, on every run that would close it.
- **FR-002**: Each repository MUST be able to set the hold label name. The default name MUST be `hold`.
- **FR-003**: The gate-issue sync MUST apply the current close rule to each issue that does not carry the hold label.
- **FR-004**: The gate-issue sync MUST keep the current rule for opening a new issue. A held issue MUST NOT change that rule.
- **FR-005**: The gate-issue sync MUST write a log line for each issue that it keeps open because of the hold label.
- **FR-006**: MistHelper MUST use the new release for its gate-issue workflow. Other repositories MUST keep their current release until their owners choose to upgrade.
- **FR-007**: The new release MUST include an upgrade section that names the hold label and its default name.
- **FR-008**: MistHelper MUST have a label named `hold` before its pin changes.

### Key Entities *(include if feature involves data)*

- **Gate issue** (also called a quality-gate issue): An issue that the gate-issue sync opens for a failed gate. Its title names the gate. A pull request run adds the number of that pull request to the title. In this record, *gate issue* and *quality-gate issue* name the same type. The git tag is written `v0.6.6`. In prose, the version is written as release 0.6.6.
- **Hold label**: A label that a maintainer adds to a gate issue. The label keeps the issue open. A maintainer closes the issue after review.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In every test run, each issue with the hold label stays open after a passing gate run.
- **SC-002**: In every test run, each issue without the hold label closes under the current close rule.
- **SC-003**: After the MistHelper pin change merges, issue 5015 stays open through the next passing run on the default branch. The pull request body must not put a closing keyword before `#5015`. See T045.
- **SC-004**: Before any repository uses the new release, the change passes the shared workflow self-test.

## Assumptions

- The default hold label name `hold` is acceptable to the owner. The owner can set another name later.
- The gate-issue sync runs on default-branch runs and pull request runs, as it does today.
- Only MistHelper moves to the new release in this change. Other repositories keep their current pins.
- The owner closes each held issue by hand after review.
- The next release is `v0.6.6`, the patch release after `v0.6.5`.
- Out of scope: the close rule for unheld issues, and the other shared workflows.
