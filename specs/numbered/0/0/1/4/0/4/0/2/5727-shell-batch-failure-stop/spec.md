# Feature Specification: Stop Shell Batch Polling After Child Failure

**Feature Branch**: `jmorrison-juniper-issue-5727-shell-polling` (the issue branch of this worktree)

**Issue**: [#5727](https://github.com/jmorrison-juniper/MistHelper/issues/5727)

**Created**: 2026-12-27

**Status**: Draft

**Input**: User description: "Stop a shell batch target from polling terminal history after its child runner fails (issue 5727), and release its worker thread and shared transport permit promptly"

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Refused shell target stops promptly (Priority: P1)

An operator starts a batch shell request on several devices. One device refuses the shell connection with an HTTP 503 response. The batch must record that device as failed, stop reading its terminal output, and finish without waiting for the 30-second initial output deadline. The shared connection slot used by that device must become free for other work.

**Why this priority**: The defect holds a connection slot and a worker thread for up to 30 seconds after the failure is already known. Other sessions wait for that slot. The batch also stays in a running state after its result is known.

**Independent Test**: Start a batch shell request whose loopback device refuses the handshake with status 503. Wait for the batch to reach its final state. Confirm that the final state arrives within 5 seconds and that a probe acquisition of the one-slot transport pool succeeds.

**Acceptance Scenarios**:

1. **Given** one shell batch target whose connection is refused with HTTP 503, **When** the batch runs, **Then** the target is recorded as failed and the batch reaches its final failed state within 5 seconds.
2. **Given** the same refused target, **When** the target records its failure, **Then** its transport slot is released before the batch finishes.
3. **Given** a shell batch target whose device closes the shell after output but before its command list completes, **When** the child runner ends, **Then** the batch stops reading that target within 5 seconds. The first terminal outcome stays unchanged. Changing that outcome is out of scope and is tracked as a follow-up (tasks.md, T030).

---

### User Story 2 - Successful shell targets keep their results (Priority: P2)

A batch shell target that opens, shows a prompt, runs each approved command, and returns to the prompt records a completed outcome. Its saved output, output order, and stop behavior must stay the same after the fix.

**Why this priority**: The change touches the shared outcome path. A regression there changes results that operators use for every successful batch run.

**Independent Test**: Run the existing batch shell and hardware batch tests in the sessions test module. Each test must pass with no changed expectation.

**Acceptance Scenarios**:

1. **Given** a shell batch target that completes its command list, **When** the target records its outcome, **Then** the outcome is completed and its saved output is unchanged.
2. **Given** an operator stop request during a shell batch, **When** the stop reaches an active target, **Then** the target records a stopped outcome and the batch finishes.

---

### Edge Cases

- A target fails before its first output. The poller stops at its next read interval. The target has no prompt and records one failure.
- A target fails while a command runs. The command poller stops at its next read interval and sends no later command.
- A target finishes after its outcome already exists. The first recorded outcome stays final.
- Output storage fails after a target records a failure. No second outcome appears.
- An operator stop arrives during polling. The stopped outcome wins when the stop request comes first.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: When a shell batch target records its final outcome, the system MUST stop reading that target's terminal output within one read interval of 0.1 seconds.
- **FR-002**: When a shell batch target records its final outcome, the system MUST release that target's transport slot before the batch scheduler finishes.
- **FR-003**: The system MUST keep the first recorded outcome for each target.
- **FR-004**: The system MUST NOT change the completed, failed, or stopped values for a target that reaches those states without a child failure.
- **FR-005**: The system MUST keep the 30-second initial output deadline and the 30-second command deadline for a target that stays connected and silent.
- **FR-006**: The system MUST keep the existing stop, cancellation, secret redaction, and artifact write behavior.

### Mist Cloud Transport Requirements *(include if feature uses Mist Cloud)*

- This feature changes no Mist REST method and no WebSocket path. The existing shell trigger and the existing WebSocket open path stay unchanged.
- The regression test uses the loopback fake Mist cloud and the fake Mist API session. The test makes no live request and uses no credential.

### Key Entities *(include if feature involves data)*

- **Shell batch target**: One device target of a batch shell request. It owns one terminal history and one final outcome.
- **Terminal history**: The bounded output record of one shell batch target. It closes when the target records its final outcome.
- **Transport slot**: One connection slot shared by single sessions and batch targets. The code calls it a transport permit. A running target holds one slot.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A refused shell batch target reaches the batch final state within 5 seconds. The current behavior holds for up to 30 seconds.
- **SC-002**: The transport slot of a refused shell batch target is free within 5 seconds of the failure.
- **SC-003**: The regression test for the refused target fails before the change and passes after the change.
- **SC-004**: All existing batch shell and hardware batch tests in `tests/unit/websocket_streams/live/sessions/test_ws_session_manager.py` and `tests/unit/websocket_streams/web/test_hardware_native_acceptance.py` pass with no changed expectation.
- **SC-005**: The tests that prove SC-001 through SC-003 make no live Mist request and use no production credential.

## Assumptions

- The 30-second initial output deadline and the 30-second command deadline stay in place for a device that remains connected and silent.
- The "read interval" is the 0.1-second bounded wait that the batch poller uses on the terminal history.
- A refused connection reaches the batch through the existing terminal open failure mapping.
- Issue #5714 (root logger level) and issue #5705 (firmware policy scale test) are out of scope. This change does not edit their files.
- Pull request #4208 is the validation context. The three Windows failures that pull request #5256 owns are out of scope.
- This worktree keeps its issue branch. The Spec Kit branch hook is not run, so no new branch is created.
