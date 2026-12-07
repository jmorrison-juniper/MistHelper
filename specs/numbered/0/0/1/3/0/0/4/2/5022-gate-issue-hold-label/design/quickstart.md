# Quickstart: Validate the Hold Label

**Feature**: [spec.md](../spec.md)
**Research**: [research.md](research.md)
**Contract**: [hold-label input](contracts/reusable-quality-gate-issues-hold-label.md)

This guide checks the change in misthelper-devtools first. Then it checks the MistHelper pin. Run each command from the root of the repository named in its step.

## Prerequisites

- Git, the GitHub CLI signed in as `jmorrison-juniper`, and Python 3.13.
- A checkout of `misthelper-devtools` on the branch `feat/101-gate-issue-hold-label`.
- `actionlint` version 1.7.12. CI uses this version.
- `jq` version 1.7 or later. The behavior check in step 4 needs it.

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

Expected: every test passes. Before the change, the new hold cases fail.

## 3. Lint the workflow

```powershell
actionlint .github/workflows/reusable-quality-gate-issues.yml
```

Expected: no output.

## 4. Run the behavior check

Extract the run script of the `sync-issues` job. Run it under bash with three inputs:
- A stub `gh` command. It records each call and returns canned JSON for the issue list and the pull request state.
- The real `jq` command.
- The environment variables that the workflow sets, such as `GITHUB_REF`, `EVENT_NAME`, `SCOPE`, `DEFAULT_BRANCH`, `HOLD_LABEL`, and `RESULTS`.

| Case | Run | Issue | Expected result |
| - | - | - | - |
| A | Main | Held. Its pull request is merged. | No `gh issue close` call. The log names the held issue. |
| B | Main | Not held. Its pull request is merged. | One `gh issue close` call for the issue. |
| C | Pull request | Held. Its title names this pull request. | No `gh issue close` call. |
| D | Main | Held, with the main title. The gate fails. | No `gh issue create` call. The log says the issue is open already. |
| E | Main | Held with the label `Hold`. Its pull request is merged. | No `gh issue close` call. The label match ignores case. |
| F | Main | Held with `hold`. `HOLD_LABEL` is empty. Its pull request is merged. | One `gh issue close` call. An empty value disables the hold. |
| G | Main | Held with `keep-open`. The repository sets `HOLD_LABEL=keep-open`. Its pull request is merged. | No `gh issue close` call. The log names `keep-open`. |
| H | Main | Labeled `hold` only. The repository sets `HOLD_LABEL=keep-open`. Its pull request is merged. | One `gh issue close` call. The default name no longer holds the issue. |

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

Expected: `All checks passed!`, `N files would be left unchanged`, `Success: no issues found`, and no new failing test. Two pytest failures already exist on `origin/main`. T033 lists them.

## 7. Verify after the merge

1. The MistHelper pull request for issue #5022 pins the v0.6.6 commit in `.github/workflows/ci.yml`.
2. The `hold` label exists in MistHelper and it is on issue #5015.
3. Issue #5015 stays open after the next passing run on `main`.
