# Data Model: Lock-Bearing Records (Issue 5706)

Scope: the private files that the lock helpers protect. The fix changes only the order of lock and marker steps. It changes no field, no state, and no path.

## Job Status Record (context only)

This fix changes no field of this record. No task cites its fields.

- **Location**: `<data>/.firmware-policy-backups/.portal-jobs/<job_id>.json`
- **Identity**: `job_id`, a UUID4 string. The file name must equal `<job_id>.json`.
- **Fields**: `job_id`, `owner` (digest), `worker`, `kind`, `state`, `progress`, `rows`, `preview`, `result`, `error`, `failure_stage`, and `updated_at`.
- **States**: `queued`, `preparing`, `ready`, `applying`, `complete`, `partial`, `failed`, and `interrupted`.
- **Read rule**: Verify private access, take the transaction lock, then open and parse the file.
- **Write rule**: Take the transaction lock, write a staging file, flush and fsync it, replace the record, and verify the result.

## Progress Record

- **Location**: `<data>/.firmware-policy-backups/.portal-jobs/<job_id>.progress`
- **Rules**: The same read and write rules as the job status record.

## Transaction Lock Record

- **Location**: A `.access` file beside each job status record or progress record. Examples are `<job_id>.json.access` and `<job_id>.progress.access`.
- **Content**: One byte, `1`. Byte 0 is the lock anchor.
- **Acquisition**: Blocking. Windows uses `LK_LOCK`, and POSIX uses `flock(LOCK_EX)`. A holder that already exists makes the caller wait for up to 10 attempts, one second apart. After that, the call fails with an operating-system error.
- **Marker rule**: The marker byte is written only while the caller holds the lock, and only when the file size is zero.
- **Created by**: The first holder. It opens with read-write access and creates the file with mode 0600.
- **Validation**: A private regular file with one link. `BackupAccess.verify` checks it before the lock step. It must not be a symbolic link or a reparse point.

## Organization Writer Lock Record

- **Location**: `<data>/.firmware-policy-backups/.writer-locks/<digest>.lock`. The digest is the SHA-256 of `<cloud>:<organization>`, so the name exposes no identifier.
- **Content**: One byte, `1`.
- **Marker rule**: The marker byte is written only while the caller holds the lock, and only when the file size is zero.
- **Acquisition**: Non-blocking. Windows uses `LK_NBLCK`, and POSIX uses `flock(LOCK_EX | LOCK_NB)`. A held record raises `PolicyError` with the active-writer message.
- **Multiple organizations**: Requests acquire records in sorted order inside one `ExitStack`. A refusal releases every record that the request already took.
- **Validation**: A private regular file with one link. `BackupAccess.verify` checks it after the open and before the lock step.

## Ordering Invariants

1. The private access check (`BackupAccess.verify`) runs at the same point as before. For a transaction lock, it runs before the lock step. For an organization writer lock, it runs after the open and before the lock step.
2. The lock step runs before any byte read or marker write. This invariant is new.
3. The marker write runs only after the lock step, and only for an empty record. This invariant is new.
4. The lock releases when the descriptor closes. This behavior is unchanged.
