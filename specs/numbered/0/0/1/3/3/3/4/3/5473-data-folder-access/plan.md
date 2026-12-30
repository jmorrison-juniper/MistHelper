# Implementation Plan: Data Folder Access for the Service and SSH Accounts

**Branch**: `jmorrison-juniper-fix-5473-metrics-gateway-log-permissions` | **Date**: 2026-12-22 | **Spec**: [spec.md](spec.md)

**Input**: Numeric specification at `specs/numbered/0/0/1/3/3/3/4/3/5473-data-folder-access/spec.md`.

## Summary

The container startup gives the data folder to the configured SSH account when that account differs from the service account. The web portal, the upgrade capture portal, and the metrics gateway run as the service account, so they cannot create files in the data folder. The metrics gateway then exits with status 1 at once.

The repair keeps the service account as owner. Both accounts get access through one shared group, `misthelper-shared`, with a fixed group number of 1500. The startup creates the group when the container lacks it. The data folder gets mode 2775, so new entries inherit the shared group. Top-level files in the data folder get group write. The services and each SSH session create group-writable files through a umask of 0002. The SSH session takes its mask from the forced command. A marked function block in `container/scripts/start.sh` performs the sharing. The pinned build files do not change. The operator guide describes the shared group. With the default account, the block gives the data root owner to the service account, and it adds owner access. It changes no group, no other mode bit, and no entry below the root.

## Technical Context

**Language/Version**: POSIX shell for the container startup, run by GNU bash in the Debian base image. Python 3.15 for the pytest guards.

**Primary Dependencies**: Debian account and file tools in the image: `getent`, `groupadd`, `usermod`, `chown`, `chgrp`, `chmod`, `find`, and `sed`. Bash 4.4 or later, for `mapfile -d`. The `bash_support` harness in the existing test package.

**Storage**: The data folder volume at `/app/data`. It holds the product database, the product logs, and the product exports.

**Testing**: pytest modules in `tests/unit/prod_readiness/operations/exporting/container/runtime/`. The bash tests extract the marked block from `start.sh`, run it with recording stubs for each root-only command, and use a real `chmod` for modes. They run on Linux continuous integration and on Windows through Git Bash when the harness probe passes. A container run proves the end-to-end behavior.

**Target Platform**: The Linux container image that Podman builds, and Docker-compatible builds. Windows 11 and macOS hosts that share a folder with the container.

**Project Type**: Container image with startup scripts and guard tests.

**Performance Goals**: The startup adds one listing of the top level of the data folder and a fixed number of metadata changes. The startup never walks the data folder recursively.

**Constraints**: No world-writable mode. The report never prints the configured account name. The service account keeps ownership of the data folder. A failed share step logs a named warning, and the container still starts. The pinned build files stay byte-identical.

**Scale/Scope**: Two accounts, one shared group, one data folder, one marked block with nine functions, one forced-command rewrite, and three service launches.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Rule | Result | Evidence |
| - | - | - |
| I. Five-item rule | Pass | `container/scripts/` keeps the same four files. The runtime test folder swaps one module for one module. The feature folder holds five children: `spec.md`, `plan.md`, `tasks.md`, `analysis.md`, and `design/`. |
| II. Class-based architecture | Not applicable | The change adds shell code and test code only. No product module is added. |
| III. Safety first | Pass | The block checks the configured name before any account or permission command uses it. It refuses an invalid name and prints no name. |
| IV. Full deployment pipeline | Pass with owner follow-up | Local gates run before the commit. The pull request follows the pipeline steps. Merge, the main build, and the health check remain with the owner. |
| V. Observability and logging | Pass | The block prints one ASCII line for each step. The report never includes the account name. |
| VI. Inline comments | Pass | Each executable line of the block and of the new tests carries an inline comment. |
| VII. Action logging | Pass | The block prints one line before and one line after each action. |
| Container security | Pass | No mode is wider than 2775. The command `chmod -R 777` is not used. The service account keeps owner rights. |
| Pinned build files | Pass | `Containerfile`, `Dockerfile`, and `misthelper-session.sh` keep their bytes. See `design/research.md` section 10. |
| Test containers | Pass with disclosure | The isolated candidate run used no network, no published port, and placeholder values. It ran outside the compose group, and the pull request discloses that deviation. The container and volume were removed by exact name. |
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
      data-folder-sharing-block.md
    checklists/
      requirements.md
```

### Source Code (repository root)

```text
container/scripts/
  start.sh                            marked data folder sharing block, service umask, forced-command mask
  ...                                 other scripts unchanged
documentation/container-deployment.md "The data folder" section describes the shared group
documentation/SSH_GUIDE.md            describes the access of a custom SSH account
changelog.d/issue-5473-data-folder-access.md   one release-note fragment
tests/unit/prod_readiness/operations/exporting/container/runtime/
  test_startup_data_folder_sharing.py new: the block, run in bash with stubs
  test_startup_no_recursive_chown.py  guard for the startup script
```

**Structure Decision**: The sharing logic is a marked function block in `start.sh`. A separate helper script would need a `COPY` line in `Containerfile` and `Dockerfile`, and the pinned output-defaults contract forbids any change to those files. The tests extract the block between its markers and run it in bash with stubs. A removed marker fails the test.

## Complexity Tracking

No constitution rule needs a justified violation. The block adds nine functions to the startup script. The functions have one job each, and each function stays within the line limit.

## Phase 0: Research

See `design/research.md`. It records the confirmed root cause, the alternatives that were rejected, and the chosen design. Section 4 records the PAM evidence for the session mask. Section 10 records why the pinned build files stay unchanged. Section 11 records the gunicorn log-group exception.

## Phase 1: Design and Contracts

- `design/data-model.md` defines the accounts, the shared group, the data folder, the top-level files, the portal logs, the session folders, and the startup states.
- `design/contracts/data-folder-sharing-block.md` defines the block: its inputs, its constants, its functions, its report lines, and its invariants.
- `design/quickstart.md` lists the validation scenarios. It covers the focused tests, the regression slice, the local gates, and a container run.

## Post-design constitution check

The design keeps each rule from the first check. The change adds no image file, so the five-item rule holds for `container/scripts/`. No rule needs a new exception.
