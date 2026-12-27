# Quality Gates

The workflow is `.github/workflows/ci.yml`. It defines these job IDs on
2026-09-26.

`ruff`, `black`, `mypy`, `pytest_coverage_shards`, `pytest`,
`codeql_register_check`, `bandit`, `pip_audit`, `pylint`, `radon`, `vulture`,
`pydocstyle`, `interrogate`, `test_quality_gate`, `diagram_lint`,
`mermaid_lint`, `citation_lint`, `menu_reference_drift`, `speckit_task_audit`,
`exclusion_drift`, `playwright`, `ops_portal`, `ops_platform_pytest`,
`ops_platform_ruff`, and `quality_gate_issues`.

The workflow stages jobs with `needs`. It does not run every job in one
parallel group. `speckit_task_audit` and `exclusion_drift` are advisory because
they set `continue-on-error: true`.

The `misthelper-devtools` package supplies `test-quality-analyzer`,
`complexity-gate`, `check-citations`, and `speckit-task-audit`.
`requirements-dev.txt` pins that package to one commit.

The test quality baseline is `.github/test-quality-baseline.json`, and the
analyzer settings are `.github/test-quality-config.toml`. The
`test_quality_gate` job gives both files to each analyzer run. Without the
`--baseline` option, the command reads the copy inside the installed package,
and MistHelper cannot change that copy (issue #3422). Without the `--config`
option, the command reads the rule settings inside the installed package
(issue #3466). A change to either file makes the job check the whole suite.

To remove the entries for test files that no longer exist, run this command at
the repository root.

```text
test-quality-analyzer --prune-baseline --config .github/test-quality-config.toml --baseline .github/test-quality-baseline.json
```

To make the baseline hold the current findings and nothing else, use
`--write-baseline` instead of `--prune-baseline`. That command also removes each
entry that matches no current finding. Examine each new entry in the pull
request, because the gate stops reporting that finding.

An analyzer pin update can show findings that the earlier analyzer could not see.
Before you write the baseline, run the earlier analyzer with `--write-baseline`
on a copy of the baseline. Each entry that the new baseline removes must also be
absent from that copy. This proves that the update hides no current finding (issue #5108).

Warning: do not add `--roots` to either command, because that can delete most
of the baseline. Each command keeps only the entries for the files that it
scanned.

The analyzer writes `report.json` and `summary.md` into
`test_quality_analyzer_output/`. Git ignores that folder (issue #3421).

| Job ID | Tool or command | Current threshold |
|------|------|-----------|
| `ruff` | `ruff check .` | Zero violations under `pyproject.toml`. |
| `black` | `black --check --diff .` | Zero files need formatting. |
| `mypy` | `mypy $MYPY_PATHS --config-file pyproject.toml` | Zero errors under the `pyproject.toml` settings. |
| `pytest_coverage_shards` | pytest with coverage data | Each shard must pass. Each test has a 120 second timeout. |
| `pytest` | `coverage report` | Direct events use `COVERAGE_THRESHOLD=80`. A `workflow_call` input can override it. |
| `codeql_register_check` | `codeql-verdict-register check` | The CodeQL dismissed-alert register must match GitHub. |
| `bandit` | `bandit-exclude-check`, then `bandit -c pyproject.toml -r .` | Zero findings at any severity. |
| `pip_audit` | `pip-audit -r requirements.txt` with each reviewed `--ignore-vuln` entry | Zero known vulnerabilities that are not reviewed. |
| `pylint` | `pylint $SRC_PATH --fail-under=$PYLINT_THRESHOLD` | Score at least 9.5. |
| `radon` | `radon cc -j` into `complexity-gate --max 10` | No block above cyclomatic complexity 10. |
| `vulture` | `vulture $VULTURE_PATHS --min-confidence $VULTURE_CONFIDENCE` | Zero findings at confidence 70. |
| `pydocstyle` | `pydocstyle $PYDOCSTYLE_PATHS` | Zero docstring style violations. |
| `interrogate` | `interrogate $INTERROGATE_PATHS --fail-under $INTERROGATE_THRESHOLD` | Coverage at least 90 percent. |
| `test_quality_gate` | `test-quality-analyzer --gate --config .github/test-quality-config.toml --baseline .github/test-quality-baseline.json` | Zero new test-quality findings against the repository baseline. |
| `diagram_lint` | `diagram-refs --source-files MistHelper.py src/ --allowlist-file .github/diagram-refs-allowlist.txt` | Every diagram reference resolves. |
| `mermaid_lint` | The shared `mermaid-lint` action of `misthelper-devtools` | Every Mermaid block parses. |
| `citation_lint` | `check-citations src tests` | Every code citation resolves. |
| `menu_reference_drift` | `python scripts/generate_menu_wiki.py` plus `git diff`, then `python -m scripts.menu_api_map --check` | The menu reference and the menu API endpoint map must match the source. |
| `playwright` | pytest under `tests/e2e/` | Every end-to-end test must pass with `UPGRADE_PORTAL_E2E_STRICT=1`. |
| `ops_portal` | npm type check, lint, tests, and audit | The npm audit fails at the high level or above. |
| `ops_platform_pytest` | pytest with coverage in `mist-ops-platform` | Coverage at least 56 percent and at least 390 collected tests. |
| `ops_platform_ruff` | Ruff in `mist-ops-platform` | The correctness ratchet must report zero findings. |
| `quality_gate_issues` | The shared `reusable-quality-gate-issues.yml` workflow of `misthelper-devtools` | Opens one issue for each failed gate, and closes that issue after the gate passes. |

Warning: the browser gate can report a false pass. Each browser test module
calls `pytest.importorskip`, so a missing Playwright package turns the whole
suite into a skip, and pytest reports a skip as a pass. Issue #2241 recorded 11
test files that covered nothing while this gate stayed green.

Two changes close that hole, and both must stay.

- The workflow downloads the browser with `playwright install --with-deps
  chromium`, because the package ships no browser.
- The workflow sets `UPGRADE_PORTAL_E2E_STRICT=1`, which turns a missing package
  into a collection failure instead of a skip.

Warning: do not remove either step. The gate then passes over an empty suite,
and no signal reports the loss.

CodeQL runs in a separate workflow, `.github/workflows/codeql.yml`. A code pull
request must wait for CodeQL before it takes the `auto-merge` label.

## Merge queue preparation and activation

Issue #3071 separates workflow preparation from queue activation.
The preparation change enables `merge_group.checks_requested` in `ci.yml`
and `codeql.yml`. It changes no repository setting.
Both workflows measure the queue candidate commit and retain the required
check names. Queue references keep candidate runs in separate concurrency
groups. Only a superseded pull request run can cancel an earlier run.

The trigger guard checks both workflows and the 14 required CI context names.
Code scanning supplies the fifteenth required context, `CodeQL`.
Local contracts cannot prove that GitHub reports that application-owned
context. The owner must verify it on a live queue commit.

The original issue names
`.github/instructions/git-flow-multi-agent.instructions.md`, which no longer
exists. The user approved this section as the documentation location.
This is an explicit exception to that issue acceptance criterion.

### Preparation

1. Merge the workflow preparation pull request after coordinator review and
   successful required checks, including CodeQL.
2. Confirm that normal pull request and `main` validation still work.
3. Retain the serialized merge process until the owner verifies queue operation.

The preparation pull request must use `Refs #3071`, not an automatic closing
reference. A workflow-file pull request can require a manual merge when the
existing automation cannot merge it.

### Owner activation and verification

Warning: if the owner enables the queue before the workflow changes land,
required checks can remain absent and prevent every merge.

Queue settings require separate owner approval. An agent must not change
branch protection, required statuses, or queue settings as part of this change.
The owner chooses queue enrollment and batching separately.
Keep strict up-to-date protection, linear history, and all 15 required context
names unchanged.

After owner activation, verify two low-risk candidates before replacing the
serialized merge process.

1. Confirm that both required workflows start from a `merge_group` event.
2. Confirm that all 15 required contexts succeed on the queue candidate SHA.
3. Confirm that the candidate merges without a manual rebase loop.
4. Confirm that the resulting `main` checks and post-merge dispatch mechanism work.
5. Record the queue commit, checks, merge, and `main` run evidence on #3071.

Repeat these checks for the second candidate.
Treat cancelled, timed-out, stale, and skipped required results as unresolved,
not successful. Do not bypass protection to complete verification.
Keep #3071 open until the owner records the operational acceptance evidence.

### Recovery

If queue validation fails, the owner can disable the queue rule and retain
strict protection and the existing required checks.
Return to the serialized merge process while the workflow defect receives a
separate repair. Do not remove candidate branches or commits to repair the queue.

The `quality_gate_issues` job keeps one issue for each failed gate. It calls
the shared `reusable-quality-gate-issues.yml` workflow of `misthelper-devtools`
with `scope: all` (issue #3487).

- A gate that fails on `main` opens an issue with the `quality-gate` label. The
  same gate closes that issue when it passes on `main` again.
- A gate that fails in a pull request opens an issue whose title ends with
  `(PR #<number>)`. A later run of that pull request closes the issue. A run on
  `main` closes it only after the pull request closes.

The `needs` list of `quality_gate_issues` is the list of gates that get an
issue. To add a gate, add its job ID to that list.

## Exclusion drift report

The file `quality_gate_exclusions.json` records each documented Ruff, mypy,
Bandit, and Pylint exclusion with its recorded finding count.

The `Quality exclusion drift (advisory)` job runs the `exclusion-drift` command
of `misthelper-devtools`. It compares each current count with the
recorded count and uploads a JSON report. It reports growth and zero counts in
the job log. It never blocks a pull request.

## Ruff S rule decision

Issue #1780 measured the Ruff `S` rule family on 2026-09-13. The repository
does not select `S` in Ruff. Bandit stays the only security syntax linter.

The measurement used these commands.

```powershell
.\.venv\Scripts\python.exe -m bandit -c pyproject.toml -r .
.\.venv\Scripts\python.exe -m ruff check --select S .
```

The Bandit command matches the `bandit` job in `.github/workflows/ci.yml`. The
Ruff command was a trial only, so `pyproject.toml` keeps `S` absent.

| Measurement | Count | Rule count |
| - | - | - |
| Bandit findings from the CI command | 0 | None |
| Ruff trial findings | 21,807 | S101 21,551, S102 1, S104 7, S105 107, S106 53, S107 1, S108 25, S110 10, S112 1, S113 2, S310 4, S311 1, S603 30, S605 2, S606 1, S607 8, S608 3 |
| Active findings that both tools report | 0 | None |
| Active findings that only Bandit reports | 0 | None |
| Active findings that only Ruff reports | 21,807 | Same as the Ruff trial |

The active Bandit count is zero because the current `# nosec` comments hide the
accepted findings. A second measurement used `--ignore-nosec` to compare those
accepted findings with the Ruff trial.

| Suppression set | Count | Rule count |
| - | - | - |
| Same line and mapped rule in both tools | 83 findings on 81 lines | B101/S101 29, B104/S104 4, B105/S105 19, B110/S110 8, B112/S112 1, B310/S310 2, B311/S311 1, B603/S603 11, B605/S605 2, B606/S606 1, B607/S607 2, B608/S608 3 |
| Only Bandit reported it | 32 | B104 3, B105 7, B107 1, B404 10, B603 3, B608 8 |
| Only Ruff reported it | 21,724 | S101 21,522, S102 1, S104 3, S105 88, S106 53, S107 1, S108 25, S110 2, S113 2, S310 2, S603 19, S607 6 |

If both tools ran, 81 existing lines would need both `# nosec` and `# noqa`
comments. Dropping Bandit would lose measured findings and scopes. Bandit
reported B404, B107, and B608 findings that the Ruff trial did not report on the
same line. Bandit also scans `web_portal`, `mist-ops-platform`, and `src/interfaces/visualization/maps`,
which the gate for Ruff at the root excludes.

The decision is option 2 from issue #1780. Do not select `S` in Ruff. Do not
drop Bandit. Use `# nosec` with a Bandit rule and a reason when a false positive
needs a suppression.

## Branch protection on main

Read the required check list from GitHub before you depend on it. The workflow
now defines more jobs than the old 13-gate summary named.

Branch protection also sets `strict` to true, which GitHub calls "Require
branches to be up to date before merging". Rebase your branch onto `main` before
you merge. GitHub then re-runs the gates against the new tip.

Warning: do not turn that flag off. A gate run measures the branch against the
base that existed when the run started, and it never re-runs when `main` moves.
Without the flag, a green pull request that sits far behind can break `main`, and
the next author pays for a defect that another branch introduced. Issue #1978
records the case, and issue #1754 records the choice of the 14 checks.

Read the current setting with one command.

```powershell
gh api repos/jmorrison-juniper/MistHelper/branches/main/protection/required_status_checks
```

## Run a gate on your own machine

Each command below runs one gate. Run the gate that covers the file you changed.

```powershell
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\python.exe -m black --check .
.venv\Scripts\python.exe -m mypy src/ MistHelper.py wsgi.py --config-file pyproject.toml
.venv\Scripts\python.exe -m pytest -q
```

Read the type check scope from the `MYPY_PATHS` value in
`.github/workflows/ci.yml`. This page does not repeat that value, because a
repeated value drifts when the scope moves.

### Verify a deliberate symbol change

For a scripted edit, compare each changed Python file with the reviewed base commit.
Start with `symbol-diff --base <base> <file>` in the project environment.
If the command reports a loss or an addition, inspect the diff and each caller.
Do not treat a failed comparison as a pass.

The project version does not accept declarations for deliberate changes.
For a second comparison, use this separate UV environment from the repository root.
The revision comes from [the shared tool repair](https://github.com/jmorrison-juniper/misthelper-devtools/pull/120).
The command does not change the project lock.

```powershell
$tool = 'git+https://github.com/jmorrison-juniper/misthelper-devtools.git@6d40414079fbd71a420fafe62dab5f45295b9806'
$base = git rev-parse --verify 'origin/main^{commit}'
if ($LASTEXITCODE -ne 0) { throw 'Cannot resolve the comparison base.' }
$file = 'src\interfaces\campus_clone\domain\addressing\address_translation.py'
uv tool run --python 3.15.2 --from $tool symbol-diff --base $base $file
```

The next example applies **only after** you move the three functions into `CanonicalAddressRules` in that file.
On unchanged code, the declarations must fail.

```powershell
uv tool run --python 3.15.2 --from $tool symbol-diff --base $base `
  --relocate _reject_scope=CanonicalAddressRules `
  --relocate _parse_canonical_address=CanonicalAddressRules `
  --relocate _parse_canonical_network=CanonicalAddressRules $file
```

Use one path per command with declarations.
Each `--relocate NAME=CLASS` requires a function in the base and a method with the same name in the class.
An import or an assignment does not qualify.
For a separate new name, use `--add NAME` once per addition.
Never generate declarations from the list of reported changes.

| Exit code | Decision |
| - | - |
| `0` | The tool found no unexplained change. It did not verify equivalent behavior. |
| `1` | An unexplained change or an invalid declaration remains. Stop and inspect the names. |
| `2` | The command or input failed. Correct the cause before you compare again. |

Require the requested and compared path counts to match and exceed zero.
Record the base, both results, each declaration, and the number of removed lines that are not comments.

The repository guard makes a separate decision. It also checks private names.
Run the behavior tests and the guard. For this example, use:

```powershell
python -m pytest tests\unit\campus_clone\domain\test_address_translation.py `
  tests\unit\campus_clone\planning\test_network_preview.py `
  tests\guardrails\test_src_public_symbol_preservation.py -q -s
```

If the guard reports a loss, stop publication.
Restore the declaration or obtain a review of the exact path and names under `INTENTIONAL_SYMBOL_REMOVALS`.
Do not add an alias or a blanket exclusion.
Run both checks and the behavior tests again after the repair.

### Audit dependencies on macOS with uv

On macOS, `pip-audit -r requirements.txt` can stop with a uv-managed Python
installation. `pip-audit` copies the Python executable into a temporary
environment. The copied executable cannot load `@rpath/libpython3.13.dylib`.
This loader error stops the local audit before it scans a dependency.

Run this workaround after `scripts/bootstrap_worktree.py` creates a clean
environment.

```bash
.venv/bin/pip-audit --local --skip-editable
```

This command audits the resolved packages in the current environment.

Caution: a stale environment can omit a current dependency from the result.

GitHub Actions uses `actions/setup-python`, so CI does not have this loader
error. Keep `pip-audit -r requirements.txt` in `.github/workflows/ci.yml`.

### Reviewed audit exceptions

The `pip_audit` job ignores one advisory. Issue #5408 holds the review.

| Advisory | Package | Reason | Next review |
| - | - | - | - |
| `CVE-2026-137940` | Pillow 13.0.0 | The fault is in `ImageMath` integer division and modulo. No MistHelper file and no installed package that requires Pillow names `ImageMath`. | Pillow publishes a patched release, the Pillow pin changes, or a file names `ImageMath`. |

Run the same command as CI on your machine.

```powershell
pip-audit -r requirements.txt --ignore-vuln CVE-2026-137940
```

The expected result is `No known vulnerabilities found, 1 ignored`.

The guard `tests/guardrails/test_pip_audit_exceptions.py` keeps the exception
narrow. It fails when the workflow ignores an advisory that the guard does not
list. It also fails when the Pillow pin changes, or when a scanned file names
`ImageMath`.

Warning: do not add an `--ignore-vuln` entry for a reachable fault. The
vulnerable code then ships with no report. Record the review date, the upstream
tracker, and the next review condition in `ci.yml` and in the guard.

## The writing gate

The repository writes every document in Simplified Technical English. The linter
grades each Markdown file and each Python file at a threshold of 80.

```powershell
.venv\Scripts\ste-linter.exe --config .ste-linter.toml --min-score 80 <file>
```

The `ste-lint.yml` workflow grades `README.md`, `AGENTS.md`,
`.github/copilot-instructions.md`, `CLAUDE.md`, and this guide on each pull
request. The runner holds no ASD-STE100 dictionary, so it runs the structural
rules only. Grade the same files with the dictionary on your own machine, because
each file must score 80 or above in both modes.

Read [the writing guide](ASD-STE100_writing-guide.md) for the rules.
