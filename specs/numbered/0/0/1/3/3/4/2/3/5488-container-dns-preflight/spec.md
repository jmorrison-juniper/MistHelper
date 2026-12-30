# Feature Specification: Container DNS Preflight Runs And Reports

**Feature Branch**: `jmorrison-juniper-dns-preflight-specification` (app-managed worktree branch)

**Spec Directory**: `specs/numbered/0/0/1/3/3/4/2/3/5488-container-dns-preflight`

**Issue**: [#5488](https://github.com/jmorrison-juniper/MistHelper/issues/5488), "Runtime: missing Python 3.13 executable in DNS preflight"

**Created**: 2026-12-22

**Status**: Draft

**Input**: User description: "Fix issue 5488. The container start script calls a Python 3.13 file that the image does not provide. The start script hides the error, so the DNS preflight never runs and its fallback repair never runs. Frame the work around the silent skip, not a confirmed resolver outage."

**Problem Summary**: The start script runs the DNS preflight with `/usr/local/bin/python3.13`. The image does not provide that file. The start script discards the error output and logs one generic line: "[DNS] WARNING: the name resolution preflight did not run." In the reported run, the preflight did not run. The fallback repair path therefore never started.

This specification fixes the silent skip. It does not assume a current resolver outage. An isolated diagnostic with the image interpreter printed "[DNS] The container resolves external names. No repair is needed." The earlier API name-resolution failure may have been transient.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - The DNS preflight runs with the image interpreter (Priority: P1)

An operator starts the container. The start script runs the DNS preflight with the Python interpreter that the image provides. The container log then holds one DNS result line from the preflight.

**Why this priority**: If the preflight does not run, no repair can run. The silent skip is the root defect.

**Independent Test**: Start the image on a network with no outbound DNS. Read the container log. It holds one DNS result line and no generic "did not run" line.

**Acceptance Scenarios**:

1. **Given** the image provides `/usr/local/bin/python3` and does not provide `python3.13`, **When** the start script runs, **Then** the DNS preflight runs with `/usr/local/bin/python3` and writes one DNS result line to the container log.
2. **Given** the probe host already resolves, **When** the DNS preflight runs, **Then** the result line reads "[DNS] The container resolves external names. No repair is needed."
3. **Given** the start script, **When** an automated check reads the DNS preflight command, **Then** the check finds no interpreter path that the image does not provide.
4. **Given** the start script, **When** an automated check reads the SNMP and metrics gateway lines, **Then** both lines still name `/usr/local/bin/python3`.

### User Story 2 - A failed run names its cause (Priority: P1)

An operator sees why the DNS preflight failed. The container log shows the exit status and the last non-empty line of the error output. The container still starts.

**Why this priority**: The generic line hides the cause. An operator cannot act on a hidden cause.

**Independent Test**: Run the DNS preflight command with an interpreter path that does not exist. Read the container log. It names the exit status and the missing path. The service still starts.

**Acceptance Scenarios**:

1. **Given** the DNS preflight command exits with an error, **When** the start script handles the error, **Then** the container log holds one line with the exit status and the last non-empty line of the error output, and the start continues.
2. **Given** the DNS preflight writes a warning, **When** the start script runs, **Then** the warning reaches the container log.
3. **Given** a resolver answers but the container resolver file refuses the write, **When** the repair ends, **Then** the result line says that the write was refused. It does not say that no resolver answered.

### User Story 3 - The fallback repair adds a working resolver (Priority: P2)

When the container cannot resolve the probe host, the DNS preflight tests each fallback resolver in order. It adds the first resolver that answers, and it keeps every existing resolver.

**Why this priority**: The repair removes a manual step during an outage. It helps only when the preflight runs.

**Independent Test**: Run the DNS preflight with a probe host that fails and a stub resolver that answers. Read the container resolver file. The stub resolver follows the existing entries.

**Acceptance Scenarios**:

1. **Given** the container resolver file holds only the Podman proxy, **When** the probe host fails and a fallback resolver answers, **Then** the file lists the Podman proxy first and the answering resolver second.
2. **Given** `DNS_FALLBACK_SERVERS` is empty, **When** the probe host fails, **Then** the preflight tests no resolver, even when a host resolver list exists, and the result line says that no candidate resolver exists.
3. **Given** a fallback address is loopback or already in the container resolver file, **When** the preflight builds its candidate list, **Then** that address is not tested.
4. **Given** a host resolver list exists and the fallback resolvers do not answer, **When** the probe host fails, **Then** the preflight tests the host resolver list after the fallback list.

### User Story 4 - An operator reproduces the result by hand (Priority: P3)

An operator runs one documented command in the image. The command prints the same DNS result line that the start script logs.

**Why this priority**: The defect report used a hand run to prove the failure. Operators need the same check after each change.

**Independent Test**: Run the documented command in the image. It prints one DNS result line and exits with status 0.

**Acceptance Scenarios**:

1. **Given** the documented command, **When** an operator runs it in the image, **Then** it prints one DNS result line and exits with status 0.
2. **Given** the operator guide, **When** an operator looks for DNS result lines, **Then** the guide lists each outcome and the setting `DNS_FALLBACK_SERVERS`.
3. **Given** the comments and documentation, **When** an automated check reads them, **Then** the check finds no claim of a host resolver mount that the shipped compose file does not provide.

### Edge Cases

- What happens when no host resolver list exists? The preflight uses only the fallback resolver list. The shipped compose file does not provide a host resolver list.
- What happens when every candidate resolver fails? The result line names every rejected address. The container still starts.
- What happens when the container resolver file is read-only? The result line says that the write was refused. The container still starts.
- What happens when every probe waits for its full timeout? The preflight finishes within the limit in SC-005. The container still starts.
- What happens when a future image removes the interpreter? The block text check fails at once. A manual image check (quickstart Q4) runs before each release, because no automated job runs it.
- What happens when `MIST_HOST` is empty? The probe host falls back to `api.mist.com`, as the current module does.
- What happens when `MIST_HOST` contains a scheme, a path, a port, a space, or non-ASCII text? The preflight reports `invalid_probe_host`, sends no DNS query, and changes no resolver file. The container still starts.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The start script MUST run the DNS preflight with an interpreter that the image provides.
- **FR-002**: The start script MUST NOT name an interpreter path that the image does not provide.
- **FR-003**: The container log MUST hold exactly one DNS result line for each start, whether the preflight succeeds or fails.
- **FR-004**: When the DNS preflight cannot run or exits with an error, the DNS result line MUST show the exit status and the last non-empty line of the error output.
- **FR-005**: The start script MUST NOT discard the error output of the DNS preflight.
- **FR-006**: Warnings from the DNS preflight MUST reach the container log.
- **FR-007**: The start script MUST start every service when the DNS preflight fails, times out, or writes no result.
- **FR-008**: The DNS preflight MUST report that no repair is needed only when the probe host resolves before any repair runs.
- **FR-009**: When the probe host does not resolve, the DNS preflight MUST test candidate resolvers in this order: the fallback resolver list, then the host resolver list when that list exists.
- **FR-010**: The DNS preflight MUST skip loopback addresses, addresses that the container resolver file already holds, and repeated addresses.
- **FR-011**: The DNS preflight MUST add only the first candidate that answers. It MUST keep every existing entry in the container resolver file.
- **FR-012**: When a candidate answers but the container resolver file refuses the write, the result line MUST say that the write was refused. It MUST NOT say that no resolver answered.
- **FR-013**: The fallback resolver list MUST come from `DNS_FALLBACK_SERVERS`. An empty value MUST turn the whole repair off, including the host resolver list.
- **FR-014**: Each DNS probe MUST wait at most 3 seconds for an answer.
- **FR-015**: Comments and documentation MUST NOT claim a host resolver list that the shipped compose file does not provide.
- **FR-016**: The operator documentation MUST list each DNS result line outcome, the setting `DNS_FALLBACK_SERVERS`, and the command that reproduces the result in the image.
- **FR-017**: The automated checks MUST fail for a start script that names an interpreter path the image does not provide. A failing sample MUST prove that the check can fail.
- **FR-018**: The change MUST NOT alter the interpreter lines of the metrics gateway or the SNMP service.
- **FR-019**: When `DNS_FALLBACK_SERVERS` is unset, the DNS preflight MUST use the default fallback resolver list of `1.1.1.1` and `8.8.8.8`.
- **FR-020**: When `MIST_HOST` is not a bare host name, the DNS preflight MUST send no DNS query and change no resolver file. It MUST report one result line that names the problem and does not echo the value.

### Key Entities *(include if feature involves data)*

- **DNS result line**: The one line that the start script writes to the container log. It states one outcome: already working, resolver added, write refused, no resolver answered, no candidate resolver, invalid probe host, or process did not finish.
- **Probe host**: The name that the preflight must resolve. The default is `api.mist.com`, and `MIST_HOST` sets another value. The value must be a bare host name (FR-020).
- **Fallback resolver list**: The comma-separated addresses in `DNS_FALLBACK_SERVERS`. The shipped default is `1.1.1.1,8.8.8.8`.
- **Container resolver file**: The resolver list that the container reads. The preflight adds an entry only after a candidate answers.
- **Host resolver list**: An optional host file that the container can read. The shipped compose file does not provide it.
- **Container log**: The lines that `log_container_event` writes to stderr and to `/app/data/ssh.log`.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In every verification start, the container log holds exactly one DNS result line from the preflight.
- **SC-002**: In every verification start, the container log holds no generic "did not run" line that lacks a cause.
- **SC-003**: The container service starts in 100% of verification runs where the preflight fails, times out, or writes no result.
- **SC-004**: In every run where the probe host fails and a fallback resolver answers, the probe host resolves after the repair.
- **SC-005**: In the worst-case run, with two fallback entries, one host resolver entry, and resolvers that drop UDP port 53, the preflight adds no more than 30 seconds to the start.
- **SC-006**: Every injected failure produces a DNS result line that meets FR-004.
- **SC-007**: The check defined in FR-017 fails on a sample that names a missing interpreter, and it passes on the corrected start script.
- **SC-008**: For each invalid `MIST_HOST` value in the tests, the preflight sends no DNS query and changes no resolver file.

## Assumptions

- The earlier name-resolution failure may have been transient. The isolated diagnostic printed "[DNS] The container resolves external names. No repair is needed." This specification does not assume a current resolver outage.
- The base image is `python:3.15-slim`, so the image provides `/usr/local/bin/python3` with Python 3.15.2. The image does not provide `python3.13`.
- The DNS preflight stays non-fatal, and the `|| true` guard stays. Caution: removing that guard stops the start script when the preflight fails.
- The start script runs as root before it starts services, so it can write the container resolver file.
- The shipped compose file sets `DNS_FALLBACK_SERVERS` to `1.1.1.1,8.8.8.8` by default. That default needs outbound DNS on UDP port 53. An operator on a blocked network sets another value.
- The shipped compose file does not provide a host resolver list. The host resolver list is absent by default.
- The DNS preflight sends DNS queries only. It sends no Mist REST request, so the Mist Cloud Transport section does not apply.
- The 30-second limit in SC-005 is a default. The plan must measure the worst case and confirm the limit.
- The branch name and the spec directory name are independent. This spec directory uses the managed numbered route.
- The start script belongs to the coordinated session for issue #5473. No implementation task edits `container/scripts/start.sh` until the parent sends the file handoff.

### Verified Facts From Source Reads

- `container/scripts/start.sh` line 112 runs `/usr/local/bin/python3.13` with stderr sent to `/dev/null`, followed by `|| true`.
- `container/scripts/start.sh` lines 113 to 117 log the generic line when the captured output is empty.
- `container/scripts/start.sh` line 103 says that compose mounts `/etc/resolv.conf.host`. No compose file in the repository mounts it.
- `container/scripts/start.sh` lines 284 and 336 run the SNMP service and the metrics gateway with `/usr/local/bin/python3`.
- `src/foundation/runtime/bootstrap/dns_preflight.py` `main()` prints one line to stdout. Its warnings go to stderr through `logging.basicConfig`.
- `src/foundation/runtime/bootstrap/dns_preflight.py` `repair()` records an address as rejected when the write fails. `describe()` then reports "no resolver answered" for that address.
- `src/foundation/runtime/bootstrap/dns_preflight.py` `candidates()` still uses the host resolver list when the fallback list is empty. The compose comment and the module docstring say that an empty value turns the repair off.
- `tests/unit/config/foundation/runtime/startup/bootstrap/preflight/test_dns_preflight.py` holds 34 test functions for the module. No test reads the DNS block of the start script.
- `documentation/container-deployment.md` does not describe `DNS_FALLBACK_SERVERS` or the DNS result lines.

### Scope Boundaries

- No change to the `DNS_FALLBACK_SERVERS` default in `compose.yml` unless the plan records a reason.
- Adding a host resolver mount to `compose.yml` requires a documented decision in the plan.
- No `python3.13` installation and no base image change.
- No change to the metrics gateway or SNMP interpreter lines.
- No repair of a live resolver outage.
- No edit to `container/scripts/start.sh` before the coordinated handoff.
