# Contract: share-data-group.sh

**Image path**: `/usr/local/bin/share-data-group.sh`

**Source file**: `container/scripts/share-data-group.sh`

**Caller**: `container/scripts/start.sh`. The startup script runs the helper as root after the account step, and before the SSH daemon starts.

## Usage

```text
share-data-group.sh <ssh-account> <service-account> <shared-group> <data-root>
```

| Argument | Meaning | Rule |
| - | - | - |
| `ssh-account` | The configured SSH account | Must match `^[a-z_][a-z0-9_-]{0,31}$`. The value is never printed. |
| `service-account` | The account that runs the services | Must match the same rule. |
| `shared-group` | The group that both accounts join | Must match the same rule. |
| `data-root` | The data folder | Must be an existing directory. |

## Environment

| Variable | Default | Purpose |
| - | - | - |
| `MISTHELPER_SESSION_DIRECTORY` | `/app/sessions` | The session folder that the helper gives to the SSH account. Tests set this value. |

## Exit codes

| Code | Meaning |
| - | - |
| 0 | The sharing was applied. Or the SSH account equals the service account, and the helper made no change. |
| 1 | At least one step failed. The report names each failed step. |
| 2 | An argument is missing, or a name does not match the rule. Nothing changed. |

## Report format

- Each line starts with `[DATA]`.
- Each line is ASCII.
- The helper prints one line before and one line after each action.
- No line contains the value of `ssh-account`.

## Steps, in order

1. Check each argument. Stop with status 2 when one fails.
2. When `ssh-account` equals `service-account`, print one line and stop with status 0.
3. Check that `data-root` is a directory. Stop with status 1 when it is not.
4. Add `ssh-account` and `service-account` to `shared-group`.
5. Set the owner to `service-account` and the group to `shared-group` on `data-root`. Set mode 2775.
6. Set the group to `shared-group` and add group write on each regular file directly in `data-root`.
7. When `data-root/per-host-logs` exists, set its owner to `ssh-account`. Do not recurse.
8. When the session directory exists, set its owner to `ssh-account`. Do not recurse.
9. Print the final line. Exit with status 0 when every step succeeded, and with status 1 otherwise.

## Invariants

- The helper never walks the data folder recursively.
- The helper never sets a mode that grants write access to other users.
- The helper never changes an entry that is not a regular file directly in `data-root`, except the two owner changes in steps 7 and 8.
- A second run makes no observable change.
