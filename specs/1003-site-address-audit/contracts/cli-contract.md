# Contract: CLI Behavior

Menu 195 calls `AddressAuditEngine.run`. Use `InputUtils.safe_input()` for all prompts.

---

## Entry

```
python MistHelper.py --menu 195 [--ui-geocode]
```
- Menu 195 calls `AddressAuditEngine.run`. The direct CLI disables Tier 3 unless you request it or configure an active mode.
- Interactive callers retain automatic selection. See [mode precedence](../../../documentation/cli-reference.md#menu-195).

---

## Flow

### 1. CSV file selection (`data/`)
- Zero CSV/TSV files -> error message, return cleanly.
- Exactly one -> auto-selected (no prompt).
- Multiple -> indexed prompt:
```
Available CSV files in data/:
  [1] audit_sites_june.tsv
  [2] addresses_boca_raton.tsv
Select file number: _
```
- An invalid number repeats the prompt with the available range.
- The second file list marks the primary file. Enter `q` to skip the optional business address file.
- If no file exists, the portal shows no controls and refuses the run before it schedules a worker.
- The portal binds a single primary file at submission without an extra prompt.
  Check each selected name at execution. If a selected file disappears, fail the run without a retry or a substitute.
  A blank business file answer still means skip. The terminal still accepts a corrected choice.
  If a selected file becomes unreadable, stop the portal run before Mist access.
  Report the file role and the error type without the path or rejected fields.

### 2. Business name (only if `.env BUSINESS_NAME` blank)
```
Enter business name for geocoding queries (e.g. "Starbucks"), or press Enter to skip: _
```
- Press Enter to omit the business name. A supplied name can persist in the local cache as part of the query.

### 3. Processing
- If either Mist list is incomplete, report the failure and keep all valid rows `UNMATCHED`.
- Only a complete inventory can establish an unknown serial. Only an unknown serial with a street can use fuzzy matching.
- If no row matches, skip resolver and browser setup. If site settings fail, omit that SNMP location.
- `tqdm` bar (suppressed when stdout is piped/non-interactive):
  `Geocoding sites: 45/200 [00:22, 2.1 site/s]`.
- Per-row failures log + classify `NO_RESULT`; audit continues (FR-013).

### 4. Comparison table (prettytable, 7 columns)
```
Site Name | Current Mist Address | CSV Address | SNMP Location | Suggested Address | Source | Issue Type
```
- SNMP Location + Suggested Address truncated to 40 chars in terminal (full in CSV).
- Only an attached terminal receives private columns. The portal receives counts and the selected report.
- A correction requires an interactive terminal for the before and after values. Never record these values in diagnostic logs.
- Each valid CSV row has one issue type. See the [classification table](../quickstart.md#what-each-classification-means).

### 5. Post-table prompt
```
Audit complete. Rows: 4, skipped: 1, cache hits: 2, external lookups: 1. 1 ADDRESS_MATCH, 2 MISSING_SUITE, 1 UNMATCHED

[1] Save comparison as CSV to data/ for review
[q] Quit without saving
Choice: _
```
- `[1]` -> `Saved to data/address_audit_YYYYMMDD_HHMMSS.csv`.
- `[q]` -> `No file saved. Exiting address audit.`
- An invalid response repeats the prompt. After a save, a separate review controls any corrections.
- The portal never permits corrections. After terminal approval, read the site again before the update.
  If the read fails or the ID or address differs, refuse the update. Repeat the audit to review the current value.
- Each run starts with zero counts. See the [counter definitions](../data-model.md#auditcounters).

---

## Invariants (acceptance-mapped)

| Invariant | Spec ref |
|-----------|----------|
| Report each valid row once. Count invalid rows separately. | SC-002, FR-008 |
| One issue type for each valid row | FR-008 |
| The audit and the report do not change Mist sites. Corrections require separate approval. | FR-012, SC-004 |
| No dependency on a Mist geocoding endpoint (none exists) | FR-006 |
| Nominatim <= 1 req/sec; identifies User-Agent | FR-014 |
| A direct CLI audit requires the flag or an active mode for selective, bounded browser lookups. | FR-006a |
| A cache hit needs no external resolution calls. | FR-007, SC-003 |
| All prompts via `safe_input()`; no bare `input()` | CR-003 |
| Output CSV in `data/`, timestamped, full values, header row | FR-010 |
