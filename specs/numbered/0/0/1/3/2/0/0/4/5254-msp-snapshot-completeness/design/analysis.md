# Analysis: MSP Organization Snapshot Completeness (Issues #5254 and #5255)

**Feature directory**: `specs/numbered/0/0/1/3/2/0/0/4/5254-msp-snapshot-completeness/`
**Inputs**: `spec.md`, `plan.md`, `tasks.md`, `design/checklists/requirements.md`, the implementation in `src/interfaces/portals/licensing_comparison/api.py`, and the logs in the session `files/logs/` directory.

## 1. Evidence Sources

| Log | Command | Result |
| - | - | - |
| `5254-red-baseline.txt` | Transport file, full | 2 failed, 65 passed. The baseline ran after the reproduction tests were present. |
| `5254-red.txt` | Transport and service files, `-k "snapshot or malformed or paging_order"`, before the source edit | 2 failed, 21 passed, 44 deselected. |
| `5254-green-us1.txt` | Transport file, `-k "snapshot or paging_order"`, after the edit | 6 passed, 61 deselected. |
| `5254-green-us2.txt` | Transport and service files, `-k "malformed"`, after the edit | 18 passed, 80 deselected. |
| `5254-green-focused.txt` | Transport and service files, full | 98 passed. |
| `5254-public-symbol-guard.txt` | `tests/guardrails/test_src_public_symbol_preservation.py` | 24 passed. |
| `5254-gates.txt` | Ruff, Black, mypy, Bandit, and the complexity gate on the changed source and test files | All pass. Black reports 3 files unchanged. Complexity reports all functions within threshold. |
| `5254-regression.txt` | Integration, E2E, unit history, and worker selection, after the parser restore | 447 passed, 1 skipped. The skip predates this change. |

The two confirmed reproductions are the only tests that failed before the source edit:

