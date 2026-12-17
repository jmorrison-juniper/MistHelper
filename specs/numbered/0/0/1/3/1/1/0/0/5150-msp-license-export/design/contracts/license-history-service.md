# Contract: shared license history service

The CLI and the portal call the same service. The service is `LicenseHistoryService` in
`src/interfaces/portals/licensing_comparison/export/history/service.py`.

## Discovery

`discover_organizations() -> (list[choice], list[ApiOutcome])`

- Calls `OrganizationAccess.discover()`.
- Each choice has `org_id`, `name`, and `source`.
- No other module builds the organization list.

## Export

`export(selected_ids: list[str] | None, formats: list[str], data_directory: Path) -> ExportResult`

| Argument | Rule |
| - | - |
| `selected_ids` | `None` selects all discovered organizations. A list must be non-empty and unique. |
| `formats` | A non-empty subset of `json`, `yaml`, `csv`. An unknown value is an error. |
| `data_directory` | Existing directory. Files go only here. |

Errors, checked before any SDK call:

| Condition | Result |
| - | - |
| `selected_ids == []` | `SelectionError` with status 400. Message: at least one organization is required. |
| A selected ID is not in discovery | `SelectionError` with status 403. Message: the session cannot access that organization. |
| Duplicate ID | `SelectionError` with status 400. |
| Unknown or empty format | `SelectionError` with status 400. |
| Discovery returns no organizations | `ExportError` with status 404. Message: no accessible organization. |

Success returns `ExportResult` with `files` (format, filename, bytes), `organization_count`, and
`discovery_errors`.

## Collection order

1. Validate the selection. No SDK call happens before this step.
2. Run discovery once. Discovery produces the allowed set.
3. For each selected organization, in discovery order:
   a. Call `getOrgLicensesSummary` once.
   b. Call `getOrgLicensesBySite` once.
4. Build one snapshot.
5. Write each requested format from the snapshot.

Only step 3 sends license requests. The collector receives only selected organizations, so a
deselected organization cannot reach step 3.

## Writers

`LicenseHistoryWriter.render(snapshot, format) -> str`

- `json`: `json.dumps(snapshot, indent=2, sort_keys=True, ensure_ascii=True)`.
- `yaml`: `yaml.safe_dump(snapshot, sort_keys=True, allow_unicode=False)`.
- `csv`: long-form rows from `data-model.md`. Each text cell passes the formula guard.

Each writer reads one snapshot. No writer calls Mist.

## CLI contract

`LicenseHistoryConsole.run(service_factory)`:

1. Call discovery. Print each organization with a number, name, ID, and source.
2. Ask: `Enter the numbers to deselect, or press Enter to keep all: `. Use `InputUtils.safe_input`.
3. Parse the numbers. Reject a non-number, an out-of-range number, or a duplicate. Ask again.
4. Print the preview: the count and each remaining organization name.
5. If no organization remains, print a refusal and return.
6. Ask: `Enter formats (json,yaml,csv), or press Enter for all: `.
7. Call `export`. Print each file name and its byte count.

EOF or an interrupt during any prompt returns without an export and without a traceback.

## Exit behavior

The CLI never raises to the menu loop. Each failure becomes one ASCII message. The message
contains the error text from the service, not an exception string.
