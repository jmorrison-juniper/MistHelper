# Data Model: Shell Batch Target Lifecycle

**Feature**: [spec.md](../spec.md) | **Research**: [research.md](research.md)

This model describes the state that the fix reads and writes. The fix adds no field and no stored value.

## Entities

### ShellBatchTarget

One frozen target of a batch shell request. The target key is the natural key.

| Field | Meaning |
| - | - |
| `target_key` | The frozen natural key of the target. It is the only lookup key. |
| `state` | One of `queued`, `running`, `completed`, `stopped`, `failed`, or `skipped`. |
| `reason_code` | A stable reason such as `target_failed`, `cancelled`, or `completion_unproven`. It is null for a completed target. |
| `completion` | Proof state: `collected`, `unproven`, or `cancelled`. Null for a failed target. |
| `ended_at` | The UTC time of the first terminal transition. |

### TargetTerminalHistory

The bounded output record of one shell target. Only shell targets own one. Utility targets own none.

| Field | Meaning |
| - | - |
| `closed` | False while the target can still receive output. True after its final outcome. |

Closing the history wakes each waiting read. A closed read returns `closed=True` at once. The history then refuses later output.

### TransportSlot

One connection slot in the pool that single sessions and batch targets share. The pool capacity equals `max_sessions`. A running target holds one slot from acquisition until its `_run_target` call returns.

### ParentBatch

The public parent session. It reports `running` until every target leaves `queued` and `running`. It reports `failed` when every target failed.

## State Transitions

### Target state

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running: slot acquired
    queued --> stopped: stop before start
    running --> completed: command list proven
    running --> failed: child refused or output failed
    running --> stopped: operator stop
    completed --> [*]
    failed --> [*]
    stopped --> [*]
```

Each terminal state is final. `_Transitions.transition` holds a lock, so the first terminal state wins. A second call returns `False` and changes nothing.

### Terminal history

```mermaid
stateDiagram-v2
    [*] --> open
    open --> closed: child records its final outcome
    closed --> closed: late output is ignored
```

The fix adds the `open` to `closed` edge. The edge runs after the outcome is published, so the closing action runs only once for each target.

### Poller exits

| Exit | Condition | Result |
| - | - | - |
| Recognized prompt | A stable prompt appears and the quiet interval passes | The initial poll returns the prompt |
| Closed history | `page.closed` is true | The poll returns no prompt. The collector then calls `fail(completion_unproven)`, which changes nothing after a final outcome |
| Deadline | 30 seconds pass with no prompt | The same as a closed history |
| Stop | The batch stop event is set | The target records `stopped` |

Before this fix, a failed child reached only the deadline exit. The fix adds the closed-history exit for a failed child.

## Validation Rules

1. A target can record only one terminal state.
2. The terminal history closes only after the target's final outcome is published.
3. A closed history refuses later output. It never reopens.
4. The transport slot is released in the same scheduler call that started the target, in a `finally` block.
5. The parent does not finish until every target worker has returned.
