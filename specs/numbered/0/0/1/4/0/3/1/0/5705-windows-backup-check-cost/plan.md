# Implementation Plan: Windows Restore Verification Cost

**Spec**: [spec.md](spec.md)

## Summary

Make three approved source changes and one byte-identical digest change. Add regression tests that count calls and check behavior. Record before and after measurements. Add a test-specific budget only if the optimized scale test still exceeds 120 seconds.

## Technical Context

- Language: Python 3.15. Windows-only code uses ctypes and the Windows API through the Windows branch.
- Affected modules: `src/operations/execution/firmware_policy/recovery/backup.py` and `src/operations/execution/firmware_policy/recovery/workflow.py`.
- Test homes: existing unit and integration tests named in `tasks.md`.
- No new dependency. No change to `mistapi` use.

## Design

### Windows library pair (FR-001, FR-002)

- Add a class that loads kernel32 and advapi32 once per process on Windows.
- The class configures argument types and return types once, when it loads.
- The ACL reader, SID conversion, process token, and reparse-point open use the pair.
- Keep every Windows call and every check. Only the library construction moves out of the per-call path.

### Restore write order (FR-003 to FR-006)

- Remove the source freshness check before the settings read in `RestoreWorkflow._write`.
- Keep the source freshness check after the settings read and the recovery proof check before the write.

### Digest encoding (FR-007)

- `PolicyBackup.digest` encodes each record with `JSONEncoder.encode`, which uses the C encoder for dictionaries and lists.
- The former method joined `iterencode` chunks. The output bytes match for the JSON types that backups hold.
- A regression test compares both methods on representative records, including the large payload.

### Tests (FR-008)

- Library pair: simulate the Windows branch and count constructions.
- Verification counts: wrap `BackupAccess.verify` and `BackupAccess.handle_identity` around each `_write` call.
- Behavior: change the source during the settings read, then assert no write for that target.
- Digest: compare the new method with the former chunked method.

### Timing evidence and budget (FR-009, FR-010)

- Measure uninstrumented runs before and after each change.
- Add a test-specific marker only after the optimized measurement shows that the test still needs more than 120 seconds.

## Investigated Options Not Implemented

| Option | Result | Reason not implemented |
| --- | --- | --- |
| Share one ACL result between writes | Rejected by coordinator | A reused security result can hide a later access change. |
| Share the directory check between the two checks before a write | Rejected by coordinator | Same risk as sharing ACL results. |
| Replace the expected-record digest in `PolicyBackup.verify` with a type-sensitive walk | Possible with a proof obligation | Saves about six digests after the encoder change. Needs an equivalence proof for every JSON type first. |
| Remove the duplicate verifications after `save` in `back_up` | Possible | Removes checks from the proof path. Not implemented without approval. |
| Reuse parsed content across boundary checks by handle identity | Possible | The apply boundary would trust change time instead of content. Not implemented. |
| Write backups with a chunked JSON writer | Possible | Changes the file writer. Not required for the timeout measurement. |

## Verification

- Focused tests: named in `tasks.md`.
- Gates: compile, ruff, black, mypy, bandit, radon, pylint, vulture, pydocstyle, interrogate, symbol-diff for changed Python files, and the test-quality analyzer after the commit.
- Scale test: one uninstrumented run after the library and write-order changes. One more after the digest change.

## Constitution Check

- Keep the checks. This plan removes no check except the duplicate source check named in FR-005.
- Inline comments and action logs follow `AGENTS.md` on every new executable line.
- STE applies to all new prose.
