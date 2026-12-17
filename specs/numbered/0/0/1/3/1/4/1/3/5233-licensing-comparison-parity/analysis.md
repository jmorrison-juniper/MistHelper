# Specification analysis and delivery evidence

## Scope and reference

This record covers issues #5233, #5235, #5240, #5246, and #5247.
The source reference is `jmorrison-juniper/MistOrgLicensingComparison` revision `c1112220ea97653a250b433f6ddde23e7efcca80`.
Four offline source tests passed before implementation.
No live Mist account or production configuration write formed part of verification.

The read-only analysis preceded the corrections below.
Final delivery evidence belongs in the pull request and issue comments because the protected merge revision does not exist before merge.

## Analysis findings

| ID | Severity | Location | Finding and resolution |
|---|---|---|---|
| C1 | Critical | Browser calculation helpers | New standalone behavior increased an existing noncompliant scope. Named value, purchase, and report classes replace that behavior. |
| C2 | Critical | `api.py`, discovery structure | Initial paging helpers exceeded the module and class member limits. Nested discovery classes restore the existing top-level structure. |
| F1 | High | T005, T007, T010 | Constrained-field citations lacked exact field identities. The implementing tasks now cite their canonical data-model fields. |
| F2 | Medium | T015 | The task named an obsolete export test path. It now names the focused access test file. |
| F3 | Medium | T018 | Selection coverage lacked an explicit requirement reference. The task now includes FR-004. |
| F4 | Medium | `plan.md`, Structure Decision | The shared-file rule conflicted with #5240. The plan now permits only the reviewed import removal entry and its negative test. |
| C3 | High | SDK paging evidence | An unset SDK continuation could conceal missing headers. Validated headers and row counts now determine completeness, including empty responses. |

No unresolved requirement ambiguity or duplicate requirement remains.
Existing `ApiOutcome` structure and existing long methods predate this change.
This change does not add members to those grandfathered declarations.

## Requirement coverage

| Requirement | Tasks | Evidence |
|---|---|---|
| FR-001 | T001 | Pinned source and deterministic fixtures. |
| FR-002 | T003, T004 | Complete SDK paging and grant deduplication. |
| FR-003 | T003, T004, T005 | Malformed pages and incomplete snapshots refuse. |
| FR-004 | T018 | Selection, refresh, and exclusion journeys. |
| FR-005 | T006, T007 | Readable sorted report columns. |
| FR-006 | T006, T007 | Separate usage and entitlement totals. |
| FR-007 | T006, T007 | AP, switch, and gateway inventory only. |
| FR-008 | T011, T012 | One purchase pool. |
| FR-009 | T011, T012, T014 | Purchases minus aggregate entitlement. |
| FR-010 | T011, T012 | Five source-defined bundle components. |
| FR-011 | T011, T012 | Independent bundle entitlement. |
| FR-012 | T008, T009, T010, T013 | Distinct manual usage and entitlement. |
| FR-013 | T008, T009 | Invalid counts and identities refuse. |
| FR-014 | T006, T007 | Unavailable inputs remain unavailable. |
| FR-015 | T015, T016, T017 | Visible-table and CSV cell equality. |
| FR-016 | T015, T016 | Formula safety, ratios, deficits, and private output. |
| FR-017 | T018 | Existing navigation and responsive theme. |
| FR-018 | T013, T018 | Versioned state and stale-result prevention. |
| FR-019 | T005, T018, T020 | Isolated account and session-end regressions. |
| FR-020 | T014, T018 | Account-derived MSP grants, without a privilege switch. |
| FR-021 | T020 | CLI and JSON, YAML, and CSV history regressions. |
| FR-022 | T020, T022 | Synthetic fixtures and read-only cloud boundaries. |
| FR-023 | T019 | Documented source differences. |
| FR-024 | T018 | Stable interactive control identifiers. |
| SC-001 | T011, T012 | Exact source purchase fixture. |
| SC-002 | T015, T017 | Three rows, totals, and remaining cells match. |
| SC-003 | T003, T004, T005 | Negative pagination and authorization cases. |
| SC-004 | T018 | Desktop and 390-pixel Chromium journeys. |
| SC-005 | T020 | Existing authentication and private export regressions. |
| SC-006 | T023 | Exact protected merge revision and deployment verification. |

The inventory contains 30 requirements and 23 tasks.
All 30 requirements have task coverage.
All 23 tasks map to a requirement or a delivery criterion.
The initial analysis found two structural violations and three documentation findings.
The corrections above resolve those findings without changing the constitution.
No mandatory analysis hook is enabled.

## Constrained-field coverage

