# Research: Data Folder Access for the Service and SSH Accounts

## 1. Root cause, confirmed on a disposable volume

**Decision**: The startup gave the data root to the configured SSH account. The service account could then not create files in the data root.

**Evidence**:

- The reproduction used a new named volume, no network, no environment file, and a neutral test account name. The container log showed `bash: line 1: /app/data/metrics_gateway.log: Permission denied`, then `the metrics gateway exited with status 1`. The container exited with status 1.
- After that start, the data root belonged to UID 1001 with mode 755. Its group stayed `misthelper` (GID 1000). The file `ssh.log` had mode 664.
- A probe as UID 1000 (the service account) failed to create a file in the data root. The same probe appended to `ssh.log`, because the file has group write.
- A probe as UID 1001 (the SSH account) created a file in the data root.
- The three services run through `su misthelper`. The startup assigned the data root to the SSH account in the step that creates that account.

**Rationale**: The symptom and the ownership state agree. The repair must give the service account write access to the data root. It must not give write access to other users.

## 2. Alternatives considered

| Alternative | Decision | Reason |
| - | - | - |
| `chmod -R 777` on the data root | Rejected | The operator guide forbids it. It exposes the data to every account. |
| Run the three services as the configured SSH account | Rejected | The service identity changes. The launch lines, the control socket paths, and the tests assume the account `misthelper`. |
| POSIX default ACLs on the data root | Rejected | The image does not install the `acl` package. Applying ACLs to existing content needs a recursive walk. Issue #3138 measured minutes of delay on a large data folder. |
| Recursive owner or group change over the data root | Rejected | Same walk cost as above. |
| Helper script copied into the image by `Containerfile` | Rejected | `Containerfile` and `Dockerfile` are pinned by the output-defaults contract. See section 10. |
| Umask set in the startup script and inherited by SSH sessions | Rejected | PAM resets the umask for SSH sessions. See section 4. |
| Umask set in `misthelper-session.sh` | Rejected | The session script is a pinned input of the output-defaults contract. See section 10. |
| Shared group, a marked function block in the startup script, and a session umask in the forced command | Accepted | Two accounts share one group. No mode is wider than the group. No walk is needed. No pinned build file changes. |

## 3. Shared group creation and identifier

**Decision**: The startup creates the group `misthelper-shared` with GID 1500 when the container does not have it. It then adds the service account and the configured SSH account to the group.

**Rationale**: A pinned identifier keeps the group number of each file stable across rebuilds. The repository pins the service account to 1000 for the same reason. The identifier 1500 is free in the base image. `getent group 1500` printed no entry. The name differs from the compose volume `misthelper-data`, so an operator does not confuse the group with the volume.

**Alternatives**: Creating the group in the image was rejected, because `Containerfile` is pinned (section 10). An automatic system group was rejected, because a rebuilt image can assign a different number.

## 4. Umask for the services and for each SSH session

**Decision**: The startup sets `umask 0002` before the first service launch. The startup also rewrites the forced session command in `/etc/ssh/sshd_config.d/misthelper.conf` to `umask 0002 && exec /usr/local/bin/misthelper-session`. The rewrite runs once for each container.

**Evidence**:

- A probe on the base image printed `root umask: 0002`, then `misthelper umask: 0002`. So `su` keeps the umask of its parent process.
- The image file `/etc/pam.d/common-session` contains `session optional pam_umask.so`. The file `/etc/pam.d/sshd` includes `common-session`. So an SSH session takes the login-defaults mask when its PAM session opens. A umask set in the startup script does not reach the session.
- The forced command runs after PAM. Its own `umask` sets the session mask.

**Rationale**: The services and the SSH sessions create files that the other account can write.

## 5. Shared top-level files

**Decision**: The block gives the shared group and group write to each regular file that sits directly in the data root. It does not change the owner of those files.

**Rationale**: Both accounts write the product database, the product logs, and the top-level exports. A file that an earlier start created has no set-group inheritance. The block lists the top level only, so it never enters a subfolder.

## 6. Per-host log folder and session folder

**Decision**: The block sets the owner of an existing `per-host-logs` directory to the configured SSH account. It does the same for an existing session directory, which the startup passes as `/app/sessions`. Neither change recurses.

