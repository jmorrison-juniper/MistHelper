# Contract: Data folder sharing block in start.sh

**Source**: `container/scripts/start.sh`, the block between `# BEGIN data folder sharing (issue #5473)` and `# END data folder sharing`.

**Callers**:

- The startup script calls `share_data_folder /app/data /app/sessions` after the account step. The call runs as root, before any service starts.
- The startup script calls `apply_session_umask /etc/ssh/sshd_config.d/misthelper.conf` in the SSH configuration step, before the SSH daemon starts.

## Inputs

| Input | Source | Meaning |
| - | - | - |
| Configured SSH account | `USERNAME`, from `MISTHELPER_SSH_USERNAME`, default `misthelper` | The account that the operator configures. The block never prints its name. |
| Data root | Argument of `share_data_folder` | The folder that both accounts write. The startup passes `/app/data`. |
| Session folder | Second argument of `share_data_folder` | The folder that each SSH connection uses. The startup passes `/app/sessions`. |

## Constants

| Name | Value | Meaning |
| - | - | - |
| `SERVICE_ACCOUNT` | `misthelper` | The account that runs the services. |
| `SHARED_GROUP` | `misthelper-shared` | The group that both accounts join. |
| `SHARED_GROUP_ID` | `1500` | The fixed group number. |
| `SHARE_NAME_PATTERN` | `^[a-z_][a-z0-9_-]{0,31}$` | The name rule of the account tools. |
| `REDACTED_ACCOUNT_LABEL` | `<configured-account>` | The text that replaces the account name in tool messages. |

## Functions

| Function | Behavior |
| - | - |
| `share_step <description> <command...>` | Logs the step before it runs. Runs the command. Logs `Done` on success. On failure, logs a named warning, logs the tool text with the account name replaced, and adds one to the failure count. |
| `data_sharing_applies <data root>` | Returns 1 and logs one line for each refusal: an invalid name or a missing data root. Returns 0 otherwise. The default account never reaches this function. |
| `ensure_shared_group` | Creates `misthelper-shared` with GID 1500 when the container does not have it. |
| `join_shared_group` | Adds the configured account and the service account to the shared group. |
| `share_data_root <data root>` | Sets owner `misthelper:misthelper-shared` and mode 2775 on the data root. |
| `share_top_level_files <data root>` | Sets the shared group and adds group write to each regular file directly in the data root. It does not enter a subfolder. |
| `share_session_folders <data root> <session folder>` | Sets the configured account as owner of `per-host-logs` and of the session folder, when each exists. The change does not recurse. |
| `repair_service_data_root <data root>` | Runs when the configured account is the service account. Logs the scope. Sets the owner to the service account, and adds read, write, and search access for the owner (`u+rwx`), on the data root. It changes no group, no other mode bit, and no entry below the root. Logs a warning and changes nothing when the folder is missing. |
| `share_data_folder <data root> <session folder>` | When the configured account is the service account, calls `repair_service_data_root` only. Otherwise runs the steps in order, and logs the final line. |
| `apply_session_umask <sshd drop-in>` | Rewrites `ForceCommand <command>` to `ForceCommand umask 0002 && exec <command>`. Does nothing when the wrapper already exists. Logs a warning when no `ForceCommand` line exists. |

## Report lines

| Line | When |
| - | - |
| `[DATA] <description>` | Before each step. |
| `[DATA] Done: <description>` | After a successful step. |
| `[DATA] WARNING: could not complete: <description> The startup continues.` | After a failed step. |
| `[DATA] Tool reason: <text>` | After a failed step, when the tool printed text. The account name is replaced. |
| `[DATA] The data folder sharing finished.` | When every step passed. |
| `[DATA] WARNING: <count> data folder step(s) failed.` | When at least one step failed. |
| `[DATA] The configured SSH account is the service account. Only the data folder owner and owner bits change.` | When the default-account repair runs. |
| `[DATA] Nothing changed.` | When the name or the data root is refused. |

## Invariants

- The block runs no recursive command. No `-R` flag appears in it.
- The data root never gets a mode wider than 2775.
- The default-account repair changes only the owner and the owner bits of the data root.
- Only the top level of the data root changes group or mode. A subfolder keeps its own owner and mode.
- No report line contains the configured account name.
- A failed step never stops the startup.
- A second run changes no owner or mode. It does not create the group again, and it does not wrap the forced command again.
