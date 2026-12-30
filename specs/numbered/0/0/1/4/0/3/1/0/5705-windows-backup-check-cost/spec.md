# Feature Specification: Windows Restore Verification Cost

**Feature Branch**: `jmorrison-juniper-windows-scale-test-timeout`

**Created**: 2026-12-27

**Status**: Draft

**Issue**: [#5705](https://github.com/jmorrison-juniper/MistHelper/issues/5705)

**Input**: Reduce the Windows cost of the 4,001-site restore test without weakening any check.

## Measured Evidence

Values come from the Windows host of this worktree. Details are in `design/evidence.md`.

- The uninstrumented run passed with exit code 0. The test call took 282.15 seconds. The issue limit is 120 seconds.
- The profiled run took 309.06 seconds in the test call.
- Windows ACL reads cost 86.4 seconds in the profile, over 32,064 calls.
- Windows handle identity reads cost 21.6 seconds in the profile, over 16,026 calls.
- The profile shows 304,615 `LoadLibrary` calls from repeated `ctypes.WinDLL` construction.
- Each restored target checks the source bundle before and after its settings read.
- Digest work runs 22 times over more than 480 MB of canonical JSON. It costs 90.8 seconds in the profile.

## Scope Boundary

- Every ACL, owner, reparse-point, no-follow, change-time, and checksum check stays in place.
- The 4,001-site scale and the 121,856-character payload stay unchanged.
- The global pytest timeout stays unchanged.
- ACL results are not shared between writes. A reused security result can hide a later access change.

## User Scenarios & Testing

### User Story 1 - Load Windows libraries once (Priority: P1)

The backup checks use one kernel32 object and one advapi32 object for each process.

**Why this priority**: Repeated library construction is the largest avoidable Windows cost in the profile.

**Independent Test**: A cross-platform test simulates the Windows branch and counts library constructions.

**Acceptance Scenarios**:

1. **Given** no Windows library is loaded, **When** the backup checks request libraries ten times, **Then** the process constructs kernel32 once and advapi32 once.
2. **Given** the platform is not Windows, **When** the backup checks request a Windows library, **Then** the call raises a policy error and constructs nothing.

### User Story 2 - Check the source once before each write (Priority: P1)

Each restored target runs one source freshness check after its settings read and before its write.

**Why this priority**: The earlier check before the settings read repeats the same verification and protects no write.

**Independent Test**: A cross-platform test counts verifications around each restored target.

**Acceptance Scenarios**:

1. **Given** a restored target, **When** the restore writes it, **Then** the restore makes four backup verifications and two handle identity reads for that target.
2. **Given** the source bundle changes during the settings read, **When** the restore reaches that target, **Then** the restore stops before that target writes.

### User Story 3 - Keep digest bytes identical (Priority: P2)

The checksum encodes each record with one encoder call. The bytes stay identical to the former method.

**Why this priority**: Digest work is the largest shared cost after the Windows checks. Identical bytes keep every existing private backup valid.

**Independent Test**: A test compares the new digest with the former chunked method for representative records.

**Acceptance Scenarios**:

1. **Given** records with nested values, Unicode text, floats, booleans, and integers, **When** both methods run, **Then** the two hex digests match.
2. **Given** a record with a 121,856-character value, **When** both methods run, **Then** the two hex digests match.

### User Story 4 - Document a test budget only when needed (Priority: P3)

If the optimized scale test still exceeds 120 seconds, it receives a test-specific budget with its measured duration and reason.

**Independent Test**: The test docstring names the optimized measurement and the reason for the budget.

## Requirements

- **FR-001**: The Windows backup checks MUST load kernel32 and advapi32 once per process.
- **FR-002**: The Windows backup checks MUST keep the owner, current-account, null-DACL, rule, reparse-point, and no-follow decisions.
- **FR-003**: Each restored target MUST run the source freshness check after its settings read and before its write.
- **FR-004**: Each restored target MUST run the recovery proof check before its write.
- **FR-005**: The restore MUST NOT run the source freshness check before a settings read.
- **FR-006**: A source change during a settings read MUST stop the restore before that target writes.
- **FR-007**: The checksum MUST keep the canonical JSON bytes of the former method.
- **FR-008**: Regression tests MUST count calls. They MUST NOT use a wall-clock threshold.
- **FR-009**: The global pytest timeout MUST NOT change.
- **FR-010**: A test-specific budget MUST name its measured duration and its reason.

## Key Entities

- **Source bundle**: The saved settings file that the restore reads. Its handle identity is checked before each write.
- **Recovery proof**: The verified snapshot of the settings before the restore. Its handle identity is checked before each write.
- **Windows library pair**: The process-wide kernel32 and advapi32 objects with their configured argument types.

## Success Criteria

- **SC-001**: The regression tests in this specification pass on the Windows host and on the Linux test platform.
- **SC-002**: The scale test duration is recorded before each change and after each change.
- **SC-003**: No check named in FR-002 through FR-005 is removed or weakened.

## Assumptions

- The Windows file system behaves the same way between runs on the same host.
- A test-specific budget applies only to the 4,001-site integration test.