- `test_snapshot_total_change_between_pages_is_refused` (#5254)
- `test_malformed_msp_grant_refuses_discovery` (#5255)

Every other new test passed before the edit. Those tests pin behavior that existing row and header arithmetic already refused.

## 2. Requirement Coverage

| Requirement | Evidence | Status before the edit | Status after the edit |
| - | - | - | - |
| FR-001 first page is page 1 | `test_paging_order_first_page_must_be_one` | Passed. Row arithmetic refused the case. | Passed. The `snapshot` check enforces the rule explicitly. |
| FR-002 exact sequential pages | `test_paging_order_skipped_page_is_refused` | Passed. The header and link conflict refused the case. | Passed. The `snapshot` check enforces the rule explicitly. |
| FR-003 stable limit and total | `test_snapshot_total_change_between_pages_is_refused` (red, then green) and `test_snapshot_limit_change_between_pages_is_refused` (pinned) | The total test failed. The limit test passed. | Both pass. |
| FR-004 cumulative rows match the total | `test_snapshot_cumulative_count_mismatch_is_refused` covers missing rows. The parameterized row-count test also supplies more rows than the total. | The short-count test passed. The excess-row parameter followed parent review. | Both pass in the final 104-case selection. |
| FR-005 paging headers are ASCII digits, limit and page at least 1, total at least 0 | `test_malformed_paging_header_value_is_refused`, with 9 parameters. This test predates this change. | Passed. | Passed. |
| FR-006 malformed relevant MSP grant refuses discovery | `test_malformed_msp_grant_refuses_discovery` | Failed, which confirms #5255. | Passed. |
| FR-007 malformed grant prevents selected reads | `test_malformed_msp_grant_stops_selected_reads_before_license_calls` in `test_service.py` | Not run before the edit. Deviation. | Passed. |
| FR-008 valid zero-total and valid two-page reads stay accepted | `test_complete_empty_organization_list_is_preserved` and the existing positive test `test_msp_discovery_accumulates_every_page` | Passed. | Passed. |
| FR-009 existing checks remain in force | The final transport and selected-read selection has 104 passing cases. The final regression has 785 passing cases. | Existing cases passed. | Passed. |
| FR-010 shared completion states | The comparison service test prevents selected reads. The history export test also prevents unverified MSP reads and all three output formats. | The history export assertion followed parent review. | Both pass in the final selection. Independent direct grants retain their existing behavior. |
| FR-011 refusal returns no choices from the refused grant and one explicit error | Empty-choice and error-count assertions in the new refusal tests | Failed for the two confirmed reproductions. | Passed. |
| FR-012 no atomic or live-header claim | Documentation lines 116 and 129 state the limit. No shipped text claims an atomic snapshot or a live header guarantee. | Passed. | Passed. |

| Success criterion | Evidence | Status |
| - | - | - |
| SC-001 each inconsistent sequence returns zero choices and one error | Sequence, total, short-count, and excess-row cases | Met in the final selection. |
| SC-002 malformed grant returns zero choices and no selected read | Transport malformed test and service malformed test | Met |
| SC-003 valid sequences complete | Existing positive tests | Met |
| SC-004 focused and regression suites report zero failures | 104 focused, 785 regression, 1 pre-existing skip | Met |
| SC-005 no atomic or live-header claim in text | Documentation and shipped text checked by search | Met |

## 3. Inconsistencies and Their Status

| Item | Status | Verification |
| - | - | - |
| `plan.md` used the wrong branch prefix | Resolved | Search confirms `fix/5254-msp-snapshot-completeness` at `plan.md` line 3. |
| `plan.md` listed `accepted_rows` in the `snapshot` signature | Resolved | Search finds no `accepted_rows` in `plan.md`. The signature is `snapshot(walk, limit, page, total)`. |
| `plan.md` described a regex pattern for `target` | Resolved | `plan.md` now states that `target` keeps `urlsplit` and inlines the character check. |
| T006 described excess rows, but its test supplies too few rows | Resolved | `tasks.md` T006 now describes the short-count case and says overflow is not tested. |
| T021 claimed a new positive test | Resolved | `tasks.md` T021 cites `test_msp_discovery_accumulates_every_page`. No new positive test was added. |
| Task logs named files that did not exist | Resolved | `5254-green-us1.txt`, `5254-green-us2.txt`, and `5254-gates.txt` now exist in the session logs directory. |
| Tasks said every new test failed before the edit | Resolved | Tasks T002 through T009 and the Phase 2 checkpoint now say only the two confirmed reproductions failed. |
| The analysis cited the identifier rule for FR-005 | Resolved | FR-005 maps to the paging-header value tests above. |
| T008 was written after the source edit | Open deviation, recorded | The failing equivalent is the transport malformed test. The service test passes on the final code. |
| The overflow branch lacked a test | Resolved | The passing row-count parameter supplies two unique rows against a declared total of one. |
| FR-010 lacked a direct history export assertion | Resolved | The passing history service test requests JSON, YAML, and CSV and requires no files or selected reads. |
| C1: new tests increased existing module debt | Resolved | New tests moved into one module with two classes. Their method counts are five and three. |
| I1: FR-007 implied a broader history restriction than the implementation | Resolved | The requirement, plan, and operator guide distinguish comparison refusal from rejection of unverified history selections. |
| C2: the plan omitted separate debt remediation and final delivery tasks | Resolved | The plan records existing debt. T030 through T032 track commit, protected merge, image publication, and application-only deployment. |
| `discover` is 26 lines | Open, pre-existing | Unchanged from the base file. Not widened by this change. |

## 4. Deviations From the Plan

- T008 came after the source edit. Its red equivalent is the transport malformed test.
- Parent review removed string coercion from `target`. The method rejects non-string links before character validation and retains `urlsplit`.
- The first-page, skipped-page, and limit-change tests pinned existing behavior. They are not red reproductions.
- Parent review moved the new tests into `access/test_snapshot_completeness.py`.
  Historical agent logs retain their original test locations.

## 5. Structural Limits

- Top-level names: `logger` and five classes. This matches the base file.
- `OrganizationAccess`: 4 direct members. `DiscoveryRows`, `MspPages`, `PageState`, and `ContinuationLinks`: 5 direct members each.
- The final structural and complexity checks follow the parent source edit. The agent measured the earlier version separately.
- Module-level `urlsplit` is restored, so the public-symbol guard passes.

## 6. Contract Limits

- The checks prove that the received pages agree with one another. They do not prove an atomic Mist snapshot.
- The live presence of `X-Page-*` headers on `GET /api/v1/msps/{msp_id}/orgs` is not documented in the installed OpenAPI specification. No test or document claims it.
- No live Mist test ran. Every test uses synthetic responses through the real SDK response class.

## 7. Parent Verification

- `5254-final-focused.txt`: 104 passed after the bounded test migration.
- `5254-final-regression.txt`: 785 passed, one skipped, 95.92 percent feature coverage.
- `5254-parent-style-types.txt`: repository Ruff and full mypy passed. Mypy examined 941 source files.
- `5254-final-format.txt`: Black reports 2744 unchanged files.
- `5254-parent-quality.txt`: Pylint 9.91, dead-code checks, docstrings, Bandit, complexity, and dependency audit passed.
- Both menu generators ran. Sixteen map pages for 309 menu options remain unchanged.
- Public-symbol comparison reports zero lost or added module-level names.
- `5254-serial-guardrails.txt`: 1233 passed and eight skipped after the full serial repeat.
- The first concurrent run had two timing failures. Issues #5259 and #5260 record them.
- Their focused serial repeat passed 13 tests. No timeout, baseline, or unrelated production code changed.
- The full quality preview found one weak assertion, recorded in #5258.
- The assertion now requires the exact refusal message. The final snapshot module passes all 12 cases.

## 8. Final Analysis Metrics

The managed specification has 17 requirements, including five success criteria.
The task record has 32 tasks.
All 17 requirements map to at least one task.
There are no unmapped implementation tasks, unresolved scope ambiguities, material duplications, or unresolved critical findings.
The optional data model does not exist, so constrained-field citation checks do not apply.
The recorded T008 test-order deviation remains visible.
Post-commit quality ratchets, protected merge, image publication, and deployment require their own recorded results.
