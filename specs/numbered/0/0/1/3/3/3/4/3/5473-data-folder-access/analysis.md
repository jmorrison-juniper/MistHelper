# Specification Analysis Report: Data Folder Access (issue 5473)

**Scope**: `spec.md`, `plan.md`, `tasks.md`, `design/data-model.md`, `design/research.md`, `design/quickstart.md`, `design/contracts/data-folder-sharing-block.md`, and the constitution.

**Mode**: Read-only analysis. The remediations listed in section 5 were applied afterward to the feature artifacts, under the autonomous mandate for this issue.

## 1. Findings

| ID | Category | Severity | Location(s) | Summary | Recommendation and status |
| - | - | - | - | - | - |
| C1 | Constitution | CRITICAL | `.specify/memory/constitution.md`, Test Containers rule. `design/quickstart.md` section 4. | The validation procedure prescribed a bare `podman run`, which the constitution prohibits for test containers. | Replace it with a compose-group procedure. **Remediated**: `quickstart.md` section 4 uses `scripts/compose.ps1` with an isolated override. T031 records the validation. |
| H1 | Coverage (FR-013, SC-006) | HIGH | `spec.md` FR-013, SC-006; `tasks.md` T003, T010 | The block tests were written after the block, so no fail-before evidence existed. | **Remediated**: against the pre-change `start.sh`, 16 test cases fail, 3 pass, and 2 POSIX-mode cases skip on Windows. Recorded in T010. |
| H2 | Coverage (constrained fields) | HIGH | `tasks.md` T011, T012, T019, T025; `design/data-model.md` | Implementing tasks did not cite `Entity.field` constraints. | **Remediated**: citations added for `Data root.Mode`, `Data root.Owner`, `Shared group.GID`, `Top-level data file.Group write`, `Configured SSH account.name`, and the supplementary-group attributes. |
| H3 | Inconsistency | HIGH | `tasks.md` T012; `design/contracts/data-folder-sharing-block.md` | T012 named the call `share_data_folder /app/data`, but the block takes a second argument. | **Remediated**: T012 names `share_data_folder /app/data /app/sessions`. |
| M1 | Coverage (SC-003) | MEDIUM | `spec.md` SC-003 | Cross-account append was not exercised. | **Remediated**: the sharing probe appends in both directions, and both appends succeed on the candidate image. |
| M2 | Underspecification | MEDIUM | `spec.md` FR-011, Assumptions | Startup lines that existed before this fix still print the configured account name. The scope was not stated. | **Remediated**: an assumption now names the scope and links issue #5494, which records the owner decision. |
| M3 | Inconsistency | MEDIUM | `plan.md` project structure | `plan.md` lists `analysis.md`, which did not exist. | **Remediated**: this file. |
| M4 | Coverage (SC-001, SC-002, SC-004) | MEDIUM | `spec.md` SC-001, SC-002, SC-004 | The fresh-start criteria need ten consecutive starts and a 60-second run check. The default-account container run was not executed. | **Open**: the default account is covered by a unit test. The live acceptance run for the criteria is owned by the parent coordinator, in its validation environment. |
| L1 | Duplication | LOW | `design/research.md` sections 2 and 6; `design/data-model.md` | Some rationale repeats between research and the data model. | **Accepted**: each file serves a different reader. |
| L2 | Terminology | LOW | `tasks.md` superseded entries | The superseded helper names remain for traceability. | **Accepted**: each superseded entry says it is superseded. |

## 2. Requirement coverage

