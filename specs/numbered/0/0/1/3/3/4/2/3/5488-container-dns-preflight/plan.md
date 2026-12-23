# Implementation Plan: Container DNS Preflight Runs And Reports

**Branch**: `jmorrison-juniper-dns-preflight-specification` | **Date**: 2026-12-22 | **Spec**: [spec.md](spec.md)

**Issue**: [#5488](https://github.com/jmorrison-juniper/MistHelper/issues/5488)

**Input**: Numeric specification at `specs/numbered/0/0/1/3/3/4/2/3/5488-container-dns-preflight/spec.md`.

Keep `spec.md`, `plan.md`, and `tasks.md` at the feature root. Place research, data model, quickstart, contracts, and checklists under `design/`.

## Summary

The container DNS preflight does not run in the reported build. The start script calls `/usr/local/bin/python3.13`, and the image does not provide that file. The start script discards the error output and logs one generic line. This plan makes the preflight run and report. It also fixes three defects that the research found:

1. The start script runs the module with `/usr/local/bin/python3`. It keeps the exit status and the error output. It logs one result line and the detail lines.
2. The module reports a refused write as a write refusal. It no longer reports that no resolver answered.
3. An empty `DNS_FALLBACK_SERVERS` turns the whole repair off. Compose passes the empty value through, because the default changes to the `${DNS_FALLBACK_SERVERS-...}` form.
4. A `MIST_HOST` that is not a bare host name gives one `invalid_probe_host` line, and it sends no DNS query (FR-020).

The start-script change waits for the file handoff from the coordinated #5473 session. No implementation starts before that handoff.

## Technical Context

**Language/Version**: Python 3.15 (`pyproject.toml`). POSIX shell in `container/scripts/start.sh` with `set -e` and `set -o pipefail`. Base image `python:3.15-slim` (`Dockerfile` line 22).

**Primary Dependencies**: Standard library only. `dns_preflight.py` uses `socket`, `struct`, `ipaddress`, `logging`, `dataclasses`, and `pathlib`. Compose interpolation in `compose.yml`. No new package.

**Storage**: The container resolver file `/etc/resolv.conf`, which the module only appends to. The container log `/app/data/ssh.log`, written through `log_container_event`. That helper also writes to stderr.

**Testing**: pytest. The module tests, the static checks, and the subprocess checks share one file, `tests/unit/config/foundation/runtime/startup/bootstrap/preflight/test_dns_preflight.py`. The image and compose checks are manual, and quickstart describes them.

**Target Platform**: A Linux container for the runtime. Windows 11 and macOS for the development tests. No test touches a real resolver or a real `/etc/resolv.conf`.

**Project Type**: A Python package with container scripts.

**Performance Goals**: Each DNS probe waits at most 3 seconds (FR-014). The worst-case added start time stays at or below 30 seconds (SC-005). Quickstart Q8 measures the value, because `resolv.conf(5)` does not guarantee one timeout for each call.

**Constraints**: The DNS block never stops the start (FR-007). Log output is ASCII only (Principle V). The metrics and SNMP interpreter lines do not change (FR-018). The DNS block never removes `/dev/null`.

**Scale/Scope**: Seven files change: `container/scripts/start.sh`, `src/foundation/runtime/bootstrap/dns_preflight.py`, `compose.yml`, the preflight test file, `documentation/container-deployment.md`, `README.md` (one sentence), and one changelog fragment.

## Constitution Check

*GATE: Passed before Phase 0 research. Re-checked after Phase 1 design. Results are below.*

| Principle or rule | Result | Evidence and action |
| - | - | - |
| I. Five-item rule, folders | PASS with recorded debt | `changelog.d/` holds 349 direct children, which is noncompliant. The fragment is one unique process record, which the principle allows. The separate remediation action is in Complexity Tracking. `tests/guardrails/` holds 79 children, so no file goes there. `src/foundation/runtime/bootstrap/` holds 5 children, so no file goes there. `container/scripts/` holds 4 children, so no file goes there. |
| I. Function limits | GATE for implementation | `repair()` and `describe()` change. Each function keeps five parameters or fewer, five logical blocks or fewer, and 25 lines or fewer. A helper takes the refused branch if a limit requires it. Radon and pylint check the limits in the gates (task T027). |
| II. Class-based architecture | PASS | The changes stay in `ContainerDnsRepair` and `DnsRepairReport`. No wrapper function is added. |
| III. Safety first | PASS | Each fallback entry is validated as an IPv4 address before use (research R8). `MIST_HOST` is validated as a bare host name before any socket call (research R13). No prompt is added. No secret is logged. |
| IV. Full deployment pipeline | PLANNED | The pipeline runs during implementation (task T034), not in this step. Commit subject: `fix(container): run the DNS preflight with the image Python`. |
| V. Observability and logging | PASS | Log text is ASCII. Detail lines use the info and warning levels. No new module or service is added, so structured logging is not required. Task T015 asserts ASCII output for each outcome. |
| VI. Inline comments | GATE for implementation | Each changed executable line gets an inline comment on the same line. The contract names the lines of the block. Task T028 reviews it. |
| VII. Action logging | GATE for implementation | The start-script block logs before and after the preflight action (contract `start-script-dns-block.md`). The module logs before each write and after each probe. Task T028 reviews it. |
| Python 3.15 | PASS | Standard library only. |
| mistapi | NOT APPLICABLE | The preflight sends DNS queries only. It sends no Mist REST request. |
| Podman | PASS | Documentation uses Podman. Each test container joins the compose group and carries the name `misthelper-tmp-issue5488-<slug>`. |
| Data directory | PASS | `ssh.log` stays under `/app/data`. No product output moves. |
| Container security | PASS | The preflight runs as root before the service user starts. It writes only `/etc/resolv.conf`. No file permission changes. |
| Documentation and changelog | PLANNED | `documentation/container-deployment.md` gets a DNS section. `README.md` gets one sentence. The fragment is `changelog.d/issue-5488-container-dns-preflight.md`. |
| Menu operations | NOT APPLICABLE | No menu operation changes. |
| Complexity-driven escalation | PASS | The change touches seven files and two components, so the spec is required. |
| Specs records | PASS | The record uses the managed numbered route. No new direct child appears under `specs/`. |

**Post-design re-check**: The same results hold after Phase 1. The data model adds no direct child. The contracts folder holds three files, and the design folder holds five children.

## Phase 0: Research

The decisions R1 to R16 are in [design/research.md](design/research.md). No `NEEDS CLARIFICATION` marker remains.

## Phase 1: Design

- [design/data-model.md](design/data-model.md): the report, fallback list, probe host, resolver file, and result line entities, with their constraints.
- [design/contracts/dns-result-line.md](design/contracts/dns-result-line.md): the lines that operators read in the container log.
- [design/contracts/dns-fallback-setting.md](design/contracts/dns-fallback-setting.md): the rules for `DNS_FALLBACK_SERVERS`.
- [design/contracts/start-script-dns-block.md](design/contracts/start-script-dns-block.md): the start-script block for the #5473 handoff.
- [design/quickstart.md](design/quickstart.md): the runnable checks.

## Project Structure

### Documentation (this feature)

```text
specs/numbered/0/0/1/3/3/4/2/3/5488-container-dns-preflight/
  spec.md
  plan.md
  tasks.md
  design/
    research.md
    data-model.md
    quickstart.md
    contracts/
      dns-result-line.md
      dns-fallback-setting.md
      start-script-dns-block.md
    checklists/
      requirements.md
```

The feature root holds three files and one folder, which is within five children. The `design/` folder holds five children.

### Source Code (repository root)

```text
container/scripts/start.sh                                                              DNS block, blocked until the #5473 handoff
compose.yml                                                                             DNS_FALLBACK_SERVERS default operator
src/foundation/runtime/bootstrap/dns_preflight.py                                       report, fallback list, candidates, refusal
tests/unit/config/foundation/runtime/startup/bootstrap/preflight/test_dns_preflight.py  unit, static, and subprocess checks
documentation/container-deployment.md                                                   new DNS section
README.md                                                                               one sentence that links to the DNS section
changelog.d/issue-5488-container-dns-preflight.md                                       release note
```

**Structure Decision**: Extend the existing preflight module and its test file. Add no new source file, test file, or script.

## Complexity Tracking

| Violation | Why needed | Simpler alternative rejected because |
| - | - | - |
| `changelog.d/` holds 349 children, and this change adds one | The repository requires one unique fragment for each user-visible change | Editing `CHANGELOG.md` on a feature branch conflicts on every rebase, as `changelog.d/README.md` states |

Separate remediation action: track a new issue for the child count of `changelog.d/`. The issue is owned by the release coordinator. It is not part of this feature. It is filed under task T035, and its link is recorded in `tasks.md`.

<!-- Each comment in the template was replaced by this plan. The template sections above keep their original headings. -->
