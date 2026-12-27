# Implementation Plan: Stop Shell Batch Polling After Child Failure

**Branch**: `jmorrison-juniper-issue-5727-shell-polling` | **Date**: 2026-12-27 | **Spec**: [spec.md](spec.md)

**Input**: Numeric specification in `specs/numbered/0/0/1/4/0/4/0/2/5727-shell-batch-failure-stop/spec.md`.

**Issue**: [#5727](https://github.com/jmorrison-juniper/MistHelper/issues/5727). Related: #4208 (validation context). Out of scope: #5714 and #5705.

## Summary

A refused shell batch target records its failure at once. The batch then keeps reading that target's terminal history until the 30-second initial deadline. The target keeps its transport slot until that deadline, and the parent batch stays running.

The public session path already closes its terminal when the session reaches a final state. The batch child sink does not close its private terminal. The fix closes that terminal when the child records its final outcome, after the outcome is published. The existing closed-history contract then ends the initial and command pollers at their next read. The existing scheduler then releases the slot and finishes the parent.

No poller signature, deadline, outcome value, or output path changes. One regression test drives the real runner factory, the real manager, and the loopback fake cloud with a refused handshake.

## Technical Context

**Language/Version**: Python 3.15 (`pyproject.toml` requires `>=3.15`)

**Primary Dependencies**: `mistapi` (pinned by `requirements.txt`, not changed by this feature); `websocket-client` in the loopback fake cloud; `pytest`

**Storage**: None changed. Batch result files keep their current format.

**Testing**: `pytest` in the worktree `.venv`, plus the local gates in `AGENTS.md` and `.github/copilot-instructions.md`

**Target Platform**: Windows 11, macOS, and Linux. The change adds no path or platform code.

**Project Type**: Python package `src/mist/realtime/websocket_streams`, used by the web portal

**Performance Goals**: A refused shell batch target ends its batch within 5 seconds (spec SC-001), instead of after 30 seconds.

**Constraints**: No live Mist request and no production credential in any test. The commit manifest excludes every path that belongs to #5714 or #5705, and a pre-commit check verifies it. Tests stay in focused modules because other sessions run at the same time.

**Scale/Scope**: One nested helper class (`BatchRunner.TerminalClosure`) that `BatchRunner.Outcomes` calls, one test module, one README sentence, one changelog fragment, and this feature record.

## Constitution Check

*Gate: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Check | Result |
| - | - | - |
| I. Five-Item Rule | The record uses the managed `specs/numbered/` route. `create-new-feature.ps1` checked each parent before it created the record. | Pass. No existing folder violation is touched. No remediation action is required. |
| II. Class-Based Architecture | The change stays inside the existing `BatchRunner.TargetSink` class. No wrapper function is added. | Pass |
| III. Safety-First | No input path, confirmation, or destructive operation changes. No secret is logged. | Pass |
| IV. Full Deployment Pipeline | Local gates, explicit staging, a Conventional Commit title, rebase, pull request, CI, squash merge, the main container build, and the deployment check. | Pass for the local steps. Steps 9 to 12 run only after merge, and the outcome is reported. |
| V. Observability | New log text is ASCII. The new records carry no target content. | Pass |
| VI. Inline Comments | Each new executable line has an inline comment. The touched block gets comments. | Pass |
| VII. Action Logging | The new terminal close logs at INFO before the action and at DEBUG after it. | Pass |
| Technology & Compatibility | No `mistapi` call changes. No WebSocket transport changes, so the owned-transport rule does not apply. | Pass |
| Testing | The regression test fails before the change, and the focused modules pass after it. The evidence is recorded in `design/quickstart.md`. | Pass when the evidence is recorded |
| Documentation | `README.md` gets one sentence about the refused-target behavior, because the constitution requires README updates for behavior changes. `documentation/operator-guide.md` needs no change. One changelog fragment is added. | Pass |
| Security Findings | No suppression comment is added. | Pass |

## Project Structure

### Documentation (this feature)

```text
specs/numbered/0/0/1/4/0/4/0/2/5727-shell-batch-failure-stop/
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

`contracts/` is not created. The change adds no external interface.

### Source Code (repository root)

```text
src/mist/realtime/websocket_streams/live/sessions/manager/
  factory.py                        # BatchRunner.TerminalClosure (close helper), SinkBase (owns it), Outcomes (calls it)

tests/unit/websocket_streams/live/sessions/
  test_ws_session_manager.py        # refused shell batch regression test; _real_factory helper

README.md                           # one sentence on refused shell batch targets

changelog.d/
  issue-5727-shell-polling.md       # one release-note fragment
```

**Structure Decision**: Keep the fix in the class that already owns the child outcome. A poller or runner change would move batch ownership into another class. The regression test stays beside the existing refused-handshake test, so both use the same fixtures.

## Complexity Tracking

No Constitution Check violation needs justification.
