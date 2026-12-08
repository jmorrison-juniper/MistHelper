# Research: Hold a Quality-Gate Issue Open

**Feature**: [spec.md](../spec.md)
**Devtools issue**: jmorrison-juniper/misthelper-devtools#101
**MistHelper issue**: #5022
**Related issue**: #5015

All open questions from the plan are resolved below. No clarification marker remains.

## R-01: Where the hold rule lives

**Decision**: Add a `hold-label` input to the shared workflow `reusable-quality-gate-issues.yml` in misthelper-devtools. The default value is `hold`. The sync reads the labels of each matching open issue. It skips the close call for an issue that carries the label.

**Rationale**: The workflow already makes the close decision. A label that the owner sets on one issue is the smallest control that covers both run scopes. The job already holds `issues: write`, which also reads labels, so no permission changes.

**Alternatives considered**:
- Stop closing every pull request-scoped gate issue. Rejected. It changes the close rule for every repository. The owner asked for one issue, and the other repositories did not ask for that change.
- Mark the hold in the issue title. Rejected. The title suffix is the signal that the sync uses to find the owning pull request. A second marker in the title can break the duplicate guard.
- Remove MistHelper from the sync. Rejected. The sync also closes main-branch gate issues that the owner wants closed after a green run.

## R-02: Scope of the hold check

**Decision**: The hold check runs before the existing pull request state check and before the close call. It applies on main runs and on pull request runs.

**Rationale**: The owner decision covers the issue, not the run that triggers the close. A held issue must stay open on every run.

**Alternatives considered**:
- Check the hold on main runs only. Rejected. A pull request run closes its own gate issue after that gate passes. A held issue would still close on the pull request run.

## R-03: Label matching

**Decision**: Compare label names without regard to case. The workflow compares the lowercase form of each label with the lowercase form of `hold-label`.

**Rationale**: GitHub label names are unique without regard to case. A label named `Hold` and a label named `hold` are the same label in the interface. An exact comparison would close a held issue by surprise.

**Alternatives considered**:
- Exact, case-sensitive comparison. Rejected for the reason above.

## R-04: Who creates the label

**Decision**: The workflow never creates the hold label. The repository owner creates it. The MistHelper change creates `hold` before the pin moves.

**Rationale**: The workflow creates only the labels in its `labels` input, and every caller uses that input. Creating `hold` there would add an unused label to each repository.

**Alternatives considered**:
- Add `hold` to the default `labels` input. Rejected. The change would add an unused label to every repository that uses the workflow.

## R-05: Duplicate guard

**Decision**: Keep the open-issue lookup unchanged. A held issue is still open, so the sync does not open a second issue for the same gate scope.

**Rationale**: The spec requires no change to the opening rule (FR-004). The existing exact-title lookup already prevents a duplicate for the main-branch issue.

**Known limit**: A held issue with a pull request suffix does not block a main-branch issue that has no suffix. This is current behavior, and this change does not alter it.

## R-06: Release and consumer pins

**Decision**: Release `v0.6.6`. Set `version = "0.6.6"` in `pyproject.toml`. Tag the merge commit with a lightweight tag, as the releases v0.6.3 to v0.6.5 use. Add the section `Upgrade from release 0.6.5 to release 0.6.6` to `docs/tooling-guide.md`. Update the shared-workflow row for `reusable-quality-gate-issues.yml`.

**Consumer scope in MistHelper**: Only the `reusable-quality-gate-issues.yml` pin in `.github/workflows/ci.yml` moves to the v0.6.6 commit. The other pins stay at v0.6.5. The `requirements-dev.txt` pin stays at `2239e7b`, an older main commit that is independent of this change.

**Rationale**: Each earlier release has a version, a tag, and an upgrade section. A consumer reaches a merged change only at its next pin, so the smallest pin change gives the owner the change and nothing else.

**Alternatives considered**:
- Move every MistHelper pin to v0.6.6. Rejected. It changes unrelated shared workflows, and the owner asked for one behavior change.

## R-07: Verification plan

**Decision**: Verify with four checks.
1. Guard tests in `tests/test_shared_workflow_guards.py`. They check the input default and the hold check in the script text. They run on every platform.
2. A behavior run. The class `TestQualityGateHoldBehavior` in `tests/test_shared_workflow_guards.py` runs the sync script under Linux bash with a stub `gh` command and a real `jq`. It covers ten cases, and step 4 of the quickstart lists them. CI runs it on Ubuntu.
3. `actionlint` on the changed workflow.
4. The devtools `self-test.yml` run in CI. It runs the workflow in dry-run mode. The AGENTS rule requires this run before a consumer pins the commit.

**Rationale**: The guard tests follow the existing style of the file. The behavior run exercises the bash logic that a static test cannot reach. The CI self-test is the gate that the repository rules require.

**Alternatives considered**:
- Add a pytest case that runs bash with stub tools. Rejected at first, then accepted on 2026-12-08. The devtools CI runs its tests on Ubuntu, where bash 4 and `jq` exist. The class skips on Windows and macOS with a reason, so no platform fails for a missing tool. Devtools PR #106 adds the class.

## R-08: Documentation gate

**Decision**: The new upgrade section and the table row go in `docs/tooling-guide.md`. The devtools STE gate grades that file, so its prose must score 80 or above.

**Rationale**: The AGENTS rule requires an upgrade section for each release.

**Result**: The local STE run printed `dictionary: used`. The score was 98 of 100, and the result was PASS.

## R-09: MistHelper STE scope

**Decision**: No change. The MistHelper STE gate grades `README.md`, `AGENTS.md`, `.github/copilot-instructions.md`, `CLAUDE.md`, and `documentation/ASD-STE100_writing-guide.md`. The `specs/` folder is not graded.

## R-10: Issues, branches, and labels

**Decision**:
- Devtools issue #101 has the labels `enhancement` and `in-progress`. The devtools pull request closes #101 and refers to MistHelper #5015.
- MistHelper issue #5022 has the labels `feature`, `ci`, and `in-progress`. The MistHelper pull request closes #5022 and refers to #5015.
- MistHelper branch: `feat/5022-gate-issue-hold-label`. Devtools branch: `feat/101-gate-issue-hold-label`.
- Issue #5015 stays open. The pull request text does not say `Closes #5015`.

**Rationale**: The MistHelper rule requires a closing reference to an issue. A separate issue satisfies that rule and keeps #5015 open by owner decision.

## Resolved unknowns

| Unknown | Resolution |
| - | - |
| How the hold reaches the close decision | R-01 and R-02 |
| How labels are matched | R-03 |
| Whether the workflow creates the label | R-04 |
| Whether the duplicate guard changes | R-05 |
| Which pins move | R-06 |
| How the change is verified | R-07 |
| Which docs gate applies | R-08 and R-09 |
| Which issues and branches apply | R-10 |
