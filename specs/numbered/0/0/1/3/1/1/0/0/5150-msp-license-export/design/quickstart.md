# Quickstart: MSP organization license history export

## Set up the environment

```powershell
uv run --no-project --python 3.15.2 python scripts/bootstrap_worktree.py
.venv\Scripts\Activate.ps1
```

Run every Python command with `.venv\Scripts\python.exe`.

## Run the CLI export

1. Start `.venv\Scripts\python.exe MistHelper.py`.
2. Choose menu 238.
3. At the mode prompt, enter `2` for organization history. This choice works for every MSP grant count.
4. Press Enter to keep every organization, or type numbers to deselect.
5. Check the preview. Confirm the names.
6. Press Enter for all formats, or type `json`, `yaml`, or `csv`.
7. Type `YES` to confirm the export.
8. Open the files that the console names. They are in `data/`.

Press Enter at the mode prompt to use the existing MSP path.

## Run the portal page

1. Start the web portal with the usual command.
2. Open `/operations`.
3. Choose menu 238 to open the license history page.
4. Deselect organizations, then choose Export.
5. Download each format from the result list.

## Run the local gates

Run the gates for the changed files. The `Expected result` column matches `plan.md`.

| Gate | Command | Expected result |
| - | - | - |
| Compile | `.venv\Scripts\python.exe -m py_compile <changed files>` | No output |
| Lint | `.venv\Scripts\python.exe -m ruff check <changed files>` | `All checks passed` |
| Format | `.venv\Scripts\python.exe -m black --check <changed files>` | No change needed |
| Types | `.venv\Scripts\python.exe -m mypy <changed packages> --config-file pyproject.toml` | `Success` |
| Unit and integration | `.venv\Scripts\python.exe -m pytest tests/unit/licensing_history tests/integration/web_portal/licensing_comparison tests/unit/export/test_msp_license_exporter.py -q` | All pass |
| Browser | `.venv\Scripts\python.exe -m pytest tests/e2e/web_portal/licensing_comparison -q` | All pass when Playwright runs |
| SDK compatibility | `.venv\Scripts\python.exe -m pytest tests/integration/test_mistapi_sdk_compatibility.py -q` | All pass |
| Complexity | `radon cc src/interfaces/portals/licensing_comparison/export -j \| complexity-gate --max 10` | No block above 10 |
| Security lint | `bandit -c pyproject.toml -r src/interfaces/portals/licensing_comparison/export -q` | No finding |
| Docstrings | `pydocstyle <changed files>` and `interrogate <changed files> --fail-under 90` | No violation |
| Symbols | `symbol-diff --base origin/main <changed existing file>` | `no module-level name changed` |
| STE | `ste-linter --config .ste-linter.toml --min-score 80 <changed Markdown files>` | Each file 80 or above |
| Portal registry | `.venv\Scripts\python.exe -m pytest tests/guardrails/test_portal_operation_coverage.py -q` | All pass |

Record each command and its result in the final report. Do not record a gate as passed when it did not run.

For focused coverage, use a filesystem source path with `--cov=src\interfaces\portals\licensing_comparison\export\history`.
Do not use the dotted package name. Coverage can initialize its native dependencies twice before test collection.
