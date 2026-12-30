# Research: Container DNS Preflight Runs And Reports

**Spec**: [../spec.md](../spec.md) | **Issue**: [#5488](https://github.com/jmorrison-juniper/MistHelper/issues/5488)

The spec has no `[NEEDS CLARIFICATION]` marker. This file records the decisions that the plan needs. Each decision names its evidence.

## R1. Interpreter path in the start script

**Decision**: Use `/usr/local/bin/python3`. Store it in one variable named `DNS_PREFLIGHT_PYTHON`.

**Rationale**: The image is `python:3.15-slim` (`Dockerfile` line 22). That image provides `/usr/local/bin/python3`. The metrics gateway and the SNMP service already use this path (`container/scripts/start.sh` lines 284 and 336). One absolute path keeps all three lines consistent. It also avoids a lookup on `PATH`.

**Alternatives considered**:
- `python3` from `PATH`: rejected. The result depends on `PATH`, and the other lines do not use it.
- Install `python3.13` in the image: rejected. It changes the base image and the Python version policy. The spec excludes it.
- `command -v python3` at run time: rejected. It resolves differently from the other lines.

## R2. Capture of error output and exit status

**Decision**: Send stdout to the variable `DNS_PREFLIGHT_REPORT`. The variable holds one line. Send stderr to a temporary file from `mktemp`. Record the exit status with `|| DNS_PREFLIGHT_STATUS=$?`. If `mktemp` fails, use `/dev/null` as the error file. Never remove `/dev/null`.

**Rationale**: `set -e` stops the script when a command substitution fails. The `||` form keeps the script running (FR-007). Separate streams keep the result line clean (FR-003). A missing interpreter writes a shell error to stderr, and the temporary file captures that error (FR-004).

**Alternatives considered**:
- Merge stderr into stdout with `2>&1`: rejected. A traceback would mix with the result line.
- Keep `2>/dev/null`: rejected. It is the defect (FR-005).

## R3. Result line, detail line, and counting rule

**Decision**: Each start writes one result line. The result line starts with `[DNS] `. Each stderr line and the before-action line start with `[DNS] Detail: `. SC-001 counts only the lines that start with `[DNS] ` and do not start with `[DNS] Detail: `. The count must equal one.

**Rationale**: Principle VII requires a log line before each action. The detail prefix keeps that line out of the result count. The line stays in the log.

**Alternatives considered**: A separate log file for the details. Rejected, because FR-006 requires the warnings in the container log.

## R4. A refused write stops the walk

**Decision**: When a candidate answers and `add_nameserver` returns False, `repair()` stops. It stores the address in the new field `DnsRepairReport.refused`. The module logs the operating system reason as a warning. The start script logs that warning as a detail line.

**Rationale**: A refused write names the file, not the resolver. Every later candidate faces the same refusal. A walk that continues spends up to 3 seconds for each candidate (FR-014) and lengthens the start (SC-005). The report still names the resolver that answered, so FR-012 holds.

**Alternatives considered**: Continue the walk after a refusal. Rejected for the time cost above.

## R5. An empty list turns the whole repair off, and an unset variable uses the default

**Decision**:
- Variable unset: use `DEFAULT_FALLBACK_SERVERS = ("1.1.1.1", "8.8.8.8")`.
- Variable set and blank: the fallback resolver list is empty. No address comes from either list.
- Variable set to a list: the fallback resolver entries come first. The host resolver list comes second, when that file exists.

**Rationale**: Four sources state that an empty value turns the repair off. They are `compose.yml` line 135 and its comment (lines 133 and 134), the module docstring, `deploy/.env.example` (lines 387 to 389), and FR-013. The current code keeps the host resolver list active, and that contradicts all four sources. The default for an unset variable matches the Compose `${VAR-default}` rule (R6). A run inside Compose and a run outside Compose then behave the same.

**Behavior changes for review**:
1. A blank value now disables the host resolver list.
2. An unset value outside Compose now uses the public default.
3. The Quadlet unit `deploy/misthelper.container` reads `./.env` through `EnvironmentFile`. A blank `DNS_FALLBACK_SERVERS=` line there now disables the repair. An absent line now uses the default.

**Test impact**: The helper `_repair` in the preflight test file passes no fallback resolver list. After the change, host-list tests need a fallback resolver list. The plan sets the helper default to `(PODMAN_PROXY,)`. The container already holds that address, so the address adds no candidate. The expected host-only results stay the same.

**Alternatives considered**: Keep the current behavior and change only the documentation. Rejected. An operator who sets an empty value expects the repair to stop. Documentation alone would leave a repair running after the operator turned it off.

## R6. Compose default operator

**Decision**: Change `compose.yml` line 135 from `${DNS_FALLBACK_SERVERS:-1.1.1.1,8.8.8.8}` to `${DNS_FALLBACK_SERVERS-1.1.1.1,8.8.8.8}`.

**Rationale**: The Docker Compose interpolation reference states these rules. `${VAR:-default}` returns the default when `VAR` is unset or empty. `${VAR-default}` returns the default only when `VAR` is unset. With the current `:-` form, an operator who sets `DNS_FALLBACK_SERVERS=` gets the public default. The operator cannot turn the repair off. Source: Docker Docs, Set, use, and manage variables in a Compose file with interpolation, https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/

**Alternatives considered**: Keep `:-` and tell operators to use another value. Rejected. A placeholder value is not empty, so the documented setting would never work as written.

## R7. The host resolver list is not mounted by default

**Decision**: Do not add a mount of `/etc/resolv.conf.host` to `compose.yml`. Document the mount as an optional Linux-only operator override in `documentation/container-deployment.md`. Correct the start-script comment at line 103 through the #5473 handoff.

**Rationale**: The module docstring says the compose provider resolves the source path on the workstation. A default mount therefore fails on macOS and Windows. A repository search found no compose file that mounts the file. FR-015 forbids a claim that the shipped compose file does not support.

**Alternatives considered**: Add an always-on mount. Rejected for the platform failure above. Add a commented example to the compose file. Rejected for this change, because the documentation carries the example.

## R8. Fallback entries are IPv4 addresses

**Decision**: Parse each entry with `ipaddress.IPv4Address`. Drop an invalid entry and log a warning. Keep the order of the valid entries.

**Rationale**: `resolv.conf(5)` defines a `nameserver` value as an IPv4 or IPv6 address. The probe opens an IPv4 socket. A host name has never worked in the list. The write would add a line that the resolver cannot read. Principle III requires validation before use. Source: resolv.conf(5), https://man7.org/linux/man-pages/man5/resolv.conf.5.html

**Alternatives considered**: Accept host names and resolve them first. Rejected. The file write would still need an address, and the probe would need a second lookup.

## R9. Probe timing and the 30-second bound

**Decision**: Keep the per-probe timeout at 3 seconds (`PROBE_TIMEOUT_SECONDS`). Measure the worst case in the quickstart. Do not state a computed bound before the measurement.

**Rationale**: `resolv.conf(5)` gives defaults of 5 seconds for `timeout:n` and 2 for `attempts:n`. The same page states that one resolver call may not map to one timeout, and that no bound is guaranteed. The lookup in `resolves_now()` therefore has no fixed limit. SC-005 needs a measurement on a network that drops UDP port 53. If the measured worst case exceeds 30 seconds, the next step is a 2-second probe timeout. The change record must state that step.

**Alternatives considered**: Skip the lookup in `resolves_now()` and probe only. Rejected. The lookup is the only test of the real resolver path.

## R10. Test placement and the image check

**Decision**:
- Put the module tests in the existing file `tests/unit/config/foundation/runtime/startup/bootstrap/preflight/test_dns_preflight.py`. That folder has two children now. The change adds no file there.
- Put the static start-script checks and the subprocess shell checks in new classes in the same file.
- Add no file to `tests/guardrails/`. That folder has 79 direct children. A new file there adds a direct child to a noncompliant parent, which Principle I forbids.
- Run the image check by hand through the compose group (quickstart Q4).

**Rationale**: Principle I allows no new direct child in a noncompliant parent. The existing test file already covers the module.

## R11. Import side effects of the module

**Decision**: The module imports only the standard library. The repository search found no `print(` and no `sys.stdout` in the package `__init__` files of `src/foundation/runtime/bootstrap/`. Keep it that way. Any stray output would become the result line.

## R12. Deployment units

**Decision**: Change neither `deploy/misthelper.container` nor `deploy/misthelper.service`. The Quadlet unit reads `./.env` through `EnvironmentFile`. The R5 rules apply through that file.

**Rationale**: The module reads only the environment. The unit already passes the variable, so no unit change is needed.

## R13. Probe host rule

**Decision**: Accept `MIST_HOST` only as a bare host name. Accept ASCII letters, digits, and hyphens in dot-separated labels. Each label holds 1 to 63 characters and does not start or end with a hyphen. The whole name holds 253 characters or fewer. Any other value gives the outcome `invalid_probe_host`, with no DNS query and no change to the resolver file.

**Rationale**: Principle III requires validation of external input before use. A scheme or a path gives a wrong probe name, which reports a false "no resolver answered". A non-ASCII label raises an encoding error that `query` and `resolves_now` do not catch. The repository already rejects a scheme in the Mist host, for example in `tests/unit/scripts/netcool_runbook_smoke/test_netcool_smoke_command.py` line 350.

**Alternatives considered**: Probe the default host instead. Rejected, because it hides a wrong `MIST_HOST` and tests a network that the operator did not configure. The module logs the rule without echoing the value, so a pasted secret never reaches the log.

## R14. No broad exception handler

**Decision**: Do not add a catch-all handler in `main()`. Validate each environment value before any socket call, so that the code never raises for an invalid value.

**Rationale**: The guard `tests/guardrails/test_blind_exception_handler_ratchet.py` ratchets blind exception handlers, so a new `except Exception` breaks the guard. Validation at the boundary removes the only encoding error path.

## R15. Last error line and a final line without a newline

**Decision**: The `process_failed` line shows the last non-empty error line. The detail loop also reads a final line that has no newline.

**Rationale**: A Python traceback ends with the exception type and message, so the last line names the cause. The shell `read` command returns a failure on a final line without a newline, so the loop needs the extra test.

## R16. Write refused wording

**Decision**: The spec and the contract call the outcome "write refused". The code and the data keep the state name `refused`.

**Rationale**: One term names one concept (Simplified Technical English). The module refuses the write, and the result line says so.
