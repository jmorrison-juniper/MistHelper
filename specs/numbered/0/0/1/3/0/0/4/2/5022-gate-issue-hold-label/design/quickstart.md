# Quickstart: Validate the Hold Label

**Feature**: [spec.md](../spec.md)
**Research**: [research.md](research.md)
**Contract**: [hold-label input](contracts/reusable-quality-gate-issues-hold-label.md)

This guide checks the change in misthelper-devtools first. Then it checks the MistHelper pin. Run each command from the root of the repository named in its step.

## Prerequisites

- Git, the GitHub CLI signed in as `jmorrison-juniper`, and Python 3.13.
- A checkout of `misthelper-devtools` at `main`, which includes release v0.6.6.
- `actionlint` version 1.7.12. CI uses this version.
- Linux with bash 4 and `jq` version 1.7 or later, for the behavior check in step 4. CI runs it on Ubuntu.

## 1. Prepare the devtools environment

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

## 2. Run the guard tests

```powershell
python -m pytest tests/test_shared_workflow_guards.py -q
```

Expected: every test passes. On Windows and macOS, the class `TestQualityGateHoldBehavior` skips.

## 3. Lint the workflow

```powershell
actionlint .github/workflows/reusable-quality-gate-issues.yml
```

Expected: no output.

## 4. Run the behavior check

The check is the class `TestQualityGateHoldBehavior` in `tests/test_shared_workflow_guards.py`, from devtools PR #106. It runs the `sync-issues` script under Linux bash, with a stub `gh` command and the real `jq`. Run it on Linux:

```bash
python -m pytest tests/test_shared_workflow_guards.py -k HoldBehavior -q
```

Expected: 10 passed. Windows and macOS skip the class, because the script needs bash 4 and `jq`. CI runs the class on Ubuntu.

| Row | Case | Spec reference | Expected result |
| - | - | - | - |
| 1 | Held issue stays open on a main run | US1 scenario 1, SC-001 | No close call. The log names the hold label. |
| 2 | Held issue stays open on a pull request run | US1 scenario 2 | No close call. |
| 3 | Label match ignores case | FR-001 | No close call. |
| 4 | Repository name keeps a labeled issue open | FR-002 | No close call. The log names the repository name. |
| 5 | Repository name replaces the default name | FR-002 | One close call. |
| 6 | Empty name disables the hold | FR-002, VR-03 | One close call. |
| 7 | Unheld issue of a merged pull request closes | US2 scenario 1, SC-002 | One close call. A removed label gives this result. |
| 8 | Unheld issue of an open pull request stays open | US2 scenario 2 | No close call. |
| 9 | Failing gate with a held issue opens no new issue | US3, FR-004 | No create call. |
| 10 | Held issue that a person closed is not touched | Edge case: a person closes a held issue | No close call and no create call. |

Earlier release: a repository that keeps v0.6.5 keeps closing held issues until it upgrades. Run the same ten cases against the v0.6.5 workflow, commit `00ba0e5`. Rows 1 to 4 fail, and rows 5 to 10 pass.

Local check (2026-12-08): on Windows, the class ran with its platform skip removed for that run only. It passed ten cases with v0.6.6, and four failed with v0.6.5.

## 5. Check the prose of the guide

```powershell
ste-linter --config .ste-linter.toml --min-score 80 docs/tooling-guide.md
```

Expected: the file reports `PASS` with a score of at least 80. The output shows `dictionary: used`.

## 6. Run the local gates for the devtools change

```powershell
python -m ruff check .
python -m black --check .
python -m mypy -p misthelper_devtools --config-file pyproject.toml
python -m pytest
```

Expected: `All checks passed!`, `N files would be left unchanged`, `Success: no issues found`, and no failing test. Devtools PR #105 fixed the two tests that failed on Windows.

## 7. Verify after the merge

1. The MistHelper pull request for issue #5022 pins the v0.6.6 commit in `.github/workflows/ci.yml`.
2. The `hold` label exists in MistHelper and it is on issue #5015.
3. Issue #5015 stays open after the next passing run on `main`.
