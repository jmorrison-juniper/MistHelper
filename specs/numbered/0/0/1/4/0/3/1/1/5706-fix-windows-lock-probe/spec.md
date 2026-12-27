# Feature Specification: Fix Windows Lock Probe in Firmware Policy Job Ownership

**Feature Branch**: `jmorrison-juniper-policy-job-lock-tests` (the dedicated worktree branch; this record creates no new branch)

**Created**: 2026-12-27

**Status**: Implemented. The pull request is pending.

**Input**: User description: "Fix the Windows native lock probe in firmware policy job ownership so contended locks wait or refuse cleanly instead of raising PermissionError (issue 5706)."

**Related records**: Issue #5706 is the defect. The end-to-end cases `test_conflicting_cloud_organization_writer_rejects_apply_without_writes[policy]` and `[restore]` failed on the baseline with the same defect. Issue #4917 is the Windows umbrella. Issue #5013 is a different PowerShell module-path failure in the same test module. Issue #5705 is a separate scale-test defect with its own owner. PR #4208 is the feature that exposed the defect. Commit 5edb557cf (PR #4228) introduced the probe.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Status polls wait for an active writer (Priority: P1)

An operator checks a firmware policy job while the owning worker saves a status change. On Windows, the status read waits until the writer releases the job lock, and then it returns the saved state. The operator sees no permission error.

**Why this priority**: The defect breaks status polling and relayed confirmation on Windows. The portal uses both for each firmware policy job.

**Independent Test**: Hold the transaction lock for one job record through one file handle. Start a second reader of the same record in another thread. Release the lock. The second reader acquires the lock after the release and raises no error.

**Acceptance Scenarios**:

1. **Given** a worker holds the transaction lock for a job record, **When** a second reader asks for that record, **Then** the reader waits and acquires the lock after the release.
2. **Given** no worker holds the transaction lock, **When** a reader asks for that record, **Then** the reader acquires the lock without delay.

---

### User Story 2 - A second settings writer receives the documented refusal (Priority: P1)

Two workers try to change settings for the same organization at the same time. The second worker stops before it inspects the organization writer lock record. It then reports that another settings writer is active.

**Why this priority**: The refusal blocks overlapping settings writes. A permission error hides the refusal and gives the operator no next step.

**Independent Test**: Hold the organization writer lock record through one file handle. Start a second writer for the same organization through a second handle, in the same process or in another process. The second writer raises the active-writer refusal and holds no lock afterward.

**Acceptance Scenarios**:

1. **Given** a live writer holds the lock for an organization, **When** a second writer requests the same organization, **Then** the second writer stops with the message "The selected organization has another active settings writer. Prepare again after it finishes."
2. **Given** the first writer has exited, **When** a new writer requests the same organization, **Then** the new writer acquires the lock and continues.
3. **Given** a writer requests two organizations and the second one is held, **When** the request stops, **Then** the organization writer lock record for the first organization is released.

---

### User Story 3 - Private access checks stay unchanged (Priority: P1)

The fix changes only the order of the lock step and the marker step. Each private access check and each backup check runs at the same point as before.

**Why this priority**: A weaker private access check would expose settings and backups. The issue forbids that change.

**Independent Test**: Run the existing private storage, backup, and policy job tests. They pass with no change to their expectations.

**Acceptance Scenarios**:

1. **Given** a lock record that another account can read, **When** a writer opens it, **Then** the private access check refuses it as before.

---

### Edge Cases

- What happens when a lock record is empty? The writer that holds the lock writes the marker byte. A reader that arrives first waits for that writer.
- What happens when a lock stays held longer than the native retry budget (10 attempts, one second apart)? The read stops with an operating-system error. No job state changes.
- What happens when a worker stops while it holds a lock? The operating system releases the lock. The next reader or writer proceeds.
- What happens on POSIX systems? The advisory lock behavior does not change.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: On Windows, a read of a job record MUST wait for another worker's transaction lock to release instead of failing.
- **FR-002**: A settings writer MUST try to take the organization writer lock record before it inspects that record.
- **FR-003**: A settings writer that finds an organization writer lock record held by another live writer MUST stop with the active-writer message.
- **FR-004**: A settings writer that stops MUST release every organization writer lock record that it already took. Acceptance scenario 3 of User Story 2 states the same rule.
- **FR-005**: An empty lock record MUST receive its marker byte only after the writer holds the lock.
- **FR-006**: The fix MUST keep every private access check, backup check, and file permission rule unchanged.
- **FR-007**: The POSIX lock behavior MUST remain unchanged.
- **FR-008**: Each regression test MUST fail on Windows before the fix and pass after it.

### Key Entities *(include if feature involves data)*

- **Job status record**: A private file for each firmware policy job. It holds the job identity, the owner digest, the state, and the public progress. Readers take the transaction lock before they read it.
- **Transaction lock record**: A private lock file beside each job status record. Readers and writers of the status record take this lock.
- **Organization writer lock record**: A private lock file for each cloud and organization pair. A settings writer takes it before it changes settings.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: On Windows, the two policy job tests that failed for issue 5706 pass in 20 consecutive runs of the policy job test module.
- **SC-002**: No permission error appears during status polls or settings writes in those runs.
- **SC-003**: A second writer for the same organization receives the active-writer refusal in 100 percent of attempts while the first writer holds the lock.
- **SC-004**: The private storage and backup tests report the same results before and after the change.
- **SC-005**: Each new regression test fails on Windows before the fix and passes after it.
- **SC-006**: The two conflicting-writer end-to-end cases for the policy and restore flows pass on Windows.

## Assumptions

- Windows blocks access to a locked byte through any other file handle, including a handle in the same process. A primitive check on 2026-12-27 confirmed this on the development workstation.
- The native retry budget is 10 attempts, one second apart. A hold that lasts longer is outside this fix.
- Only the order of the lock step and the marker step changes. No message, timeout, or retry count changes.
- Another worker owns `src/operations/execution/firmware_policy/recovery/` and `tests/integration/firmware_policy/`. This change does not edit either path.
