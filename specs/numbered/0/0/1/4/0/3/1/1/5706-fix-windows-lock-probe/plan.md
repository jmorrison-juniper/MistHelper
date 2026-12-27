# Implementation Plan: Fix Windows Lock Probe in Firmware Policy Job Ownership

**Branch**: `jmorrison-juniper-policy-job-lock-tests` (dedicated worktree branch; this record creates no new branch) | **Date**: 2026-12-27 | **Spec**: [spec.md](spec.md)

**Input**: Numeric specification from `specs/numbered/0/0/1/4/0/3/1/1/5706-fix-windows-lock-probe/spec.md`

Keep `spec.md`, `plan.md`, and `tasks.md` at the feature root. Supporting artifacts live under `design/`.

## Summary

Both reported failures come from one primitive. `FileAccess.hold` and `TargetWrites.hold` read the first lock byte before they take the native lock. On Windows, a byte that another handle holds cannot be read, so the read raises `PermissionError` before the lock step runs. The fix takes the lock first. Transaction readers wait with a blocking `LK_LOCK`, which matches the POSIX `flock(LOCK_EX)` meaning. Settings writers refuse at once with `LK_NBLCK`, which matches POSIX `LOCK_NB`, and they raise the existing message. The one-byte marker is created only while the lock is held, based on file size. Traces from the reproduction name the holder in each case. See `design/research.md`.

## Technical Context

**Language/Version**: Python 3.15 (`pyproject.toml` requires `>=3.15`)

**Primary Dependencies**: Standard library only in the changed code (`os`, `logging`, `msvcrt` on Windows, `fcntl` on POSIX). No new dependency.

**Storage**: Private files under the firmware policy backup directory. `.portal-jobs/` holds job status and transaction lock records. `.writer-locks/` holds organization writer lock records. No database.

**Testing**: pytest in `tests/unit/prod_readiness/operations/execution/firmware/policy_jobs/test_manager.py`. Run on Windows 11 with the worktree `.venv`, and in CI on Linux.

**Target Platform**: Windows 11 (the defect platform). POSIX (Linux and macOS) keeps its advisory-lock behavior.

**Project Type**: Web portal backend module in `web_portal/routes/firmware_policy/jobs/ownership/`.

**Performance Goals**: A read with no competing holder adds no delay. A contended transaction read retries one second apart, for up to 10 attempts.

**Constraints**: No edits to `src/operations/execution/firmware_policy/recovery/backup.py` or `tests/integration/firmware_policy/`, which issue 5705 owns. The private access check (`BackupAccess.verify`) keeps its position. POSIX behavior does not change. Functions keep at most 5 parameters, 5 logical blocks, and 25 lines. Every changed line has an inline comment. Log text uses ASCII only.

**Scale/Scope**: Two methods in two modules (`FileAccess.hold` and `TargetWrites.hold`). One helper method on `WorkerLock`. Four new tests in one existing test module: three regression tests and one coverage test. One changelog fragment. This spec record.

## Constitution Check

*GATE: Passed before Phase 0 research. Re-checked after Phase 1 design.*

| Principle | Result | Evidence |
| - | - | - |
| I. Five-item rule | Pass, with one recorded exception | The record adds one directory, `specs/numbered/0/0/1/4/0/3/1/1/5706-fix-windows-lock-probe/`. Each new level holds at most five children, because each digit is 0 to 4. The changelog fragment is one unique record in `changelog.d/`. No change adds a direct child to a noncompliant parent. Function limits are checked by hand, because no gate counts lines per function. The loop body of `TargetWrites.hold` holds nine operations, above the five-operation limit. The committed loop held seven. The split is a separate refactor, and the pull request records this exception. |
| II. Class-based architecture | Pass | The change stays in `FileAccess`, `TargetWrites`, and `WorkerLock`. No wrapper function is added. |
| III. Safety first | Pass | The change has no destructive operation and no new external input. The private access checks do not change (FR-006). Log lines name lock records only, never secrets or organization identifiers. |
| IV. Full deployment pipeline | Open decision (D1) | Local gates, one commit, rebase, pull request, CI, squash merge, and the main build check are in scope. Deployment (step 12) is not authorized by the user. It stays open for the user's decision. See Complexity Tracking. |
| V. Observability | Pass | Log text is ASCII only. Each lock action has an info line before it and a debug line after it. |
| VI. Inline comments | Pass | Every changed line has an inline comment. Adjacent uncommented lines in a touched block also get comments. |
| VII. Action logging | Pass | `FileAccess.hold` and `TargetWrites.hold` gain before-and-after log lines, because neither has them today. |
| Technology constraints | Pass | Python 3.15 only. The feature makes no Mist REST request, so the mistapi rule does not apply. Paths use `pathlib` and `os.path`. No container or compose change. |
| Quality gates | Pass, to run | Compile, ruff, black, mypy, pytest, guardrails, radon, bandit, vulture, pydocstyle, interrogate, symbol-diff, and the test-quality analyzer. Each result goes into the pull request body. |
| Security findings | Pass | The change adds no suppression comment. It adds no `# noqa` and no `# type: ignore`. |
| Documentation | Pass | One changelog fragment. No README change is planned. The refusal text appears in no operator document. The fix makes Windows match the existing POSIX message, so it is a defect fix, not a new behavior. |
| Audience standard | Pass | The changelog bullet uses plain words. |
| Complexity-driven escalation | Pass | This spec record exists because the change touches two classes and concurrency. |

Feature-specific Mist Cloud gate: not applicable. The feature makes no Mist Cloud request.

## Project Structure

### Documentation (this feature)

```text
specs/numbered/0/0/1/4/0/3/1/1/5706-fix-windows-lock-probe/
  spec.md
  plan.md
  tasks.md
  design/
    research.md
    data-model.md
    quickstart.md
    checklists/
      requirements.md
```

No `contracts/` folder is created. The change is internal, so it has no external interface.

### Source Code (repository root)

```text
web_portal/routes/firmware_policy/jobs/ownership/
  __init__.py     FileAccess.hold reordered; WorkerLock.mark and WorkerLock.log added
  targets.py      TargetWrites.hold reordered; uses WorkerLock.log
tests/unit/prod_readiness/operations/execution/firmware/policy_jobs/
  test_manager.py regression and coverage tests for the transaction lock, the organization writer lock, release on refusal, and the marker byte
changelog.d/
  issue-5706-windows-lock-probe.md   one Fixed bullet
```

Not changed: `src/operations/execution/firmware_policy/recovery/backup.py`, `tests/integration/firmware_policy/`, and the committed value of `.specify/feature.json`. The pointer changes during the workflow and is restored before commit (research R-9).

**Structure Decision**: Reuse the existing ownership package. Add one helper method to `WorkerLock`. Add no module and no class.

## Phase 0 and Phase 1 Outputs

- `design/research.md`: reproduction evidence, the traces, the primitive checks, and decisions R-1 through R-10.
- `design/data-model.md`: the lock-bearing records and their ordering rules.
- `design/quickstart.md`: validation steps for Windows, with the expected results.
- Contracts: none. The change is internal.

## Complexity Tracking

| Violation | Why needed | Simpler alternative rejected because |
| - | - | - |
| Principle IV step 12 (deploy the image and check health) is not authorized | The constitution requires it after each merge | The user authorized commit, pull request, and merge only. An answer from the coordinator session is not the user's authorization. The plan stops after the main build and verifies the revision label. The user decides on deployment. |
