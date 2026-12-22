# Research: Data Folder Access for the Service and SSH Accounts

## 1. Root cause, confirmed on a disposable volume

**Decision**: The startup script gives the data root and two session paths to the configured SSH account. The service account then cannot create files in the data root.

**Evidence**:

- Reproduction used a new named volume, no network, no environment file, and a neutral test name for the SSH account. The container log showed `bash: line 1: /app/data/metrics_gateway.log: Permission denied`, then `the metrics gateway exited with status 1`. The container exited with status 1.
- After that start, the data root belonged to UID 1001 with mode 755. Its group stayed `misthelper` (GID 1000). The file `ssh.log` had mode 664.
- A probe as UID 1000 (the service account) failed to create a file in the data root. The same probe appended to `ssh.log`, because the file has group write.
- A probe as UID 1001 (the SSH account) created a file in the data root.
- The three services run through `su misthelper`. `start.sh` assigns the data root to the SSH account in the step that creates that account.

**Rationale**: The symptom and the ownership state agree. The repair must give the service account write access to the data root. It must not give write access to other users.

## 2. Alternatives considered

| Alternative | Decision | Reason |
| - | - | - |
| Keep the owner change and grant write access by `chmod -R 777` | Rejected | The constitution and the operator guide forbid it. It exposes the data to every account. |
| Run the three services as the configured SSH account | Rejected | The service identity changes. The launch lines, the control socket paths, and the tests assume the account `misthelper`. |
| POSIX default ACLs on the data root for the SSH account | Rejected | The image does not install the `acl` package. Applying ACLs to existing content needs a recursive walk, and issue #3138 measured minutes of delay on a large data folder. |
| Recursive owner or group change over the data root | Rejected | Same walk cost as above. |
| Shared group with the set-group bit, group write, and a 0002 umask | Accepted | Two accounts share one group. No mode is wider than the group. No walk is needed. |

## 3. Shared group identifier

**Decision**: Create the group `misthelper-data` with GID 1500 in the image. Add the service account to it at build time. Add the configured SSH account to it at startup.

**Rationale**: A pinned identifier keeps the group number of each file stable across rebuilds. The repository already pins the account and the group to 1000 for the same reason. The identifier 1500 is free in the base image. The command `getent group 1500` printed no entry. The first automatic user identifier after the pinned account is 1001. The SSH account receives 1001 as its own primary group, so the shared group cannot collide with it.

**Alternative**: An automatic system group was rejected. A rebuilt image can assign a different number, and files that an earlier start created would keep the old number.

## 4. Umask for the services and for the session

**Decision**: Set `umask 0002` in the startup script before the first service launch. Set the same umask at the top of the session script.

**Evidence**: A probe on the base image printed `root umask: 0002` and then `misthelper umask: 0002`. So `su` keeps the umask of its parent process.

**Rationale**: The launch lines stay unchanged. Three guard tests read those launch lines exactly. Changing their prefix would require weakening those guards. One umask line also covers every service that starts later.

## 5. Shared top-level files

**Decision**: The helper gives the shared group and group write to each regular file directly in the data root. It does not change the owner of those files.

**Rationale**: Both accounts write the product database, the product logs, and the top-level exports. A file that an earlier start created has no set-group inheritance. The helper lists the top level only, so it never descends into a subfolder.

## 6. Per-host log folder and session folder

**Decision**: The helper sets the owner of an existing `per-host-logs` directory to the configured SSH account. It does the same for an existing session directory, which defaults to `/app/sessions`. Neither change recurses.

**Evidence**: The product creates the per-host log folder with owner-only mode 0700 and re-applies that mode on every write. See `src/operations/execution/ssh/ssh_runner.py` at line 287 and `src/operations/execution/ssh/batch/interactive_batch_executor.py` at line 221. The product writes a new timestamped file for each run. So an owner change on the directory is enough. The web portal does not reference the SSH batch code. The operator guide and the architecture diagram name `/app/sessions/` as the per-connection folder. The session script writes to `/tmp` by default, so the name is historical. The helper keeps the owner handling for compatibility and takes the path from `MISTHELPER_SESSION_DIRECTORY` for tests.

**Rationale**: The owner-only policy stays in force. The change keeps the behavior of the former startup step for these two directories, without a recursive walk.

## 7. Product files with explicit modes

**Evidence**: The product sets explicit modes only on its private folders and on its credential and lock files. The product log handler does not change the mode of `script.log`. The database and the exports use the umask of the writer. A group-writable umask therefore reaches them.

## 8. Failure policy and the report

**Decision**: A failed step prints one named warning line, and the container still starts. An invalid account or group name stops the helper before any change. The report never prints the configured account name.

**Rationale**: The startup script already uses this policy for its other steps. A container that cannot apply one step still starts, and it names the fault for the operator.

## 9. Host shares

**Decision**: On Windows and macOS, an owner or mode change may not reach a host share. The helper reports the failed step. The specification states this as an assumption.

## 10. Known limits

- A subfolder that an earlier start created keeps its owner and mode. A new subfolder inherits the shared group, because the data root has the set-group bit.
- The helper does not change any private folder that the product creates with owner-only mode.
