# Quickstart: Validate the Shell Batch Stop Fix

**Feature**: [spec.md](../spec.md) | **Plan**: [plan.md](../plan.md)

This guide lists the validation steps and their expected results. Run each command from the repository root. Each command uses the worktree virtual environment. Sections 6 and 7 record the actual outcome of each run.

## 1. Prerequisites

- The worktree `.venv` exists. It was created with `uv run --no-project --python 3.15.2 python scripts/bootstrap_worktree.py --public-lock-index`, because the configured index did not match `uv.lock`.
- The browser tests are not part of this validation.
- No `MIST_APITOKEN` or `MIST_API_TOKEN` value is needed. The tests use the loopback fake cloud.

## 2. Reproduce the defect before the fix

```powershell
.venv\Scripts\python.exe -m pytest tests\unit\websocket_streams\live\sessions\test_ws_session_manager.py -k "refused_shell_batch or child_outcome_closes" -q
```

Expected before the fix: the refused cases fail, because the parent batch is not `failed` within 5 seconds (its poller waits for the 30-second initial deadline). The history cases fail, because the terminal history stays open after the child outcome.

## 3. Verify the fix

Run the same command after the fix.

Expected after the fix: every case passes. Each refused case finishes in a few seconds.

## 4. Verify the focused modules

```powershell
.venv\Scripts\python.exe -m pytest tests\unit\websocket_streams\live\sessions\test_ws_session_manager.py -q
.venv\Scripts\python.exe -m pytest tests\unit\websocket_streams\web\test_hardware_native_acceptance.py -q
```

Expected: every test passes, with no changed expectation. The first module covers the batch shell and hardware batch paths. The second covers the native hardware collection and the successful batch shell paths.

## 5. Verify the record and changelog guards

```powershell
.venv\Scripts\python.exe -m pytest tests\guardrails\test_spec_route_contract.py tests\guardrails\test_process_folder_structure.py tests\guardrails\test_specify_gitignore_keeps_feature_json.py tests\guardrails\test_changelog_fragment_policy.py -q
```

Expected: every test passes. The record and the changelog fragment follow the managed route and the fragment naming rule.

## 6. Local gates and results

Each row lists the gate, the command, the expected result, and the recorded result.

| Gate | Command | Expected result | Result |
| - | - | - | - |
| Compile | `.venv\Scripts\python.exe -m py_compile <changed .py files>` | No output | Pass. Exit 0. |
| Compile (constitution) | `.venv\Scripts\python.exe -m py_compile MistHelper.py` | No output | Pass. Exit 0. |
| Lint | `.venv\Scripts\python.exe -m ruff check <changed .py files>` | `All checks passed` | Pass. `All checks passed!` |
| Format | `.venv\Scripts\python.exe -m black --check <changed .py files>` | No file needs a change | Pass. `2 files would be left unchanged.` |
| Types | `.venv\Scripts\python.exe -m mypy src/ MistHelper.py wsgi.py scripts/mist_ideas_analyzer_pkg/__init__.py scripts/mist_ideas_distiller_v2_pkg/__init__.py --config-file pyproject.toml` | `Success` | Pass. `Success: no issues found in 1126 source files`. Exit 0. |
| Complexity | `.venv\Scripts\radon.exe cc src\mist\realtime\websocket_streams -j` piped to `complexity-gate --max 10` | No block above 10 | Pass. `All functions within complexity threshold.` Exit 0. |
| Security lint | `.venv\Scripts\bandit.exe -c pyproject.toml -r src\mist\realtime\websocket_streams -q` | No finding | Pass. Exit 0. |
| Code quality (file) | `.venv\Scripts\pylint.exe src\mist\realtime\websocket_streams\live\sessions\manager\factory.py --fail-under=9.5` | Score 9.5 or above | Not met for this file alone. Score 9.22. The file scored 9.23 before the change, so the file was already below 9.5. The gate runs over `src/`, as the next row shows. |
| Code quality (gate) | `.venv\Scripts\pylint.exe src/ --fail-under=9.5` | Score 9.5 or above | Pass. `Your code has been rated at 9.91/10`. Exit 0. |
| Dead code | `.venv\Scripts\vulture.exe src/ MistHelper.py wsgi.py web_portal --min-confidence 70` | No finding | Pass. Exit 0. |
| Docstrings | `.venv\Scripts\pydocstyle.exe` and `.venv\Scripts\interrogate.exe` on `factory.py` | No violation, coverage 90 percent or above | Pass. pydocstyle exit 0. Interrogate `100.0%` over 75 nodes. |
| Symbols | `.venv\Scripts\symbol-diff.exe --base origin/main <changed .py file>` | `no module-level name changed`, exit code 0 | Pass for `factory.py` and the test module. Both report `Found 0 lost and 0 added names`. |
| Coverage | `.venv\Scripts\python.exe -m pytest tests\unit\websocket_streams\live\sessions tests\unit\websocket_streams\web\test_hardware_native_acceptance.py -q --cov=src\mist\realtime\websocket_streams\live\sessions --cov-report=term-missing` | The changed module appears in the report. The 80 percent gate runs in the CI coverage shards. | Pass. `123 passed`. Sessions package `92.93%`. `factory.py` at `88%` for this focused run. The new `_close_terminal` lines (718, 721 to 727) are covered. |
| STE | `.venv\Scripts\ste-linter.exe --config .ste-linter.toml --min-score 80 README.md AGENTS.md .github/copilot-instructions.md CLAUDE.md documentation\ASD-STE100_writing-guide.md` | Each file scores 80 or above. README.md changed, so the gate applies. | Pass. Exit 0. |
| Test quality | `.venv\Scripts\test-quality-analyzer.exe --gate` with the arguments in `AGENTS.md`, run after the local commit | `gate: 0 new findings vs baseline` | Pending. It runs after the commit. |
| Guards | Section 5 | Every guard passes | Pass. `80 passed, 2 skipped`. The two skips are existing markers. |
| Menu reference | Not applicable | This change adds no menu operation. | Not applicable. |
| Safe sweep | Not applicable | `--test` skips the `websocket` category, and this change adds no menu operation. | Not applicable. |
| Dependency audit | Not applicable | No dependency manifest changes in this change. | Not applicable. |

## 7. Results log

Record each run here with its exact command and its summary line.

| Step | Command summary | Result |
| - | - | - |
| 2 | Reproduction before the fix, on the unmodified `factory.py` | `5 failed, 32 deselected, 1 warning in 26.59s`. The refused cases report `connecting` instead of `failed`. The history cases report `closed=False`. |
| 3 | Regression after the fix | `5 passed, 32 deselected, 1 warning in 6.44s` |
| 4 | Sessions module | `37 passed, 1 warning in 2.94s` |
| 4 | Hardware acceptance module | `42 passed, 1 warning in 22.46s` |
| 5 | Guards (section 5) | `80 passed, 2 skipped, 1 warning in 174.35s` |
| 6 | Coverage run (section 6) | `123 passed, 1 warning in 7.74s` |