**Evidence**: The product creates the per-host log folder with owner-only mode 0700 and re-applies that mode on every write. See `src/operations/execution/ssh/ssh_runner.py` at line 287 and `src/operations/execution/ssh/batch/interactive_batch_executor.py` at line 221. The product writes a new timestamped file for each run. So an owner change on the directory is enough. The session script writes to `/tmp` by default. The startup passes `/app/sessions` to the block as an argument, so no environment variable changes the owner.

**Rationale**: The owner-only policy stays in force. The change keeps the behavior of the former startup step for these two directories, without a recursive walk.

## 7. Product files with explicit modes

**Evidence**: The product sets explicit modes only on its private folders and on its credential and lock files. The product log handler does not change the mode of `script.log`. The database and the exports use the umask of the writer. A group-writable umask therefore reaches them.

## 8. Failure policy and the report

**Decision**: A failed step prints one named warning line, and the container still starts. An invalid account name or a missing data root stops the sharing before any change. The report never prints the configured account name. A tool message that contains the name shows `<configured-account>`.

**Rationale**: The startup script already uses this policy for its other steps. A container that cannot apply one step still starts, and it names the fault for the operator.

## 9. Host shares

**Decision**: On Windows and macOS, an owner or mode change may not reach a host share. The block reports the failed step. The specification states this as an assumption.

## 10. Pinned build files and the output-defaults contract

**Decision**: The change leaves these files byte-identical: `Containerfile`, `Dockerfile`, `container/scripts/misthelper-session.sh`, `compose.yml`, `web_portal/routes/dashboard.py`, and `documentation/wiki/Data-Model.md`.

**Evidence**: `tests/unit/container/output_defaults/contract.py` lists six protected inputs in `SourceContract.PATHS`. It stores the historical hash of each input in `ContractCopies.ORIGINAL_HASHES`. `ContractCopies.original` rebuilds the historical bytes from the current file and raises `ValueError` when the hash differs. The first candidate of this change edited three of those inputs. The directory then reported 81 errors and failures: 74 setup errors and 7 test failures.

**Rationale**: Re-pinning the hashes would replace a provenance check with a value that this change chose. The design leaves every pinned input unchanged, so the guard keeps its meaning.

## 11. Portal log files created by gunicorn

**Decision**: The four portal log files keep the group of the service account, `misthelper` with GID 1000. The shared group does not apply to them.

**Evidence**: In the candidate run, `capture_access.log`, `capture_error.log`, `portal_access.log`, and `portal_error.log` had owner and group `1000:1000`. Gunicorn sets these files to its own primary group when it starts.

**Rationale**: Only the service account writes these four logs, so the shared group gives no extra access. FR-005 in `spec.md` records the exception.

## 12. Known limits

- A subfolder that an earlier start created keeps its owner and mode. A new subfolder inherits the shared group, because the data root has the set-group bit.
- The block does not change any private folder that the product creates with owner-only mode.
- One `chgrp` call names every top-level file. A data root with very many top-level files can exceed the argument list limit. The block then reports a failed step.
- The bash tests skip on Windows unless Git for Windows runs. The POSIX mode tests skip on Windows, and they run on Linux continuous integration.

## 12. Default account data root

**Decision**: With the default account, the block gives the data root owner to the service account, and it gives the owner read, write, and search access. The block changes no group, no other mode bit, and no entry below the root.

**Evidence**: The base branch ran `chown "$USERNAME" /app/data` in the account step (`container/scripts/start.sh` on `main`, line 147). That line gave the root to the configured account, which is the service account in the default case. This branch removed the line, and the block returned early for the default account. So a data root that an earlier run left under another owner stayed under that owner. On a data volume, the root belonged to UID 1001 with mode 0755. The service account, UID 1000, could not create a file there, so the metrics gateway failed at its redirection before Python started.

**Rationale**: One account needs no shared group. The owner repair restores the write access that the service account lost, and it changes one folder. A recursive change would walk the whole data folder, which issue #3138 measured at minutes.

| Alternative | Result | Reason |
| - | - | - |
| Shared group for the default account | Rejected | It adds the group write bit and the set-group bit, and one account needs neither. |
| Recursive owner change over the data root | Rejected | It walks the whole data folder. |
