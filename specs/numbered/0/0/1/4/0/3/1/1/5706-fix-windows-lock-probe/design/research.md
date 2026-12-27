# Research: Windows Lock Probe Fix (Issue 5706)

## Evidence from the reproduction

Environment: Windows 11, Python 3.15.2, the worktree `.venv`, commit `a91813280`.

- Reproduction: `test_native_workers_route_poll_and_apply_without_false_interruption` fails at `test_manager.py:114`, which is the second `apply` inside `pytest.raises`. The stack runs through `_remote_token`, `read_all`, `JobDocuments.read`, and `FileAccess.hold`, and it stops at `stream.read(1)` in `ownership/__init__.py:60`.
- Reproduction: `test_shared_writer_lock_refuses_overlap_and_releases_after_process_exit` fails at `test_manager.py:204`. The stack runs through `TargetWrites.hold` and stops at `stream.read(1)` in `ownership/targets.py:35`.
- Both stacks match issue 5706 line for line.

Lock trace. A `sitecustomize.py` file in `files/lock-trace/` logs each `msvcrt.locking` call and each open of a lock or record file, with pid, thread, and resolved path. It loads only when the `MISTHELPER_LOCK_TRACE` variable names a log file. It lives outside the repository.

- Test 1 (`test_native_workers_route_poll_and_apply_without_false_interruption`): the owning worker, pid 56328, took `LK_LOCK` on `<job>.json.access` at 1798381847.085523 in an HTTP handler thread. That thread handled the relayed apply. The test process, pid 102220, opened the same lock file at 1798381847.112712 and never reached a `locking` call. The probe failed in that gap.
- Test 2 (`test_shared_writer_lock_refuses_overlap_and_releases_after_process_exit`): the writer process, pid 81804, took `LK_NBLCK` on `.writer-locks/<digest>.lock` at 1798381890.957625. The test process, pid 88708, opened the same file at 1798381890.968210 and never reached a `locking` call.

Primitive check. `files/lock-trace/primitive_check.py` ran on this workstation:

- A: a non-blocking lock past the end of an empty file succeeds.
- B: the lock owner writes its own locked byte successfully.
- C: a second handle reads a byte that another handle holds, and the read raises `PermissionError` with errno 13.
- D: a second handle takes `LK_NBLCK` while the lock is held, and the call raises `OSError` with errno 13.
- E: a second handle takes `LK_LOCK` and succeeds after 1.01 seconds.
- F: after the owner closes its handle, a read returns the marker byte.

Vendor documentation agrees. The `LockFile` documentation says that a locked region can extend beyond end of file, and that a second handle cannot access the locked region until the lock is released. The `_locking` documentation says that `LK_LOCK` retries every second and fails after 10 attempts, and that `LK_NBLCK` fails at once.

## Decisions

### R-1: Take the native lock before any byte read

- **Decision**: Both helpers take the native lock before they read or write any byte.
- **Rationale**: The read is the operation that fails on a byte that another handle holds. Taking the lock first removes the failing read from both paths.
- **Alternatives considered**: Catch `PermissionError` and retry. This hides real contention and adds a loop. Remove the probe and write the marker byte unconditionally. This fails whenever another handle holds byte 0.

### R-2: Transaction readers wait

- **Decision**: `FileAccess.hold` uses `LK_LOCK` on Windows.
- **Rationale**: The POSIX branch uses `flock(LOCK_EX)`, which waits for the holder. `LK_LOCK` gives the same meaning on Windows.
- **Alternatives considered**: A loop around `LK_NBLCK`. This adds code and gives the same result. `LockFileEx` with block-on-fail. The `msvcrt` module does not expose it.

### R-3: Organization writers refuse at once

- **Decision**: `TargetWrites.hold` keeps `WorkerLock.acquire`. That method uses `LK_NBLCK` on Windows and `LOCK_NB` on POSIX.
- **Rationale**: The refusal message tells the operator to prepare again after the other writer finishes. A waiting writer would hide an active writer and could stall the portal.
- **Alternatives considered**: A blocking wait. This hides overlapping writers and can hold a web request for a long time.

### R-4: Create the marker byte after the lock, based on size

- **Decision**: `WorkerLock.mark` writes `b"1"` only when `os.fstat` reports size zero, and only after the caller holds the lock. It seeks to byte 0 first.
- **Rationale**: A write to a byte that this handle has locked is allowed. A size check reads no byte. Writing under the lock closes the race in which two writers both see an empty file.
- **Alternatives considered**: Keep `read(1)`. This keeps the root cause. Write unconditionally. This fails when another handle holds byte 0.

### R-5: Keep the marker byte

- **Decision**: The one-byte marker stays part of the lock file format.
- **Rationale**: Existing lock files already carry the marker, and removing it would change the on-disk format with no benefit to this fix. Primitive A shows that locking past end of file works, so the marker no longer serves locking. Removing it is a possible follow-up, and it is not part of this fix.
- **Alternatives considered**: Remove the marker now. This changes existing files and widens the scope.

### R-6: Keep release on close

- **Decision**: The code does not add an explicit `LK_UNLCK`. The lock is released when the descriptor closes, as it is today.
- **Rationale**: The traces show no stale lock after a close. An explicit unlock would change the release order without evidence that it is needed.
- **Risk**: Microsoft notes that the operating system can lag when it releases a lock after a close. `LK_LOCK` tolerates the lag. `TargetWrites` uses `LK_NBLCK`, so a lag right after a writer exits could refuse a new writer. The 20-run check in SC-001 measures this risk. If the check fails, a follow-up adds an explicit unlock.

### R-7: Regression tests use two handles in one process

- **Decision**: Two regression tests create two handles in one process. One test uses a thread for the transaction lock. The other uses a nested `with` for the organization lock.
- **Rationale**: Primitives C and D show that two handles in one process conflict on Windows. Each test fails on Windows before the fix. Each test finishes in under two seconds and needs no spawned process.
- **Alternatives considered**: Use only the spawned-process tests. Those tests already fail, they run slowly, and they do not isolate the probe.

### R-8: Logging

- **Decision**: Each lock wait or request writes an info line before it. Each successful acquisition writes a debug line after it. The lines name the lock record file only.
- **Rationale**: Constitution Principles V through VII require these lines. A lock record name is a digest or a job identifier. It exposes no organization identifier and no secret.

### R-9: Feature pointer

- **Decision**: `.specify/feature.json` names this record while the workflow runs. Before commit, the file returns to its committed value, `specs/numbered/0/0/1/3/0/1/1/0/5030-msp-picker`.
- **Rationale**: The repository rule forbids committing a change to another owner's tracked feature pointer.

### R-10: Scope

- **Decision**: The change does not touch `backup.py`, the integration tests, the POSIX code path, or any lock timeout. A hold that lasts longer than about 10 seconds stays an operating-system error. The spec records that edge case.
- **Rationale**: The issue asks for the root cause only. Issue 5705 owns the backup path.
