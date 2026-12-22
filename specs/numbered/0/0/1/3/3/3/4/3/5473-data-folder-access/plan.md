# Implementation Plan: Data Folder Access for the Service and SSH Accounts

**Branch**: `jmorrison-juniper-fix-5473-metrics-gateway-log-permissions` | **Date**: 2026-12-22 | **Spec**: [spec.md](spec.md)

**Input**: Numeric specification at `specs/numbered/0/0/1/3/3/3/4/3/5473-data-folder-access/spec.md`.

## Summary

The container startup gives the data folder to the configured SSH account when that account differs from the service account. The web portal, the upgrade capture portal, and the metrics gateway run as the service account, so they cannot create files in the data folder. The metrics gateway then exits with status 1 at once.

The repair keeps the service account as owner. Both accounts get access through one shared group, `misthelper-data`, with a pinned identifier of 1500. The data folder gets group write and the set-group bit, so new entries inherit the shared group. Top-level files in the data folder get group write. The services and the SSH session create group-writable files through a 0002 umask. A new root helper script performs the sharing, and the startup script calls it after the account step. The operator guide describes the shared group.

## Technical Context

**Language/Version**: POSIX shell for the container scripts, run by GNU bash in the Debian base image. Python 3.15 for the pytest guards.

**Primary Dependencies**: Debian account and file tools in the image: `groupadd`, `useradd`, `usermod`, `chown`, `chgrp`, `chmod`, and `find`. The `bash_support` harness in the existing test package.

**Storage**: The data folder volume at `/app/data`. It holds the product database, the product logs, and the product exports.

**Testing**: pytest modules in `tests/unit/prod_readiness/operations/exporting/container/runtime/`. The bash tests use stub commands for account and ownership changes, and a real `chmod` for modes. They run on Linux continuous integration and on Windows through Git Bash when the harness probe passes. A manual container run through the compose group proves the end-to-end behavior.

**Target Platform**: The Linux container image that Podman builds, and Docker-compatible builds. Windows 11 and macOS hosts that share a folder with the container.

**Project Type**: Container image with startup scripts and guard tests.

**Performance Goals**: The startup adds one listing of the top level of the data folder and a fixed number of metadata changes. The startup never walks the data folder recursively.

**Constraints**: No world-writable mode. The share report never prints the configured account name. The service account keeps ownership of the data folder. A failed share step logs a named warning, and the container still starts. The image pins group identifier 1500.

**Scale/Scope**: Two accounts, one shared group, one data folder, one new helper script, and three service launches.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Rule | Result | Evidence |
| - | - | - |
| I. Five-item rule | Pass | `container/scripts/` holds four files now and five after the helper is added. The runtime test folder holds four files and five after the new module is added. The feature folder holds five children. |
| II. Class-based architecture | Not applicable | The change adds shell code and test code only. No product module is added. |
| III. Safety first | Pass | The helper checks each account and group name before any account or permission command uses it. It refuses an invalid name and prints no name. |
| IV. Full deployment pipeline | Pass with owner follow-up | Local gates run before the commit. The pull request follows the pipeline steps. Merge, the main build, and the health check remain with the owner. |
| V. Observability and logging | Pass | The helper prints one ASCII line for each step. The report never includes the account name. |
| VI. Inline comments | Pass | Each executable line of the helper, the startup change, and the new tests carries an inline comment. |
| VII. Action logging | Pass | The helper prints one line before and one line after each action. |
| Container security | Pass | No mode is wider than the shared group. The command `chmod -R 777` is not used. The service account keeps owner rights. |
| Test containers | Pass | Each ephemeral container joins the compose group, uses the name `misthelper-tmp-issue5473-<slug>`, publishes no production port, and is removed when the test ends. |
| Data directory | Pass | Product outputs stay under the data folder. |
| Documentation | Pass | The deployment guide and the SSH guide describe the shared group. The changelog gets one fragment. |
| SpecKit escalation | Pass | The change touches more than three files and two components, so the specification, plan, and tasks precede the code. |

## Project Structure

### Documentation (this feature)

```text
specs/numbered/0/0/1/3/3/3/4/3/5473-data-folder-access/
  spec.md
  plan.md
  tasks.md
  analysis.md
  design/
    research.md
    data-model.md
    quickstart.md
    contracts/
      share-data-group.md
    checklists/
      requirements.md
```

### Source Code (repository root)

```text
container/scripts/
  share-data-group.sh                 new: root helper that shares the data folder
  start.sh                            calls the helper and sets the 0002 umask before the launches
  misthelper-session.sh               sets the 0002 umask for each SSH session
Containerfile                         creates the shared group and adds the service account to it
Dockerfile                            byte-identical copy of Containerfile
scripts/compose.ps1                   lists the helper in $ImageInputPaths
tests/contract/packaging/test_compose_rebuild_warning.py   lists the helper in _IMAGE_INPUT_PATHS
tests/unit/prod_readiness/operations/exporting/container/runtime/
  test_share_data_group_script.py     new: helper behavior and image consistency guards
  test_startup_no_recursive_chown.py  updated to the shared-group contract
  test_misthelper_session_script.py   adds the session umask check
documentation/container-deployment.md "The data folder" section describes the shared group
documentation/SSH_GUIDE.md            describes the access of a custom SSH account
changelog.d/issue-5473-data-folder-access.md   one release-note fragment
```

**Structure Decision**: The helper is a separate root script in `container/scripts/`. A test can run it under stub commands without starting the services. The startup script calls the helper after the account step. Keeping the helper separate also lets the guard tests read one small file, instead of one large startup file.

## Complexity Tracking

No constitution rule needs a justified violation. The new helper brings `container/scripts/` to five children, which is the limit.

## Phase 0: Research

See `design/research.md`. It records the confirmed root cause, the alternatives that were rejected, and the chosen design. All unknowns are resolved. The design uses the group identifier 1500, the umask 0002, and the top-level file rule.

## Phase 1: Design and Contracts

- `design/data-model.md` defines the accounts, the shared group, the data folder, the top-level files, and the startup states.
- `design/contracts/share-data-group.md` defines the command-line contract of the helper: the arguments, the report lines, the exit codes, and the invariants.
- `design/quickstart.md` lists the validation scenarios. It covers the focused tests, the local gates, and a container run through the compose group.

## Post-design constitution check

The design keeps each rule from the first check. The new helper and the new tests stay within the five-item limit. No rule needs a new exception.
