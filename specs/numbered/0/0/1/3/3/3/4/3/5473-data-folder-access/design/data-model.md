# Data Model: Data Folder Access for the Service and SSH Accounts

## Entities

| Entity | Identity | Attributes | Rules |
| - | - | - | - |
| Service account | `misthelper`, UID 1000 | Primary group `misthelper`, GID 1000. Supplementary group `misthelper-shared`. | Owns the data root and the top-level data files after startup. Runs the web portal, the upgrade capture portal, and the metrics gateway. |
| Configured SSH account | The name in the container configuration. The name is never printed. | UID assigned when the account is created. Supplementary group `misthelper-shared`. | Created at startup when absent. Must match the name rule. Owns each existing `per-host-logs` directory and each existing session directory. |
| Shared group | `misthelper-shared`, GID 1500 | Members: the service account and the configured SSH account. | Created at startup when absent. Grants group write on the data root and on each top-level data file. |
| Data root | `/app/data` | Owner: the service account. Group: the shared group. Mode: 2775. | Changed without recursion. The set-group bit makes each new entry inherit the shared group. |
| Top-level data file | A regular file directly in the data root | Group: the shared group. Group write: on. | Owner unchanged. The block lists the top level only. |
| Portal log file | `portal_access.log`, `portal_error.log`, `capture_access.log`, `capture_error.log` | Owner and group: the service account. | Created by gunicorn. Only the service account writes them. See section 11 of `research.md`. |
| Per-host log folder | `/app/data/per-host-logs` | Owner: the configured SSH account. Mode: 0700, set by the product. | The owner changes without recursion when the folder exists. The product keeps its owner-only policy. |
| Session folder | `/app/sessions`, passed by the startup | Owner: the configured SSH account. | The owner changes without recursion when the folder exists. |
| Forced session command | The `ForceCommand` line in `/etc/ssh/sshd_config.d/misthelper.conf` | Value after startup: `umask 0002 && exec /usr/local/bin/misthelper-session` | Rewritten once for each container. The mask applies to each SSH session. |

## Name rule

An account or group name must match `^[a-z_][a-z0-9_-]{0,31}$`. A name that does not match stops the sharing before any change. The block prints a generic message and never prints the name.

## Startup states

| Starting state | Configured account | Result |
| - | - | - |
| Data folder owned by another user, for example after an earlier run under another account ID | Default account | The owner becomes the service account. The owner gains read, write, and search access. The group and the other mode bits stay. No entry below the root changes. |
| Fresh data folder | Default account | The owner is already the service account. The repair changes no visible owner or mode. |
| Fresh data folder | Custom account | The shared group is applied. The services and the SSH account both write the data folder. |
| Data folder from an earlier failed start (owner: the SSH account, mode 755) | Custom account | The owner becomes the service account. The group becomes the shared group. The mode becomes 2775. Existing files keep their content. |
| Any | Invalid name | No change. The startup continues and names the refusal. |

## Invariants

- No mode on the data root is wider than 2775. No file or folder grants write access to users outside the shared group and the two accounts.
- The block changes no entry below the top level of the data root.
- A second run changes no owner or mode.
