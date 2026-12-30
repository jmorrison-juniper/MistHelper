# Tasks: SSH Shell Execution Runtime Package

## Move and update the package

- [x] Move `shell_execution/` under `ssh/runtime/` with `git mv`.
- [x] Update runtime imports, test imports, mock targets, and the T013b path comment.
- [x] Preserve `ShellExecutor` and `_CollectState` without wrappers or aliases.

## Add verification records

- [x] Add the exact old-to-new paths to the symbol-preservation guard.
- [x] Add focused SSH and runtime structure checks with invalid-layout tests.
- [x] Add the issue-specific changelog fragment.

## Validate and commit

- [x] Run focused tests and required quality gates.
  The pull request records 192 passed SSH tests, and each check passed. Proof: PR #4110.
- [x] Commit with `Closes #4002` and the Copilot co-author trailer.
  The squash commit `e0dc054d7` holds the link and the trailer. Proof: PR #4110.
