# Implementation Plan: Hold a Quality-Gate Issue Open

**Branch**: `feat/5022-gate-issue-hold-label` | **Date**: 2026-12-07 | **Spec**: [spec.md](spec.md)
**Input**: Feature specification at `specs/numbered/0/0/1/3/0/0/4/2/5022-gate-issue-hold-label/spec.md`
**Related issues**: MistHelper #5022 (this work), MistHelper #5015 (held by the owner), misthelper-devtools #101 (the shared workflow change)

## Summary

The shared gate-issue workflow in misthelper-devtools closes an open gate issue when its gate passes and the pull request named in its title is no longer open. MistHelper issue #5015 was closed this way on 2026-12-06. The owner had decided to keep it open.

The plan adds a `hold-label` input to `reusable-quality-gate-issues.yml`, with the default name `hold`. An open issue that carries the label stays open on every run. Issues without the label keep the current rule. The change ships as devtools release v0.6.6. MistHelper then pins the new commit for the gate-issue workflow, and it creates the `hold` label.

Research decisions are in [research.md](design/research.md). Entities and state changes are in [data-model.md](design/data-model.md). The input contract is in [the contract](design/contracts/reusable-quality-gate-issues-hold-label.md). The validation steps are in [quickstart.md](design/quickstart.md).

## Technical Context

**Language/Version**: YAML workflow with Bash in its `run` steps (runs on `ubuntu-latest`). Python 3.13 for the devtools guard tests.

**Primary Dependencies**: GitHub Actions, the GitHub CLI, and `jq`. No new dependency.

**Storage**: Not applicable. The workflow reads and writes GitHub issues only.

**Testing**: The devtools guard tests in `tests/test_shared_workflow_guards.py`, the `actionlint` lint of the workflow, the structural `ste-linter` run on `docs/tooling-guide.md`, the local behavior check in [quickstart.md](design/quickstart.md), and the devtools `self-test.yml` run in CI.

**Target Platform**: GitHub Actions on `ubuntu-latest`. The devtools tests also run on Windows and macOS.

**Project Type**: Shared reusable workflow library (a Python package with reusable workflows) and its consumer pins.

**Performance Goals**: Not applicable. The sync runs once for each gate result, and it makes one label read per matching issue.

**Constraints**: A consumer reaches a merged change only at its next pin. Callers that keep v0.6.5 must keep the current behavior. The hold check must not weaken the duplicate guard.

**Scale/Scope**: Four devtools files (the workflow, the guard tests, the guide, and the version line). In MistHelper, one pin line in `ci.yml`, one label, and one feature record.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-checked after Phase 1 design.*

### MistHelper constitution

| Rule | Status | Evidence |
| - | - | - |
| I. Five-Item Rule | Pass | The feature root holds `spec.md`, `plan.md`, `tasks.md`, `analysis.md`, and `design/`. That is five children. `design/` holds `research.md`, `data-model.md`, `quickstart.md`, `contracts/`, and `checklists/`. That is five children. |
| Managed spec root | Pass | The record sits under `specs/numbered/` with the fixed eight-level base-5 route for issue 5022. `.specify/feature.json` names the same path. |
| II. Class-based design | Pass | MistHelper gains no Python code. The change is one YAML line, one label, and Markdown. |
| III. Safety first | Pass | No secret, no new permission, and no new network call in MistHelper. |
| IV. Full pipeline | Planned | The pull request must pass every gate before the squash merge. |
| V–VII. Logging and comments | Pass | The devtools change adds an inline comment and an action log line to each new Bash line. |
| Branch naming | Pass | `feat/5022-gate-issue-hold-label` |
| Required labels | Pass | Issue #5022 has `feature`, `ci`, and `in-progress`. The `hold` label is created for issue #5015. |
| Issue first | Pass | Issue #5022 exists before the branch is pushed. |
| PR checklist | Planned | The pull request says `Closes #5022` and `Refs #5015`. It does not close #5015. |
| Title grammar | Planned | `feat(ci): keep a held quality-gate issue open` matches the guard form `type(scope): description`. |
| SpecKit escalation | Pass | The change spans two repositories and one shared workflow. The spec exists before the code. |

### misthelper-devtools AGENTS rules

| Rule | Status | Evidence |
| - | - | - |
| Five-item rule | Pass | The change adds no directory. |
| Inline comments on generated code | Planned | Each new Bash line in the workflow has a comment on the same line. |
| STE writing | Planned | `ste-linter` must score `docs/tooling-guide.md` at 80 or above. |
| Reusable workflow change | Planned | One pull request. The `self-test.yml` run must pass. The guide has an upgrade section. |
| Labels | Pass | Devtools issue #101 has `enhancement` and `in-progress`. |
| Commit scope | Planned | `feat(quality-gate-issues): keep held issues open`, where the scope is the workflow name. |
| Protected main | Planned | Rebase onto `main` before the squash merge. |

### Gate result

Both gates pass. No violation needs a justification. The post-design check found no new violation.

## Project Structure

### Documentation (this feature)

```text
specs/numbered/0/0/1/3/0/0/4/2/5022-gate-issue-hold-label/
  spec.md
  plan.md
  tasks.md
  analysis.md
  design/
    research.md
    data-model.md
    quickstart.md
    contracts/
      reusable-quality-gate-issues-hold-label.md
    checklists/
      requirements.md
```

`tasks.md` and `analysis.md` come from the next speckit steps.

### Source changes

misthelper-devtools (issue #101, pull request on the branch `feat/101-gate-issue-hold-label`):

```text
.github/workflows/reusable-quality-gate-issues.yml   hold-label input, label read, hold check, header note
tests/test_shared_workflow_guards.py                  focused hold cases
docs/tooling-guide.md                                 upgrade section 0.6.5 to 0.6.6, workflow table row
pyproject.toml                                        version 0.6.6
```

MistHelper (issue #5022, pull request on the branch `feat/5022-gate-issue-hold-label`):

```text
.github/workflows/ci.yml                              gate-issue pin moves to the v0.6.6 commit
specs/numbered/0/0/1/3/0/0/4/2/5022-gate-issue-hold-label/  feature record
.specify/feature.json                                 points to the feature record
GitHub label `hold`                                   created, then applied to issue #5015
```

## Complexity Tracking

None. The plan adds no structure beyond what the change needs.
