# Feature Specification: Data Folder Access for the Service and SSH Accounts

**Feature Branch**: `jmorrison-juniper-fix-5473-metrics-gateway-log-permissions`

**Created**: 2026-12-22

**Status**: Draft

**Input**: User description: "Fix issue 5473: keep the container data folder writable by the service account and the configured SSH account after a custom SSH username starts."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Services start with a custom SSH account (Priority: P1)

An operator sets a custom SSH username for the container. The container starts from an empty data folder. The web portal, the upgrade capture portal, and the metrics gateway start and keep running. Each service writes its own log file in the data folder.

**Why this priority**: The container stops with status 1 when the metrics gateway cannot open its log file. No portal is available until the operator repairs the container. This failure blocks every operator who sets a custom SSH username.

**Independent Test**: Start the container from an empty data folder with a custom SSH username and no network. Wait 60 seconds. Confirm that the container still runs, that every service log exists in the data folder, and that the container log holds no permission error.

**Acceptance Scenarios**:

1. **Given** an empty data folder and a custom SSH username, **When** the container starts, **Then** the metrics gateway writes its log file and keeps running.
2. **Given** the same start, **When** the container starts, **Then** the web portal and the upgrade capture portal keep running and write their access and error logs.
3. **Given** a running container, **When** an operator opens an SSH session with the custom account, **Then** the session writes its session log and creates export files in the data folder.

---

### User Story 2 - Both accounts share the data folder without wider access (Priority: P2)

The service account and the configured SSH account can both create and change files in the data folder. The fix grants that access through one shared group. No other account and no other user gains write access.

**Why this priority**: A repair that makes the folder writable for every user would fix the failure and create a security risk. The operator needs a narrow repair that a security review accepts.

**Independent Test**: Start the container with a custom SSH username. List the owner, the group, and the permissions of the data folder and of the log files. Confirm that the shared group owns the access and that no permission grants write access to other users.

**Acceptance Scenarios**:

1. **Given** a started container with a custom SSH username, **When** an operator inspects the data folder, **Then** the shared group has write access, new entries inherit the shared group, and other users have no write access.
2. **Given** a log file that the service account created, **When** the SSH account appends a line to it, **Then** the append succeeds.
3. **Given** a file that the SSH account created, **When** the service account appends a line to it, **Then** the append succeeds.

---

### User Story 3 - The default account and existing data stay stable (Priority: P3)

When the operator keeps the default account, the startup gives the data folder owner to the service account and gives the owner write access. It changes no group, no other permission, and no entry below the data folder. When a data folder remains from an earlier failed start, the next start restores shared access and keeps every existing file.

**Why this priority**: Most deployments use the default account. An operator who recovers from the failed start must not lose data.

**Independent Test**: Start the container with the default account and compare the data folder before and after the start. Start the container again with a data folder left by an earlier failed start. Confirm that the services run and that each existing file keeps its content.

**Acceptance Scenarios**:

1. **Given** the default account, **When** the container starts, **Then** the data folder owner is the service account, the owner can write the folder, and no group, other permission, or entry below the folder changes.
2. **Given** a data folder left by an earlier failed start, **When** the container starts again, **Then** the services run and each existing file keeps its content.

### Edge Cases

- What happens when the configured SSH account name is not valid? The startup refuses the name, reports the cause without printing the name, and continues. The shared access is not applied.
- What happens when the data folder does not accept an owner or permission change, such as a host share on Windows or macOS? The startup names the failed step in the container log and continues. The operator then checks the host share.
- What happens to the per-host log folder? It stays with the configured SSH account, and its owner-only policy stays in force.
- What happens to a log file that an earlier failed start created? The startup shares that file with the shared group and keeps its content.
- What happens when the data folder belongs to another user and the default account is configured? The startup gives the owner to the service account. Each entry below the folder keeps its owner and mode.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The container MUST keep the web portal, the upgrade capture portal, and the metrics gateway running when an operator sets a custom SSH account and starts from an empty data folder.
- **FR-002**: The startup MUST NOT change the owner of the data folder to the configured SSH account.
- **FR-003**: The service account MUST be able to create files and folders in the data folder.
- **FR-004**: The configured SSH account MUST be able to create files and folders in the data folder and append to the shared log files.
- **FR-005**: Each file that sits directly in the data folder MUST belong to the shared group and MUST be writable by that group. Each new file and folder in the data folder MUST inherit the shared group, so that both accounts keep access to it. The portal access and error logs are the only exception. Only the service account writes them, so they keep the service account group.
- **FR-006**: The fix MUST grant access through the shared group only. The fix MUST NOT grant write access to every user or to any other account.
- **FR-007**: The startup MUST NOT walk the whole data folder recursively.
- **FR-008**: The per-host log folder MUST stay with the configured SSH account and keep its owner-only policy.
- **FR-009**: When the configured SSH account is the default account, the startup MUST set the data folder owner to the service account and MUST give the owner write access. It MUST NOT change the group, the other permission bits, or any entry below the data folder.
- **FR-010**: When a share step fails, the container log MUST name the failed step, and the container MUST continue to start.
- **FR-011**: The share report MUST NOT print the configured SSH account name. The startup MUST check the name before any account or permission command uses it.
- **FR-012**: The startup MUST create the shared group with a fixed numeric identifier, and MUST add the service account and the configured SSH account to that group. The change MUST NOT alter the pinned build files, because an existing guard pins their bytes.
- **FR-013**: The automated checks for this fix MUST fail on the previous startup behavior and MUST pass on the repaired behavior.
- **FR-014**: The operator guide MUST describe the shared group and state that the service account keeps ownership of the data folder.

### Key Entities

- **Service account**: The account that runs the web portal, the upgrade capture portal, and the metrics gateway. It has a fixed numeric identifier and owns the data folder.
- **Configured SSH account**: The account that the operator names for SSH access. The startup creates it when it does not exist. It can be the same account as the service account.
- **Shared group**: The group that both accounts join. It has a fixed numeric identifier and grants write access to the data folder.
- **Data folder**: The folder that holds product output, logs, and the product database.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In 10 consecutive fresh starts with a custom SSH account and an empty data folder, all services still run 60 seconds after startup.
- **SC-002**: In 10 consecutive fresh starts with a custom SSH account, every service log file named in the startup report exists after the first minute.
- **SC-003**: A file that either account creates accepts an append from the other account in every check.
- **SC-004**: After a start with the default account, the data folder owner is the service account in every check, the owner can write the folder, and no entry below the folder changes.
- **SC-005**: No entry in the data folder grants write access to a user outside the two accounts.
- **SC-006**: The automated checks for this fix fail on the previous behavior and pass on the repaired behavior.

## Assumptions

- The web portal, the upgrade capture portal, and the metrics gateway run under the service account only, as the current startup sequence does.
- The per-host log folder is written only by SSH sessions. Its owner-only policy stays in place, so the configured SSH account keeps owning it.
- On Windows and macOS, the data folder is a host share that accepts writes by each container account. Where the share rejects an owner or permission change, the startup reports the failed step and continues.
- The shared group uses one fixed numeric identifier that no other account in the image uses.
- A subfolder that an earlier start created keeps its owner and mode. A new subfolder inherits the shared group.
- The default deployment needs no manual ownership command from the operator.
- Cross-account sharing of per-host logs and of private firmware-policy folders is out of scope. Those folders keep their owner-only policies.
- Startup lines that existed before this fix still print the configured account name. The sharing block never prints it. Issue #5494 records the owner decision about those older lines, and this fix does not change them.
