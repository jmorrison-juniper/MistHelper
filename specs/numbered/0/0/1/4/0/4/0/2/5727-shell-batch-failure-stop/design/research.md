# Research: Shell Batch Polling After Child Failure

**Feature**: [spec.md](../spec.md) | **Plan**: [plan.md](../plan.md)

This document records the code evidence and the decisions for issue #5727. All evidence comes from reading the repository. The runtime reproduction is a separate step in `quickstart.md`.

## Evidence Map

| Fact | Location |
| - | - |
| The initial poll waits for 30 seconds and checks only the deadline, the batch stop event, and `page.closed`. | `src/mist/realtime/websocket_streams/live/sessions/manager/factory.py` (`BatchRunner.Prompt.initial`, the deadline loop) |
| The command poll has the same closed-history exit and a 30-second command deadline. | `factory.py` (`BatchRunner.Prompt._read_command_output`) |
| The transport slot is released only after `_run_target` returns. | `factory.py` (`BatchRunner.Targets.run`, `acquire` and the `finally` release) |
| A child outcome sets `finished` and publishes one parent message. It never closes the child terminal. | `factory.py` (`BatchRunner.Outcomes._record_outcome`) |
| The public session closes its terminal in its final-state path. | `src/mist/realtime/websocket_streams/live/sessions/record/lifecycle.py` (`SessionLifecycle.finish`) |
| Closing the history wakes each waiting read, and a closed read reports `closed=True`. | `src/mist/realtime/websocket_streams/live/terminal/byte_history.py` (`ByteHistory.close`, `ByteHistory.read`) |
| A refused handshake maps to a terminal open failure, and that failure finishes the child sink as failed. | `src/mist/realtime/websocket_streams/live/runners/shell/lifecycle/opening.py` (`TerminalConnector`), `reading.py` (`TerminalReading.run`), `outcomes.py` (`TerminalOutcomes.fail`) |
| The first terminal outcome wins, and a finished target cannot change state. | `src/mist/realtime/websocket_streams/intake/start_request/models.py` (`_Transitions.transition`, which holds the lock) |
| A batch where every target failed reports `failed` to the parent. | `models.py` (`_Summary._status`), used by `factory.py` (`Registry.finish_parent`) |
| After the change, the only readers of a batch child history are the two pollers. The writer is `TargetSink.add_bytes`. | `factory.py` (the history reads at the initial and command polls, and the append in `add_bytes`) |

## Decision 1: Close the child terminal when its outcome is recorded

**Decision**: In `BatchRunner.Outcomes._record_outcome`, call `BatchRunner.TerminalClosure.close` after the outcome is published and before the wait event is set. The helper logs before and after the close.

**Why a nested class**: The structural guard in `tests/unit/websocket_streams/live/transport/runtime/test_ws_feature_structure.py` limits a class to five methods and a function to 25 lines. `Outcomes` already has five methods, and `_record_outcome` is at its line limit. A nested class with two methods keeps every existing class and function within its limit.

**Rationale**:
- The public session path already closes its terminal at the final state (`SessionLifecycle.finish`). The batch child path is the only final-state path that does not.
- The closed-history contract already exists and already ends both pollers. The fix reuses that contract, so neither poller changes.
- The first outcome stays final. `_Transitions.transition` holds the lock and refuses a second terminal state, so a close triggered by a later call cannot change the outcome.

**Alternatives considered**:
- **Pass the child `finished` event into both pollers.** This would change `Prompt.initial`, `Prompt._read_command_output`, and the shell collector signatures. The existing tests call `_initial_prompt` and `_command_prompt` directly. The change is larger, and it would still need a poll granularity check.
- **Stop the child runner from the collector when `finished` is set.** This does not stop the poller. The poller waits on the history, not on the runner.
- **Lower `INITIAL_SECONDS`.** This hides the symptom, and it changes a documented deadline that FR-005 keeps. Rejected.
- **Close the history in the runner reader.** The reader owns the socket. Batch ownership of the target terminal belongs to the batch sink. Rejected.

