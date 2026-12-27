# Quickstart: Validate Issue 5706 on Windows

Use this guide after the fix. Each step names the expected result. If a step fails, stop. Record the full output in the pull request.

## Prerequisites

- Windows 11 with the worktree `.venv`. Run `python scripts/bootstrap_worktree.py --public-lock-index` if the environment is missing.
- Python 3.15.2 in `.venv`.
- Run each command from the worktree root.

## 1. Compile the changed modules

```powershell
.\.venv\Scripts\python.exe -m py_compile web_portal\routes\firmware_policy\jobs\ownership\__init__.py web_portal\routes\firmware_policy\jobs\ownership\targets.py
```

Expected: no output and exit code 0.

## 2. Run the four regression tests

```powershell
.\.venv\Scripts\python.exe -m pytest tests\unit\prod_readiness\operations\execution\firmware\policy_jobs\test_manager.py -k "transaction_lock_waits or organization_writer_lock_refuses or releases_organizations or marker_byte" --timeout 120 -q -p no:cacheprovider
```

Expected after the fix: 4 passed. Before the fix on Windows, the two original regression tests and the in-process tests fail with `PermissionError` (errno 13).

## 3. Run the two issue tests

```powershell
.\.venv\Scripts\python.exe -m pytest tests\unit\prod_readiness\operations\execution\firmware\policy_jobs\test_manager.py -k "native_workers_route_poll_and_apply or shared_writer_lock_refuses" --timeout 120 -q -p no:cacheprovider
```

Expected: 2 passed. Before the fix, both fail with `PermissionError` at `stream.read(1)`.

## 4. Run the full policy job folder

```powershell
.\.venv\Scripts\python.exe -m pytest tests\unit\prod_readiness\operations\execution\firmware\policy_jobs --timeout 120 -q -p no:cacheprovider
```

Expected: 0 failed. Record the pass and skip counts.

## 5. Repeat the module 20 times (SC-001)

Run the step 4 command 20 times in a loop. Expected: every run reports 0 failed. If one run fails, stop and record that run.

## 6. Run the private storage and backup tests (SC-004)

```powershell
.\.venv\Scripts\python.exe -m pytest tests\unit\prod_readiness\operations\execution\firmware\policy\recovery tests\unit\prod_readiness\operations\execution\firmware\policy\changes -q -p no:cacheprovider --timeout 120
```

Expected: the same pass count before and after the change. Capture the baseline on `main` before the fix, and compare.

## 7. Run the e2e firmware job test

```powershell
.\.venv\Scripts\python.exe -m pytest tests\e2e\web_portal\test_firmware_jobs.py -q -p no:cacheprovider --timeout 300
```

Expected: 0 failed.

## 8. Confirm that protected paths did not change

```powershell
git diff --name-only origin/main -- src/operations/execution/firmware_policy/recovery tests/integration/firmware_policy
```

Expected: no output.

## 9. Confirm that the feature pointer is restored before commit

```powershell
git diff --name-only -- .specify/feature.json
```

Expected: no output at commit time.
