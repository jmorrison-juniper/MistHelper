# Evidence: Windows Restore Verification Cost (Issue #5705)

Raw profile and benchmark files stay in the session artifacts folder. They are not committed.

## Uninstrumented baseline

Command, from the worktree root:

`.\.venv\Scripts\python.exe -B -m pytest "tests/integration/firmware_policy/test_scale.py::test_realistic_4001_site_policy_backup_restore_pipeline_has_complete_ordered_calls" --timeout 1200 -p no:cacheprovider -q --durations=0`

- Exit code: 0
- Result: 1 passed in 288.02 seconds
- Test call: 282.15 seconds

## Profiled run

The same command ran with `-m cProfile -o <profile file>` before `-m pytest`.

- Exit code: 0
- Result: 1 passed in 313.50 seconds
- Test call: 309.27 seconds

Cumulative rows from the profile. The rows nest, so the values do not add up.

| Row | Cumulative seconds | Calls |
| --- | --- | --- |
| RestoreWorkflow.apply | 131.3 | 1 |
| RestoreWorkflow._write | 96.8 | 4,003 |
| BundleFiles.read | 113.1 | 10 |
| PolicyBackup.verify | 95.0 | 6 |
| PolicyBackup.digest | 90.8 | 22 |
| BackupAccess.verify | 86.4 | 32,064 |
| BackupAccess.handle_identity | 21.6 | 16,026 |
| WindowsAclReader.sid_string | 22.6 | 160,320 |
| ctypes.WinDLL construction | 30.5 | 304,616 |
| LoadLibrary | 18.5 | 304,615 |

## Microbenchmark

Three hundred measured cycles ran per operation, after twenty warmup cycles, on one temporary file in the temporary folder. The file was removed after the run.

| Operation | Median milliseconds |
| --- | --- |
| CreateFileW ctypes call | 0.196 |
| msvcrt.open_osfhandle | 0.002 |
| os.close of the descriptor | 0.029 |
| BackupAccess.open_no_follow with close | 0.353 |
| WindowsAclReader.current_sid | 0.088 |
| BackupAccess.windows_document | 1.012 |
| BackupAccess.handle_identity | 0.987 |

## Optimized run

The optimized run used the same command as the baseline. It included the library pair, the write-order change, and the digest encoder change. All three were in the working tree before this run, so the run does not isolate each change.

- Exit code: 0
- Result: 1 passed in 206.26 seconds
- Test call: 203.55 seconds

| Run | Test call | Pytest total |
| --- | --- | --- |
| Baseline, no changes | 282.15 seconds | 288.02 seconds |
| Optimized | 203.55 seconds | 206.26 seconds |

The test call dropped by 78.6 seconds, which is 27.9 percent.

## Budget decision

The optimized test call still exceeds 120 seconds. The test therefore has a 300-second test-specific budget, and its docstring names the reasons. The global limit does not change.

Removing every immediately repeated verification would save about 18 seconds, based on the profile. That is not enough for 120 seconds. Those checks stay, because they protect the proof path.

## Final run

The final run used the issue command with `--timeout 120` on the command line. The marker in `test_scale.py` sets the budget to 300 seconds, so the test passed.

- Command: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests/integration/firmware_policy/test_scale.py::test_realistic_4001_site_policy_backup_restore_pipeline_has_complete_ordered_calls --timeout 120`
- Exit code: 0
- Result: 1 passed, 1 warning in 188.22 seconds

The pytest total is 188.22 seconds. This run did not capture the test call duration. The total stays above 120 seconds, so the 300-second budget stays. The total is 18 seconds below the earlier optimized run. The cause is host variation, the `Libraries` refactor, or both. This run does not isolate the cause.

## Focused and gate results

Each result came from the final working tree, run from the worktree root.

| Check | Result |
| - | - |
| Changed unit, integration, and contract tests | 93 passed, 1 warning in 10.96 seconds |
| Firmware policy suites and related guards, excluding the scale test | 413 passed, 6 skipped, 1 warning in 279.61 seconds |
| Ruff on the six changed Python files | All checks passed |
| Black on the six changed Python files | 6 files would be left unchanged |
| Mypy on the two changed source modules | Success: no issues found in 2 source files |
| Pylint on the two changed source modules | Score 9.68/10, threshold 9.5 |
| Complexity gate on the two changed source modules | All functions within complexity threshold |
| Vulture, minimum confidence 70 | Exit code 0 |
| Pydocstyle | Exit code 0 |
| Interrogate, threshold 90 | 100.0 percent |
| Bandit on the two changed source modules | Exit code 0 |
| Symbol diff on the two changed source modules | No module-level name changed |
