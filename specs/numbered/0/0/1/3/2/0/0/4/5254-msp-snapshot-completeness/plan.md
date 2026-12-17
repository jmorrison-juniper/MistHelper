# Implementation Plan: MSP Organization Snapshot Completeness

**Branch**: `fix/5254-msp-snapshot-completeness` | **Date**: 2026-12-17 | **Spec**: [spec.md](spec.md)
**Input**: Feature specification in `specs/numbered/0/0/1/3/2/0/0/4/5254-msp-snapshot-completeness/spec.md`

## Summary

Add cross-page invariants to the MSP organization read and reject a malformed MSP grant instead of skipping it. The read validates the page sequence, the stable limit and total, and the cumulative row count. Discovery refuses the whole profile when any relevant grant is malformed. The change keeps every per-page check and every retry rule. It claims internal consistency only, not an atomic server snapshot and not a live header guarantee.

## Technical Context

**Language/Version**: Python 3.15 (`pyproject.toml` requires `>=3.15`)
**Primary Dependencies**: `mistapi==0.64.1` (installed SDK), `pytest`, `ruff`, `black`, `mypy`, `bandit`, `radon`, `complexity-gate`
**Storage**: None. The read holds state in memory for one request.
**Testing**: `pytest` with synthetic `APIResponse` objects built from `requests`-shaped fakes. No live Mist calls.
**Target Platform**: Windows 11, macOS, Linux, and the Podman container
**Project Type**: Library code inside the portal package `src/interfaces/portals/licensing_comparison/`
**Performance Goals**: One pass over the rows of each page. The accumulated organization set is rebuilt once per page.
**Constraints**: Five direct members per class and per nested class. Each method at most 25 lines. Cyclomatic complexity 10 or less per block. Module-level symbols preserved.
**Scale/Scope**: One MSP grant at a time, with pages of up to 1000 rows and no page cap.

## Constitution Check

- Five children per level: `ContinuationLinks` keeps five members after the change. `PageState` keeps five fields. `MspPages` keeps five members. `OrganizationAccess` keeps four members. `DiscoveryRows` keeps five members. The top level keeps `logger` plus five classes.
- Methods at most 25 lines and complexity at most 10: verified by `ast` counts and `complexity-gate` after the change.
- Security findings are fixed, not suppressed: Bandit runs on `api.py`.
- Specification first: the managed spec exists and the checklist passed.
- STE prose in documentation and changelog: short sentences, active voice, no semicolons.

**Gate result**: PASS. The change stays inside the five-member budget by removing the redundant `seen_org_ids` field, which the accepted organization rows already describe.

Existing structural debt remains unchanged.
The source module has `logger` and five classes.
The unchanged `discover` method has 26 lines.
The established `changelog.d` folder also exceeds five children.
The required unique fragment uses the process-record exception.
Separate remediation action: reduce those existing limits in a dedicated refactor, without extending this completeness repair.
New tests reside in one bounded module with two classes.
The paging class has five methods, and the grant class has three methods.

## Design

### D1. Preserve continuation parsing (`ContinuationLinks.target`)

The `target` method rejects non-string links before parsing.
The character check requires printable ASCII without spaces.
The method retains `urlsplit` and the existing path, query, scheme, host, and fragment checks.
The `plain` helper moves into `target`, which leaves one member available for `snapshot`.
The module-level `urlsplit` name remains unchanged.

### D2. Snapshot state (`PageState`)

`PageState` keeps five fields: `msp_id`, `seen_targets`, `choices`, `page_number`, and `frame`. `frame` stores the `(limit, total)` pair from the first valid page. `seen_org_ids` is derived from `choices` on each page, so the field is removed.

### D3. Cross-page invariants (`ContinuationLinks.snapshot`)

For every page, `snapshot(walk, limit, page, total)` requires:

- `page == walk.page_number`, which enforces FR-001 and FR-002.
- `walk.frame` is unset on the first page, then equal to `(limit, total)` on every later page, which enforces FR-003.
- `len(walk.choices) <= total`, which refuses excess rows before completion. The row-count test supplies two rows against a total of one.

The method returns `False` on any violation. `paging` returns `refuse` when `snapshot` returns `False`.

### D4. Malformed MSP grants (`DiscoveryRows.granted_msp_ids`)

The function returns `None` when a privilege is not an object or an MSP identifier fails validation.
Discovery retains any independent direct choice and returns an explicit error.
The comparison refuses selected reads when discovery reports an error.
History exports refuse selections absent from the returned choices.
The repair preserves the existing independent direct-grant behavior.

### D5. Shared completion states

`discover` calls `MspPages.read` for every MSP grant. The comparison, export, and history reads consume `discover`, so the invariants apply to each of them without a second code path (FR-010). The tests prove this at the service level.

## Project Structure

### Documentation (this feature)

```text
specs/numbered/0/0/1/3/2/0/0/4/5254-msp-snapshot-completeness/
├── spec.md
├── plan.md
├── tasks.md
└── design/
    ├── checklists/requirements.md
    └── analysis.md
```

### Source Code (repository root)

```text
src/interfaces/portals/licensing_comparison/api.py          # D1 through D5
tests/integration/web_portal/licensing_comparison/access/test_transport_contract.py   # red and green transport tests
tests/integration/web_portal/licensing_comparison/access/test_snapshot_completeness.py # bounded paging and selected-read tests
documentation/licensing-comparison.md                        # MSP completeness rules and the honesty boundary
changelog.d/issue-5254-msp-snapshot-completeness.md          # one fragment for the user-visible change
```

**Structure Decision**: Edit the existing modules only. No new module, package, or directory is added to `src/` or `tests/`.

## Verification Plan

1. Red: add the negative tests first and run them against the unchanged `api.py`. Record the failing output.
2. Green: apply D1 through D4, then rerun the focused transport and service tests.
3. Regression: run the full licensing integration, E2E, unit licensing history, and worker selection.
4. Gates on changed files: Ruff, Black, mypy, Bandit, and the complexity gate.
5. Structure: count direct members with `ast` and confirm no method exceeds 25 lines.
6. Deliver: commit the explicit manifest, pass the quality ratchets, build locally, and open the protected pull request.
7. Merge: require current-main checks and CodeQL before the squash merge.
8. Deploy: verify the main image revision, replace only the application container, and check portal health.

## Complexity Tracking

No violation. No entry is needed.