| Requirement | Has task? | Task IDs | Notes |
| - | - | - | - |
| FR-001 services keep running | Yes | T010, T011, T012, T013 | Candidate run: services start, and the gateway stops only at the credential stage. |
| FR-002 no owner change to the SSH account | Yes | T012, T016 | Guard test `test_the_startup_no_longer_gives_the_data_root_to_the_ssh_account`. |
| FR-003 service account writes the data folder | Yes | T011 | Ownership listing on the candidate volume. |
| FR-004 SSH account writes and appends | Yes | T018, T019 | Append probe in both directions. |
| FR-005 shared group on top-level files, portal-log exception | Yes | T018, T019 | Exception documented in `research.md` section 11. |
| FR-006 no world-writable mode | Yes | T018 | Mode test and probe modes. |
| FR-007 no recursive walk | Yes | T016, T018 | Guard test and the no-`-R` assertion. |
| FR-008 per-host log folder keeps owner-only policy | Yes | T020, T021 | Owner change without recursion. |
| FR-009 default account repairs the data root owner | Yes | T035, T036 | Unit test and red run. The wording of FR-009 changed in the follow-up, see Phase 7. |
| FR-010 failed step is named, startup continues | Yes | T022, T023 | Failure test. |
| FR-011 report never prints the account name | Yes | T022 | Redaction test. The scope note appears in M2. |
| FR-012 startup creates the shared group | Yes | T011, T012 | Probe shows the group with GID 1500. |
| FR-013 checks fail before and pass after | Yes | T010, T016, T017 | Red evidence in H1. |
| FR-014 operator guide describes the shared group | Yes | T026, T027 | Documentation updated. |
| SC-001 to SC-004 | Partly | T031 | Open items in M4. |
| SC-005 no grant to other users | Yes | T018 | Mode checks. |
| SC-006 checks fail before, pass after | Yes | T010 | H1. |

## 3. Constrained-field coverage

| Field (`Entity.field`) | Canonical location | Implementing task IDs | Coverage and consistency |
| - | - | - | - |
| `Configured SSH account.name` | `design/data-model.md`, Configured SSH account | T025 | Covered. The name rule is tested by the invalid-name test. |
| `Shared group.GID` | `design/data-model.md`, Shared group | T011 | Covered. The unit test checks `groupadd --gid 1500`. |
| `Data root.Mode` | `design/data-model.md`, Data root | T011 | Covered. The POSIX mode test and the probe check 2775. |
| `Data root.Owner` | `design/data-model.md`, Data root | T011 | Covered after remediation H2. |
| `Top-level data file.Group write` | `design/data-model.md`, Top-level data file | T019 | Covered. The mode test checks group write and no other write. |
| `Service account.Supplementary group` | `design/data-model.md`, Service account | T012 | Covered after remediation H2. The probe shows membership. |
| `Configured SSH account.Supplementary group` | `design/data-model.md`, Configured SSH account | T012 | Covered after remediation H2. |
| `Per-host log folder.Owner` | `design/data-model.md`, Per-host log folder | T021 | Covered. |
| `Session folder.Owner` | `design/data-model.md`, Session folder | T021 | Covered. |
| `Portal log file.Owner and group` | `design/data-model.md`, Portal log file | None. The value is a documented exception. | Consistent with `research.md` section 11. Observed on the candidate volume. |

## 4. Constitution alignment

| Principle | Result | Evidence |
| - | - | - |
| I. Five-item rule | Pass | `container/scripts/` keeps the same files. The feature folder holds five children. |
| III. Safety first | Pass | The block checks the name before any account command, and the report never prints it. |
| IV. Full deployment pipeline | Pass with follow-up | Local gates pass. CI and owner merge steps remain. |
| VI. Inline comments | Pass | Each executable line of the block carries an inline comment. |
| VII. Action logging | Pass | Each step logs before and after. |
| Test containers | Remediated (C1) | Validation now runs through the compose group with an isolated override. |
| Logging is ASCII | Pass | The block prints ASCII text only. |

## 5. Remediations applied after the analysis

- C1: `quickstart.md` section 4 now uses the compose-group procedure, and it lists the provider limits.
- H1: red evidence recorded in T010.
- H2: citations added to T011, T012, T019, and T025.
- H3: T012 names both arguments.
- M1: the probe checks appends in both directions.
- M2: the spec assumption names the scope and links #5494.
- M3: this file.

## 6. Unmapped tasks

- T001 is open as not done. It was never run before the first edit, and T029 records the post-change slice.
- T009 is superseded.
- T034 is open. It covers the commit, the push, and the draft pull request.

## 7. Metrics

- Requirements: 14 functional and 6 success criteria.
- Tasks: 34 in total.
- Requirement coverage: every functional requirement has at least one task. Success criteria SC-001, SC-002, and SC-004 depend on the live acceptance run.
- Ambiguity count: 0.
- Duplication count: 2 (L1 and L2, both accepted).
- Critical issues: 1 (C1, remediated).

## 8. Next actions

- Resolve issues #5490 and #5494 through the owner decisions they name. Issues #5491, #5492, and #5493 need the owner decisions in their bodies.
- The parent coordinator runs the live acceptance for SC-001, SC-002, and SC-004 in its validation environment.
- Commit and open the draft pull request for issue #5473. Do not merge.
