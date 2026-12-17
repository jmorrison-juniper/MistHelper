# Implementation plan: MSP organization license history export

**Spec**: `spec.md` in this directory
**Branch**: `3924-msp-license-export` (issue #5150)

## Summary

One shared service discovers accessible organizations. It validates the operator selection. It reads the
license summary and site usage for each selected organization. It writes one snapshot in JSON, YAML, and
CSV. The CLI (menu 238, organization mode) and the SSH runner (same CLI) call this service. The licensing
comparison portal page calls it too.


## Technical context

| Item | Value |
| - | - |
| Language | Python 3.15 |
| SDK | `mistapi==0.64.1` (pinned by `mistapi>=0.64.0,<0.65`) |
| Config | `requirements.txt` already pins `pyyaml==6.0.4` |
| Storage | Files in `data/` with generated names and resolved-parent containment. No database. |
| Web | Flask blueprint `licensing_comparison_bp` (existing) |
| Tests | pytest with mocks and `tmp_path`. Flask test client. Playwright browser test under `tests/e2e/web_portal/licensing_comparison/`. |

## Constitution and rule check

| Rule | Status |
| - | - |
| Mist reads through mistapi only | Pass. Four SDK calls. |
| GET only | Pass. The contract test names each verb. |
| Excluded orgs get zero requests | Pass by design. The selector runs before the collector. |
| No new port, server, database, dependency | Pass. PyYAML is already pinned. |
| Shared navigation untouched | Pass. Menu 238 opens the history page. The comparison page also links there. |
| Menu count and category | Pass. Menu 238 keeps its ID and category. |
| Changelog | One fragment `changelog.d/issue-5150-msp-license-export.md`. |
| Parent-owned files | Not touched: `spec-route.ps1`, `test_spec_route_contract.py`, `.specify/feature.json`, AGENTS, CLAUDE, copilot-instructions, shared changelog. |
| Dirty unrelated files | Not touched. Five files remain unstaged. |

## Project structure

```text
src/interfaces/portals/licensing_comparison/export/history/
  __init__.py          Export the public service names.
  selection.py         OrganizationSelector. Validate and resolve the operator selection.
  collection.py        LicenseHistoryCollector. Read the SDK sources and build the snapshot.
  writers.py           LicenseHistoryWriter. Serialize one snapshot to JSON, YAML, or CSV text.
  service.py           LicenseHistoryService. Facade for the CLI and the portal.
  routes.py            Portal page, export, and download routes.
src/interfaces/portals/licensing_comparison/export/
  __init__.py          Existing comparison export implementation, moved without content changes.
  cli.py               LicenseHistoryConsole. Interactive selector for menu 238.
src/interfaces/portals/licensing_comparison/
  templates/license_history.html
  static/license_history.js
src/operations/exporting/export/msp_license_exporter.py   Mode prompt for menu 238.
tests/unit/licensing_history/                              Unit tests.
tests/integration/web_portal/licensing_comparison/test_history_routes.py
tests/e2e/web_portal/licensing_comparison/test_history_page.py
```

The new `history/` package holds five behavior modules and its package initializer.
The existing export module becomes the `export` package initializer without a wrapper or alias.
Its dotted module identity and logger name remain unchanged.
The licensing package retains five Python children. The export package holds the console and history package.
The structure ratchet retains its baseline of 33 violations and 236 total excess.
Existing non-Python template and static folder debt remains unchanged by the Python package guard.

## Decisions

1. **Shared service in `history/`.** The package reuses `MistApiRequester`, `ServiceContext`, and
   `OrganizationAccess` from `licensing_comparison/api.py`. Reuse avoids a second discovery path.
2. **Mode prompt before the MSP picker.** Choice `2` opens organization history for every grant count.
   The default keeps the legacy MSP export. The MSP picker retains its numbered choices and cancellation behavior.
3. **Portal entry through menu 238.** The operations page opens `/license-history`.
   A generic menu-238 job returns HTTP 400 with the workflow URL.
   `base.html` and `app.py` stay untouched because PR #4208 changes them.
4. **One snapshot, three writers.** The collector returns one dict. Each writer reads that dict and
   does not call Mist.
5. **Lossless CSV.** Long-form rows with a `raw_json` cell per record keep every field. Headers stay
   fixed, so a new Mist field does not change the column count.
6. **Filenames.** `mist_org_license_history_<UTC>_<hex8>.<ext>`. The server generates the name.
7. **Discovery pagination.** `listMspOrgs` has no page parameter in mistapi 0.64.1. The plan adds no
   pagination loop. The contract test checks the signature so a future SDK change fails the test.
8. **Site usage pagination.** The collector reads `getOrgLicensesBySite` once. If the response
   `next` attribute is set, the manifest marks the source `complete: false`.

## Phases

| Phase | Output | Gate |
| - | - | - |
| 0 Research | `design/research.md` | Each SDK fact has a source. |
| 1 Design | `design/data-model.md`, `design/contracts/`, `design/quickstart.md` | Contracts match the spec FRs. |
| 2 Tasks | `tasks.md` | Each FR maps to at least one task. |
| 3 Implement | Code, tests, changelog | Each task status matches a verified command. |
| 4 Analyze | `analysis.md` | Cross-check of spec, plan, and tasks. Unverified items stay open. |

## Complexity and style

- Each function stays at 25 lines or fewer and cyclomatic complexity 10 or lower.
- Each executable line carries an inline comment. Each action logs before and after.
- All prose follows STE. Each Markdown file must score 80 or above under `ste-linter`.