## Decision 2: Close after the outcome is published, not before

**Decision**: Call the close after `_persist_outcome` and `_parent.add_message`, and before `finished.set()`.

**Rationale**: A close wakes the initial poller at once. That poller then calls `fail("completion_unproven")`, which takes the same transition lock. Closing after publication means the poller cannot interleave with the first outcome write. Its call becomes a no-op on the first terminal state.

**Alternative considered**: Close before publication. This is also correct because of the transition lock, but it creates an interleaving that is harder to reason about. Rejected.

## Decision 3: Successful targets keep their output and outcome

**Decision**: The close also runs after `completed()`. No reader consumes the child history after completion, so the close changes nothing that an operator can see.

**Rationale**:
- After `completed()`, the collector has returned. No poller reads the history again.
- `TargetSink.add_bytes` still publishes terminal text to the parent after completion. Only the retained raw history stops accepting late bytes, and no reader uses those bytes.
- The input queue refuses new input after close. Batch commands never use that queue, because `_send_shell_command` calls the runner `send_input` directly.

**Open question recorded for later**: A device can close the shell with a close frame after output but before the command list completes. `TargetSink.finish` maps that to `completed` with `completion="collected"`, even though no command completed. The outcome was the same before this change. It is a separate defect, and `plan.md` does not fix it. It is tracked as a follow-up issue, as described in `tasks.md`.

## Decision 4: The regression test uses the real path

**Decision**: The test builds the real `RunnerFactory`, `StreamSessionManager`, and `FakeMistCloud`, refuses the shell handshake with status 403 or 503, and asserts the observable result.

**Rationale**:
- The issue reproduces through this path. The existing `test_hardware_batch_setup_4xx_and_5xx_remain_per_target_failures` uses the same fixtures. That test checks only the per-target counts, so it passes while the parent is still running.
- Using the real path avoids a fake runner that could hide the defect. The loopback cloud makes no live request and uses no credential.

**Assertions**:
1. The parent batch reaches `FAILED` within 5 seconds.
2. The batch scheduler thread ends within 5 seconds. Its scheduler joins each target worker before it finishes, so this joins the worker too.
3. A probe acquisition of the one-slot transport pool returns at once, which shows the slot was released.
4. The payload reports one failed target and no completed target.

**Alternative considered**: Inspect the private `_gate._active` count. The probe above uses the public `acquire` and `release` methods instead, so the test checks behavior and not internal state.

## Decision 5: Spec record location and the feature pointer

**Decision**: Use the numeric route `specs/numbered/0/0/1/4/0/4/0/2/5727-shell-batch-failure-stop/`. Write `.specify/feature.json` only as the local selector for this run. Restore the tracked pointer to its original content before any commit.

**Rationale**: The route comes from `Resolve-SpecFeaturePath` through `create-new-feature.ps1`. The tracked pointer names another owner's feature (issue 5030). Committing a change to it would replace that owner's selector. The `tests/guardrails/test_specify_gitignore_keeps_feature_json.py` guard checks that git tracks the pointer, not its content, so the restored file still passes.

## Decision 6: Skip the branch hook and the optional commit hooks

**Decision**: Do not run the mandatory `before_specify` hook `speckit.git.feature`. Do not run the optional `speckit.git.commit` hooks. Commit explicitly by path.

**Rationale**:
- `speckit.git.feature` creates a new branch. This worktree already has its issue branch, and the workspace rules forbid a new branch here.
- The optional commit hooks run commits that may stage unrelated files. The repository rules require explicit staging.

## Decision 7: Operator documentation

**Decision**: Make no documentation change in this feature. `documentation/operator-guide.md` describes the batch workflow and stop behavior. It does not state the 30-second hold, so no statement becomes false.
