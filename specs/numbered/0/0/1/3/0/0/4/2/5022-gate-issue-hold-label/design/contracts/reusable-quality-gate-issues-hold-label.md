# Contract: Hold Label Input of the Gate-Issue Workflow

**Feature**: [spec.md](../../spec.md)
**Research**: [research.md](../research.md)

The contract covers the shared workflow `reusable-quality-gate-issues.yml` in misthelper-devtools, release v0.6.6.

## Input

| Name | Type | Required | Default | Meaning |
| - | - | - | - | - |
| hold-label | string | No | `hold` | A label that keeps an open gate issue open. An empty value disables the hold. |

No other input changes. The workflow adds no output. The job keeps `issues: write` and `pull-requests: read`.

## Behavior

1. The sync reads the labels of each open issue that matches a gate.
2. For a passing gate, the sync closes an issue only when the current close rule applies and the issue is not held.
3. For each held issue that the sync would close, the sync writes one log line in this form: `Kept issue #<number> open. It carries the hold label <label>.`
4. For a failing gate, the sync opens a new issue only when no open issue matches the gate scope. A held issue counts as open.

## Caller example

```yaml
with:
  results: ${{ toJSON(needs) }}
  scope: all
  # hold-label defaults to hold. Set it only when a repository uses another name.
```

## Compatibility

| Caller pin | Hold label on an issue | Result |
| - | - | - |
| v0.6.5 | Any | The current behavior |
| v0.6.6 | Not present | The current behavior |
| v0.6.6 | Present | The issue stays open |

## Evidence

The guard tests in `tests/test_shared_workflow_guards.py` and the behavior check in [quickstart.md](../quickstart.md) prove this contract.