| Field | Canonical location | Implementing tasks | Result |
|---|---|---|---|
| `Comparison input.organization_ids` | `design/data-model.md`, Comparison input | T005 | Unique authorized identifiers and complete discovery. |
| `Comparison input.manual_rows` | `design/data-model.md`, Comparison input | T009 | Unique manual identities and validated counts. |
| `Comparison input.purchased_amounts` | `design/data-model.md`, Comparison input | T012 | Flat, nonnegative, safe whole counts. |
| `Organization result.summary` | `design/data-model.md`, Organization result | T007, T010 | Sparse valid maps imply zero, missing maps remain unavailable. |
| `Organization result.entitled` | `design/data-model.md`, Organization result | T007, T010 | Entitlement remains distinct from usage. |

No implementing task states a conflicting constraint.
No unresolved field citation remains.

## Transport and execution boundary

Initial MSP discovery uses `listMspOrgs`.
Continuation uses `mistapi.get_next` against the previous response.
Every continuation must retain the exact relative MSP organization path.
Malformed rows, duplicate identifiers within one MSP snapshot, invalid links, and continuation failures discard that snapshot.
Any discovery error refuses comparison before selected organization reads.
`searchMspOrgs` cannot replace this endpoint because it excludes organizations without claimed devices.

Issue #5247 identifies a separate paging-evidence gap.
The installed SDK can leave continuation unset when a nonempty response lacks valid paging headers.
SDK-backed reproduction accepted two rows without headers and one row with a malformed total before the repair.
An unset continuation therefore does not prove a complete MSP snapshot.
The required contract now validates the paging headers, row count, and continuation together, including empty responses.
The endpoint schema does not declare these headers. Their presence on this exact live endpoint remains unverified.
The implementation must refuse an ambiguous result rather than report a complete snapshot.
The transport suite verifies 61 cases, including real SDK responses and missing-header refusal.
Existing parent fixtures now supply valid paging evidence without changing their original test purpose.
The final combined regression selection passed after these fixture corrections.

The operator worker enforces command deadlines of 60 seconds for discovery, 120 seconds for comparison, and 900 seconds for history.
The parent permits 30 additional seconds for the reply.
A timeout closes the account session, stops the worker, and removes private output.
Existing worker and session tests verify this boundary.
No worker authorization file changes in this branch.

Direct CLI and shared-environment calls retain SDK request timeouts and validated continuation.
They have no additional total page-walk time limit.
No organization-count limit or silent truncation was added.

## Local verification

The final paging-evidence run passed 772 tests, with one intentional skip, and reached 95.84 percent feature coverage.
The preceding stable run passed 746 tests, with one intentional skip, and reached 95.77 percent feature coverage.
It included integration, Chromium, account isolation, CLI history, and all three history export formats.
Chromium screenshots are retained under `test-artifacts/licensing-parity/`.
Earlier feature tests passed 174 cases.
The account, CLI history, and SDK regression run passed 577 cases, with one intentional skip.
The first limited coverage selection passed its tests but reached only 88.45 percent.
Including the existing account and CLI history tests corrected that selection without changing a threshold.

The configured mypy command checked 941 source files without errors.
Repository Ruff passed.
Repository Black reported 2743 unchanged files before the final test additions.
Feature complexity passed at a maximum of 10.
Feature Bandit reported no finding.
Feature Pylint scored 9.73, above 9.5. The complete production Pylint gate scored 9.91.
Feature docstring coverage reached 100 percent, and pydocstyle passed.
The runtime dependency audit reported no known vulnerability.
The configured complete dead-code and docstring-style gates passed.
The configured complete security and complexity gates also passed.
The complete guardrail run passed 1228 tests and skipped eight tests.
Its only failure was the unused `json` import removal recorded in #5240.
After the reviewed-removal correction, all 24 public-symbol guard tests passed.
The final combined public-symbol and browser layout run passed 43 tests.
The complete guardrail suite was not repeated after that focused correction.

The symbol comparison found no removed production class or function.
The CSV rewrite removes the unused `json` import and adds validation imports.
Those intentional import-name differences explain its nonzero symbol-diff result.
Issue #5240 records the resulting public-symbol guard failure.
The existing reviewed-removal registry now records only that unused import.
Each registry entry has a negative test that still detects an unapproved removal.
No compatibility alias or unused import remains.

The first protected CI run found two stale generated endpoint maps under #5246.
Regeneration changed only the two caller names from `OrganizationAccess._msp_organizations` to `OrganizationAccess.MspPages.read`.
The local check then reported 16 matching pages for 309 menu options.
All checks, including CodeQL and the complete remote test shards, passed for `debedb5fc6618c0839782e44c3bb86c534525bda`.
Merge remained paused because #5247 still required the additional paging-evidence repair.
The complete local quality ratchet checked 1327 files and 384 baseline findings, with zero new findings.
Two local candidate image builds passed. Neither candidate replaced the running application.

## Remaining delivery evidence

The final local evidence, exact commit, protected checks, merge revision, image revision, and application readiness remain delivery steps.
Do not treat this section as proof of deployment.
