# Feature Specification: Site Address Audit from CSV

**Feature Branch**: `1003-site-address-audit`
**Created**: 2026-06-29
**Status**: Released in #552. Follow-up verification covers the CLI and Operations portal.
**Input**: User description: "A new read-only menu option that reads a customer-provided tab-delimited CSV, matches rows to Mist sites via device serial number, pulls SNMP location vars as an extra reference, resolves/validates each address against free sources (internal CSV/SNMP comparison, Nominatim, and an optional Mist-dashboard UI autocomplete tier), and displays a CLI comparison table (old vs suggested) with an option to save results to CSV."

---

## Released behavior

Menu 195 replaced the proposed menu number in #552. The interactive default changed in #555.
The separate correction review in #561 replaced the proposed stub.
The [CLI contract](contracts/cli-contract.md) controls invocation and the [quickstart](quickstart.md) lists the current classifications.
For #5696, apply FR-006a to the direct CLI. A configured mode takes precedence over the flag.
The [research record](research.md) preserves the original proposals.

## Problem / Goal *(mandatory)*

### Problem

Operators need to compare customer serial numbers and expected addresses with Mist site records. A manual comparison has three risks:

1. **E911 inaccuracy** — Mist site addresses may be missing suite/unit numbers, have typos, or be completely wrong; emergency responders could be routed to the wrong location.
2. **SNMP location differences**: A site setting can contain a suite number that the Mist site address lacks.
3. **Manual comparison burden** — Operators currently export site lists and CSV files, then hand-compare rows in a spreadsheet — a slow, error-prone process for organizations with hundreds of sites.

The inventory comparison and the address audit use different input formats. The audit compares address evidence and reports one classification per valid row.

### Goal

Menu 195 provides a read-only audit that:

1. Ingests a tab-delimited customer CSV from `data/` (serial → address)
2. Resolves each row to a Mist site via device serial number lookup, with an address-fuzzy-match fallback
3. Enriches each site record with the `snmp_location` variable and SNMP config location field
4. Detects suite/unit discrepancies primarily from internal signals (customer CSV and SNMP location, which already carry suite/unit data), then validates the base street address against a free external geocoder (Nominatim), with an optional operator-driven Mist dashboard UI tier for Google-quality suite resolution on ambiguous cases
5. Assigns one final classification to each valid input row
6. Displays a prettytable comparison in the terminal
7. Offers to save the comparison as a CSV to `data/`
8. Leaves Mist unchanged during the audit and report save. Only a separate terminal review can approve a correction.

### Non-Goals

- Automatic site changes during an audit or a report save
- Batch geocoding via a paid external API (no new paid dependencies)
- Corrections from the Operations portal
- Integration with the existing `InventoryCSVComparator` workflow (different CSV schema and scope)
- Model-specific matching rules. All models use the same serial and street checks.

---

## User Scenarios & Testing *(mandatory)*

### User Story 1 — Full Address Audit: CSV to Comparison Table (Priority: P1)

As a NOC operator, I drop a customer-supplied tab-delimited CSV into `data/` and run the menu option so I can see, in a single terminal table, how each site's Mist address compares to the customer's expected address and the geocoded ground truth.

**Why this priority**: This is the entire value proposition. Without the comparison table, no other story delivers value. It exercises every subsystem end-to-end.

**Independent Test**: Place the four-row sample CSV in `data/`; run the menu option; confirm the table renders with all four rows classified and no unhandled exceptions.

**Acceptance Scenarios**:

1. **Given** a valid CSV at `data/audit_sample.tsv` with four rows matching known device serials, **When** the operator selects the menu option and chooses that file, **Then** the terminal displays a prettytable with columns: Site Name, Current Mist Address, CSV Address, SNMP Location, Suggested Address, Source, Issue Type — one row per CSV entry.
2. **Given** a valid CSV row, **when** the engine processes the row, **then** the row has one nonblank issue type.
3. **Given** a unique site with identical complete addresses, **when** the classifier finds no discrepancy, **then** it reports `ADDRESS_MATCH`.

---

### User Story 2 — Save Comparison Report to CSV (Priority: P2)

As a NOC operator, I want to save the comparison table to a timestamped CSV in `data/` so I can share it with the customer team for review without re-running the tool.

**Why this priority**: The table is ephemeral in the terminal; operators need a persistent artifact for customer-facing review without re-running an API-intensive workflow.

**Independent Test**: After the table renders, select `[1] Save comparison as CSV`; confirm a file matching `data/address_audit_*.csv` is created with a header row and one data row per table entry.

**Acceptance Scenarios**:

1. **Given** a rendered comparison table, **When** the operator selects `[1] Save comparison as CSV`, **Then** a file is written to `data/` with a timestamped filename (e.g., `address_audit_20260629_130930.csv`), a header row matching the table columns, and one data row per audited site.
2. **Given** the operator selects `[q] Quit without saving`, **When** the prompt is answered, **Then** no file is written and the tool exits cleanly.
3. **Given** the `data/` directory does not exist, **When** saving is attempted, **Then** the directory is created with `os.makedirs(exist_ok=True)` and the file is written successfully.

---

### User Story 3 — Unmatched and Fallback Rows (Priority: P3)

As a NOC operator, I need every CSV row accounted for in the output — including rows whose serial number cannot be found in Mist, so I can flag them for manual follow-up.

**Why this priority**: Real CSV files always contain edge cases (retired devices, data entry errors, staging serials). The audit is only trustworthy if unmatched rows are surfaced, not silently dropped.

**Independent test**: Use an unassigned serial and an unknown serial with the same matching street.
Only the unknown serial can use the `fuzzy` strategy. The Source column identifies the resolver, not the strategy.

**Acceptance Scenarios**:

1. **Given** a blank street or an unassigned device, **when** the engine matches rows, **then** it reports `UNMATCHED` without geocoding.
2. **Given** complete lists and an unknown serial, **when** the street meets the configured threshold, **then** the engine classifies the matching site.
3. **Given** a CSV row where the address field contains embedded newlines and leading/trailing whitespace, **When** the ingester parses it, **Then** the address is sanitized (whitespace collapsed, newlines removed) before any comparison.

---

### User Story 4 — Geocoding Cache and Rerun Efficiency (Priority: P3)

As a NOC operator running the audit a second time on the same or updated CSV, I want geocoding results to be served from a local SQLite cache so the rerun is fast and does not exhaust Mist API rate limits.

**Why this priority**: A cache hit avoids repeated Nominatim and browser searches. The audit still reads current Mist records.

**Independent Test**: Run the audit once; note wall-clock time. Run again immediately; confirm the second run completes at least 5× faster with "cache hit" log entries visible at DEBUG level.

**Acceptance Scenarios**:

1. **Given** a stored result, **when** the query and resolution mode match, **then** the resolver skips external lookups.
2. **Given** an empty cache, **when** the engine resolves a query, **then** it stores the result under the mode and normalized query.

---

### Edge Cases

- **CSV with zero matchable rows**: All rows flagged `UNMATCHED`; table renders with all `UNMATCHED` entries; no crash.
- **Empty address**: Report `UNMATCHED` with reason `empty_address`. Do not query the serial or geocoder.
- **No street validation**: Preserve usable internal or permitted browser evidence. Apply FR-013 if no tier supplies a suggestion.
- **Multiple CSV files in `data/`**: Operator is prompted to select one by index; `safe_input()` used; invalid input loops gracefully.
- **Single CSV file in `data/`**: Auto-selected without prompting.
- **SNMP location variable absent or empty**: Treated as missing; comparison proceeds with remaining candidates; no error.
- **HTTP 429**: The Mist SDK handles inventory and site retries. It warns and retries at most three times.
- **Mist inventory/site request returns a non-2xx HTTP status**: Log a warning, skip pagination, and use no records from the response.
- **Unassigned device**: Report `UNMATCHED` with reason `device_unassigned`. Do not try a fuzzy match.
- **Mall/multi-tenant building (ambiguous result)**: Multiple plausible business results (Tier 2 Nominatim, or Tier 3 UI autocomplete when enabled) -> classified `AMBIGUOUS`; first result's address shown in Suggested Address column.
- **`BUSINESS_NAME` env var absent and operator skips the prompt**: Raw address used as geocoding query (no business name prefix); behavior logged.
- **`rapidfuzz` not installed**: Fuzzy-match fallback disabled gracefully; rows that would have matched via fuzzy only are flagged `UNMATCHED`; a one-time WARNING logged at startup.
- **`scourgify` not installed**: Address normalization uses a regex-based fallback; one-time WARNING logged at startup.
- **Tab-delimited file that accidentally has a header row**: First row's `Col 0` will not parse as a numeric serial; flagged as a parse failure with reason "non-numeric serial"; processing continues on remaining rows.

---

## Module Architecture

The audit classes share typed records in `models.py`. The CLI and portal share the registered handler.

```
src/mist/resources/site/address_audit/
  __init__.py                # Package init; exports AddressAuditEngine for menu registration
  models.py                  # Dataclasses: AddressRow, MatchedSite, ResolverResult, AuditResult
  csv_ingester.py            # Read the primary address file.
  business_authority_ingester.py  # Index the optional business address file.
  perf.py                    # Measure the duration of audit phases.
  suite_patterns.py          # Share suite recognition rules.
  site_matcher.py            # SiteMatchingEngine  — serial -> site_id; fuzzy fallback
  snmp_enricher.py           # SNMPLocationEnricher — pull snmp_location and snmp_config.location
  address_resolver.py        # AddressResolver     — tiered resolution; Nominatim + cache (Tier 1/2)
  ui_geocoder.py             # MistUIGeocoder reads dashboard suggestions when permitted.
  audit_engine.py            # AddressAuditEngine  — orchestrator; menu entry point
  comparison_display.py      # ComparisonTableRenderer — prettytable build and print
  audit_reporter.py          # AddressAuditReporter — CSV save to data/
  address_corrector.py       # AddressCorrector handles a separate private review after a save.
```

`MistHelper.py` registers menu 195 and passes the direct CLI browser option to the engine.
`web_portal/services/operation.py` binds file choices and excludes corrections.

### Class Responsibility Summary

| Class | Responsibility | Key Methods |
|---|---|---|
| `CSVAddressIngester` | Read & sanitize tab-delimited CSV; yield `AddressRow` dataclass per valid row | `load(path)`, `sanitize_address(raw)` |
| `SiteMatchingEngine` | Resolve serial → `site_id` via Mist inventory; fuzzy fallback on normalized address | `match_serial(serial)`, `match_fuzzy(address, sites)` |
| `SNMPLocationEnricher` | Select a text location from the settings record. | `enrich(site_record)` |
| `AddressResolver` | Compare hints, validate streets, and use the local cache. | `resolve(candidates)`, `_validate_nominatim(candidates, query)` |
| `MistUIGeocoder` | Read dashboard suggestions with Playwright. | `geocode_via_ui(query)` |
| `AddressAuditEngine` | Orchestrate full audit pipeline; entry point for menu registration | `run(apisession, org_id)` |
| `ComparisonTableRenderer` | Build and print prettytable from list of `AuditResult` dataclasses | `render(results)` |
| `AddressAuditReporter` | Write comparison CSV to `data/` with timestamp filename | `save(results, output_dir)` |
| `AddressCorrector` | Review each correction after separate approval. | `review_and_apply(results)` |

---

## CSV Format & Data Contract

**Encoding**: UTF-8  
**Delimiter**: The reader accepts tabs and commas.
**Headers**: None (zero-indexed columns, no header row)  
**Quoting**: No quoting assumed; embedded quotes treated as literals

| Col | Field | Type | Notes |
|-----|-------|------|-------|
| 0 | Serial | string | Juniper device serial (numeric string, e.g. `2012233588`) |
| 1 | Model | string | Device model (e.g. `SSR130`); stored for display only |
| 2 | Address | string | Street address; may contain embedded whitespace/newlines |
| 3 | City | string | City name |
| 4 | State | string | Two-letter state code (e.g. `FL`) |
| 5 | Zip | string | 5-digit ZIP code |

**Sanitization rules applied by `CSVAddressIngester`**:
- Strip leading/trailing whitespace on all fields
- Replace internal newlines (`\n`, `\r\n`, `\r`) with a single space
- Collapse multiple consecutive spaces to one
- Count a short row or a missing or nonnumeric serial as a parse failure. Omit the field values from logs.

**Sample rows** (tab-delimited):
```
2012233588	SSR130	5550 N Military Traill Unit 200	Boca Raton	FL	33431
2012234081	SSR130	6000 Glades Rd Suite 1019A	Boca Raton	FL	33431
2017233102	SSR130	4103 14th St W Suite 101	Bradenton	FL	34205
2012233133	SSR130	459 Brandon Town Center Mall Suite 330	Brandon	FL	33511
```

---

## Address Classification States

Each valid row has one of the [eleven final classifications](quickstart.md#what-each-classification-means).
Count the states after the duplicate check, not before it.

---

## Interfaces & Behavior

### Menu Registration

`MistHelper.py` registers `AddressAuditEngine.run` through the menu 195 handler.
It does not register a separate correction command. See the [approval rules](contracts/cli-contract.md).

### Address Resolution Tiers

> **Critical design note**: Mist does **not** expose a public/authenticated geocoding REST endpoint. The `/api/v1/utils/geocoding` route assumed in the original draft does not exist in the `mistapi` SDK or in either OpenAPI spec (3.0 / 3.1); the `utils` namespace only contains SMS test endpoints. The Mist dashboard's address autocomplete calls Google Places **client-side from the browser** with a frontend key we cannot reuse server-side. Resolution is therefore tiered across sources that are actually free and available.

The customer CSV and the SNMP location field already carry suite/unit data on the majority of rows (the sample CSV has `Unit 200`, `Suite 1019A`, `Suite 101`, etc.). Internal signals are therefore the primary suite source; external geocoding is a validator, not the suite origin.

1. **Tier 1 — Internal candidate comparison (no network)**: Compare the Mist site address against the CSV address and the SNMP location. Detect the common case where Mist is missing a suite/unit that the CSV or SNMP value supplies. This catches most discrepancies with zero external calls.
2. **Tier 2 — Nominatim validation (free, no key)**: `https://nominatim.openstreetmap.org/search?q=<query>&format=json&limit=3`, rate-limited to <= 1 request/second per ToS. Reuses the existing `NominatimValidator` in `src/foundation/support/utils/address_utils.py`. Confirms the base street address resolves and is consistent; drives the `WRONG_STREET` classification. Nominatim/OSM does not reliably carry US retail suite numbers, so it validates the street, not the unit.
3. **Tier 3**: When FR-006a permits a browser, use Playwright to read dashboard suggestions for eligible rows. Never save a dashboard edit.
4. **Cache** — SQLite table `geocoding_cache` in `mist_data.db`, checked before any Tier 2/3 network/UI call.

**Query construction**:
- Compare house numbers from the business reference, customer file, Mist, and SNMP.
- Prefer a suite within the winning group. Break ties in the order above.
- If the numbers conflict without a reliable choice, report `CONFLICTING_HINTS` for review.
- Full query = `"{BUSINESS_NAME} {best_candidate}"` if `BUSINESS_NAME` is set; otherwise raw best candidate
- Query is normalized (lowercased, whitespace collapsed) before cache lookup

**Business name resolution**:
1. Read `BUSINESS_NAME` from `.env`
2. If absent/empty: prompt operator with `safe_input("Enter business name (or press Enter to skip): ")`
3. If operator presses Enter: resolve with address only (no business name prefix) — for private/internal addresses with no public business listing

### SNMP Location Pull

For each matched Mist site, pull two fields via the existing `apisession`:

```
site_settings["vars"]["snmp_location"]    -- custom variable key
site_settings["snmp_config"]["location"]  -- standard SNMP location OID
```

Use whichever is non-empty; if both are non-empty, prefer `snmp_config.location` as it is more authoritative (set by NOC, not provisioning). If neither is set, SNMP Location column shows `(none)`.

### CLI Post-Table Prompt

```
[1] Save comparison as CSV to data/ for review
[q] Quit without saving
```

Implemented in `ComparisonTableRenderer`; input via `safe_input()`. Invalid input loops with a one-line error message. No other options in this release.

---

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Menu 195 MUST call `AddressAuditEngine.run` from the CLI and portal.
- **FR-002**: `CSVAddressIngester` MUST accept tab-delimited files with zero header rows; MUST sanitize address fields (strip whitespace, collapse newlines); MUST skip and log rows where `Col 0` (serial) is empty after sanitization.
- **FR-003**: Select a single CSV or TSV file automatically. For multiple files, the terminal accepts a number and the portal accepts a listed name.
- **FR-003a**: Bind the portal selection at submission, including a single automatic choice. Recheck each selected name before use.
  If no files exist at submission, explain how to add a file. Do not start a worker.
  If a file disappears, stop without a replacement or a repeated prompt. Do not disclose the file name in the error.
  If a selected file becomes unreadable before the worker opens it, stop before Mist access.
  Keep input names and rejected row contents out of the run messages and diagnostic logs.
- **FR-004**: Match a nonblank street by serial first. Only an unknown serial can use fuzzy matching. The default threshold is 85 percent.
  An empty street, an unassigned device, or a failed match produces `UNMATCHED`.
- **FR-005**: Use `snmp_config.location` before `vars.snmp_location` from the verified settings. If neither supplies text, continue without SNMP evidence.
- **FR-005a**: For the optional business file, use the first unique match by site name, complete customer address, customer building, then Mist building.
  Building comparisons omit the suite. Ignore ambiguous matches. Keep the keys out of diagnostics.
- **FR-006**: `AddressResolver` MUST resolve addresses in tiers: Tier 1 compares internal candidates (CSV, SNMP, Mist) for suite/unit discrepancies with no network call; Tier 2 validates the base street address via Nominatim (reusing `NominatimValidator`) with a <= 1 request/second rate limit; MUST NOT depend on any Mist geocoding REST endpoint (none exists).
- **FR-006a**: Without a configured mode, `--menu 195` requires `--ui-geocode` to allow Tier 3.
  An explicit disabled mode always prohibits browser access. Interactive and portal runs retain the automatic default.
  Use Tier 3 only for missing or conflicting suite evidence. Keep results from different resolution modes separate.
- **FR-007**: Use `geocoding_cache` in `mist_data.db`. A hit skips external resolution, not the Mist inventory and settings reads.
- **FR-008**: `AddressAuditEngine` MUST count each valid row once after the duplicate check. Report skipped rows and resolution counts separately.
- **FR-009**: `ComparisonTableRenderer` MUST render a prettytable with columns: Site Name, Current Mist Address, CSV Address, SNMP Location, Suggested Address, Source, Issue Type.
- **FR-010**: After rendering, the operator MUST be offered `[1] Save CSV` and `[q] Quit`; selecting `[1]` MUST write a timestamped CSV to `data/` via `AddressAuditReporter`; no other choices exist in this release.
- **FR-011**: Corrections require a saved report, separate batch approval, and a visible private review with approval for each site.
- **FR-012**: The audit, report, and portal MUST NOT change Mist sites.
- **FR-013**: Catch and log lookup failures per row. Continue the audit with the remaining evidence.
  If no tier supplies a suggestion, report `MISSING_SUITE` when the internal comparison identifies a missing suite. Otherwise, report `NO_RESULT`.
- **FR-014**: Nominatim requests MUST be rate-limited to ≤ 1 request/second.
- **FR-015**: Before pagination, `AddressAuditEngine` MUST reject any inventory or site response without an integer 2xx HTTP status; rejected responses MUST yield no records.
- **FR-016**: If either list request or pagination fails, keep all rows unmatched. A failed inventory does not prove that a serial is unknown.
  A successful empty inventory still permits fuzzy matching against the site list.
- **FR-017**: Before an approved correction, require a successful site read with the reviewed ID and address.
  If the read fails or either value differs, refuse the correction. Do not alter the returned record.
- **FR-018**: Keep serials, site identifiers and address text out of matching and SNMP messages. Preserve the full comparison in the report.
- **FR-019**: Only use a successful site settings record. Ignore invalid location values and continue without unavailable evidence.
  Never add a log identifier to the SDK record. Read settings once per matched site per audit.
- **FR-020**: Omit site identifiers from correction logs. Do not copy exception text into logs, notices, or correction reports.
  Report a verified HTTP error status or the exception type. Keep the reviewed fields in the private CSV.
- **FR-021**: On a resolver, cache, or browser failure, log the failed action and exception type.
  Do not include the query, the browser endpoint, or the exception message. Continue the audit without the unavailable result.

### Coding-Standard Requirements (NON-NEGOTIABLE — from `agents.md` / `copilot-instructions.md`)

- **CR-001 Inline comments**: Every executable line in every new module MUST carry an inline comment explaining *why*, not just *what*.
- **CR-002 Action logging**: Write an INFO message before each meaningful operation and a DEBUG summary after it.
  Use ASCII only. Report counts and outcomes instead of private values.
- **CR-003 safe_input**: Every `input()` call MUST be replaced with `InputUtils.safe_input(prompt, context=<tag>)`; no bare `input()` calls in any new file.
- **CR-004 Class-based**: No standalone functions outside a class body in any new module; all logic lives inside the class defined in that module.
- **CR-005 5-Item Rule**: No new method exceeds 5 parameters / 25 lines / 5 nested blocks; orchestration that needs more state MUST be split into smaller private methods.
- **CR-006 Paths**: All file paths constructed with `os.path.join()` or `pathlib.Path`; no hardcoded separators.
- **CR-007 Import guard**: Check optional imports locally. A missing `rapidfuzz` or `scourgify` library must not stop the audit.

### Key Entities

- **`AddressRow`** — Dataclass representing one parsed CSV row: `serial`, `model`, `address`, `city`, `state`, `zip_code`.
- **`MatchedSite`**: Keep the site, location, `match_strategy`, `match_confidence`, and `unmatched_reason` together.
- **`ResolverResult`**: Keep the query, suggestion, source, confidence, `raw_response`, `ambiguous`, and `street_validated` evidence. See the [data model](data-model.md).
- **`AuditResult`** — Dataclass combining all above plus `issue_type` (str), `suggested_address` (str), and `source` (str); one per CSV row; drives both table and CSV output.
- **`geocoding_cache` table**: See the [SQLite schema and key rules](contracts/geocoding-cache-contract.md).

---

## Security & Secrets

- **Mist API session**: Passed through the existing `apisession` parameter already established by the menu framework; no new credential storage.
- **`BUSINESS_NAME` in `.env`**: Read via `python-dotenv`; treated as non-secret configuration (it is a public business name). No logging of `.env` file contents.
- **Nominatim ToS compliance**: The User-Agent header MUST identify MistHelper (e.g., `User-Agent: MistHelper/1.0 (address-audit)`); per Nominatim policy, no more than 1 request/second; no scraping.
- **No new API keys**: All resolution tiers are key-free — internal comparison uses data already in hand, Nominatim is open/keyless, and the optional Tier 3 reuses the operator's existing authenticated Mist dashboard session (no server-side key).
- **SQLite cache**: Protect `data/mist_data.db` and comparison reports as private files.
- **Business name**: The prompt does not change `.env`. The query and its cache key can contain the name.
- **SSL verification**: Follows the existing `skip_ssl_verify` flag pattern already present in `InventoryCSVComparator`; not bypassed by default.

---

## Constraints / Performance

- **No new required dependencies**: All production dependencies (`requests`, `prettytable`, `python-dotenv`, `mistapi`) are already in `requirements.txt`. `rapidfuzz` and `scourgify` are optional with graceful fallbacks.
- **Geocoding throughput**: A single validation can check two streets. Measure the warm audit through the report save as SC-001 and SC-003 specify.
- **SQLite cache write**: Must use `INSERT OR REPLACE` (upsert) to avoid duplicate-key errors on reruns.
- **Memory**: `AddressRow`, `MatchedSite`, `ResolverResult`, `AuditResult` dataclasses are all allocated in memory for the duration of the run; for typical deployments (< 2000 rows), peak memory is negligible.
- **Rate limit**: Both the resolver and the Nominatim validator use a 1.1-second interval.
- **Browser limits**: Apply the [browser policy and limits](contracts/ui-geocoder-contract.md) only when FR-006a permits access.
- **prettytable max width**: Truncate the Suggested Address and SNMP Location columns to 40 characters for terminal readability; full values written to CSV output.

---

## Test Plan *(mandatory)*

Use the project environment and the [synthetic walkthrough](quickstart.md). Keep the normal pytest configuration.

### Unit Tests (new, in `tests/unit/site/address_audit/`)

1. **`test_csv_ingester.py`**
   - Valid 4-row tab CSV parses to 4 `AddressRow` dataclasses
   - Row with embedded newline in address field is sanitized correctly
   - Row with empty serial is skipped; parse failure count = 1
   - Row with trailing/leading whitespace is trimmed on all fields
   - File-not-found raises a controlled exception (logged, not crash)

2. **`test_site_matcher.py`**
   - Serial found in mock Mist inventory → returns `MatchedSite` with `match_strategy = "serial"`
   - Serial not found → fuzzy fallback called with site list
   - Fuzzy match at ≥ 85 % → returns `MatchedSite` with `match_strategy = "fuzzy"`
   - Fuzzy match at < 85 % → returns `MatchedSite` with `match_strategy = "unmatched"`
   - `rapidfuzz` absent → fuzzy fallback returns unmatched; one WARNING logged

3. **`test_snmp_enricher.py`**
   - Site with both `vars["snmp_location"]` and `snmp_config.location` → returns `snmp_config.location`
   - Site with only `vars["snmp_location"]` → returns that value
   - Site with neither → returns `None`; no exception

4. **`test_address_resolver.py`**
   - Internal candidate comparison: CSV has suite, Mist does not -> returns suite-bearing canonical; zero network calls
   - Query with cache hit -> returns cached result; zero network calls made
   - Query with cache miss -> calls Nominatim (mocked); result written to cache
   - Without a suggestion, verify both internal results in FR-013. A Nominatim miss alone does not remove a suite suggestion.
   - Nominatim delay of 1 s enforced (monkeypatched `time.sleep` call count >= 1)
   - `MistUIGeocoder` is NOT invoked unless `ui_geocode=True` is passed (mocked Playwright; assert not called by default)

5. **`test_audit_engine.py`** (integration-style with mocked dependencies)
   - Exercise the final classification states, including duplicate and conflicting hints.
   - Zero-row CSV → empty `AuditResult` list; no exception
   - All-unmatched CSV → table rendered with all `UNMATCHED` rows

6. **`test_comparison_display.py`**
   - `render()` returns a non-empty string (prettytable output)
   - SNMP Location column truncated at 40 characters when > 40 chars long
   - `[1]` and `[q]` options presented after table

7. **`test_audit_reporter.py`**
   - `save()` writes CSV to a temp dir with expected header row
   - Filename contains a timestamp in `YYYYMMDD_HHMMSS` format
   - Preserve all eleven classifications in the report.

### Quality Gates

```
python -m py_compile MistHelper.py          # Must pass
ruff check src/mist/resources/site/address_audit/          # Must pass clean
black --check src/mist/resources/site/address_audit/       # Must pass clean
```

---

## Migration / Compatibility

- **No database schema changes to existing tables**: The new `geocoding_cache` table is additive; `mist_data.db` is created if absent; `CREATE TABLE IF NOT EXISTS` used.
- **No changes to existing `InventoryCSVComparator`**: The new feature does not touch `src/mist/resources/inventory/csv_comparator.py` or `AddressComparisonCounters`.
- **Menu registration**: Retain menu 195 and its existing `interactive_safe` category.
- **CLI**: Apply `--ui-geocode` only to menu 195. Do not change the process environment.
- **Backward compatibility**: Operators who never use the new menu option are unaffected.
- **Python**: Use the project minimum in `pyproject.toml`.

---

## Acceptance Criteria *(mandatory)*

The [task record](tasks.md) identifies the source and tests. The local walkthrough uses simulated Mist, Nominatim, and browser responses.

- [X] Read headerless tab files and prompt for multiple choices through `InputUtils.safe_input` (T006, `TestOperatorReview.test_file_choices_and_save`).
- [X] Check serial matching for nonblank streets. Log the strategy without identifiers (T013, T025, T039).
- [X] Select a valid SNMP location from both settings fields and show it in the comparison (T007, T033, T040).
- [X] Compare CSV, SNMP, and Mist addresses. Validate streets with Nominatim. Apply FR-006a to browser searches (T008, T029, T031).
- [X] Show seven terminal columns and one issue type per valid row (T009, T017, T033).
- [X] Save a timestamped CSV in `data/` with the comparison headers and full values (T020, T021).
- [X] Make no Mist changes during an audit, a report save, or a refused correction (T022, T033, T038, T042).
- [X] Reuse `mist_data.db` without new Nominatim or browser calls for unchanged queries. Record hits at DEBUG (T026, T027, T033).
- [X] Handle missing SNMP, unresolved addresses, and malformed rows (T006, T007, `TestClassify.test_no_result`).
- [X] Pass `python -m py_compile MistHelper.py`, `ruff check .`, and `black --check --diff .` (T032 and the local review for #5721).
- [X] Each executable line in each new module has an inline explanation. Each meaningful action has an INFO message before it and a DEBUG summary after it. All log templates use ASCII (T043).
  The review covers file selection, reads, matching, resolution, caching, browser use, classification, reports, and correction decisions.
- [X] Limit methods to five explicit parameters, 25 lines, and five nested blocks. The syntax tree scan covers all 14 audit modules (#5721).
- [X] Use `InputUtils.safe_input()` for keyboard input. The same scan found no bare `input()` call.

---

## Implementation Notes (AI Hints)

> These notes are for the AI/developer implementing the feature. They do not define requirements — they describe the expected implementation path.

1. **Start with dataclasses first** (`AddressRow`, `MatchedSite`, `ResolverResult`, `AuditResult` in a new `src/mist/resources/site/address_audit/models.py`). Every class that produces or consumes these types can then be written with clear type hints.

2. **Reuse `InputUtils.safe_input()`** from `src/foundation/support/utils/input_utils.py`; do not create new input wrappers.

3. Use `data/mist_data.db` and the [cache contract](contracts/geocoding-cache-contract.md). Close each connection after its transaction.

4. **There is NO Mist geocoding REST endpoint.** Do not attempt `apisession.get("/api/v1/utils/geocoding", ...)` — it returns 404. Verified absent from the `mistapi` SDK (`api/v1/utils/` has only SMS test endpoints) and from both OpenAPI specs. Resolution tiers:
   - **Tier 1 (internal)**: compare normalized Mist address vs CSV vs SNMP location; if CSV/SNMP carry a suite the Mist address lacks, that is the suggested correction — no network call.
   - **Tier 2 (Nominatim)**: reuse `NominatimValidator` in `src/foundation/support/utils/address_utils.py` (`validate()` / `_geocode_address()`); validates the base street, drives `WRONG_STREET`. Honor the 1 req/sec ToS and the existing `User-Agent` convention.
   - **Tier 3**: Follow FR-006a. If the browser or search field is unavailable, use the base cache and resolution path.

5. **Fuzzy matching**: Compare the address, city, and state by site ID. Use `FUZZY_MATCH_THRESHOLD` to change the default threshold.

6. **Classification**: Use `AddressAuditEngine._classify` for resolved rows. Count final states after duplicate detection.

7. **Display**: `ComparisonTableRenderer._truncate` limits only the two long terminal fields. Do not change the `AuditResult` values.

8. **Correction boundary**: Keep the approval flow separate from the audit and the CSV save. See FR-011.

9. **Responsibilities**: See the [class contracts](contracts/class-contracts.md) for the engine and resolver stages.

10. **Existing `AddressComparisonCounters`** at `src/mist/resources/inventory/csv_comparator.py` should NOT be reused for this feature; create fresh counters inline in `AddressAuditEngine` or a lightweight dataclass to avoid coupling the two workflows.

---

## UI Behavior

### File Selection Prompt (multiple CSVs in `data/`)

```
Available CSV files in data/:
  [1] audit_sites_june.tsv
  [2] addresses_boca_raton.tsv
  [3] customer_export_20260628.tsv

Select file number: _
```

- The terminal also accepts an exact file name. For an invalid choice, it shows the valid range and repeats the prompt.
- Implemented with `safe_input()` in a loop

### Business Name Prompt (if `BUSINESS_NAME` not in `.env`)

```
Enter business name for geocoding queries (e.g. "Starbucks"), or press Enter to skip: _
```

- The operator enters the name once per run. The local cache can retain the query.
- If skipped, address is geocoded without a business name prefix

### Progress Indicator

- `tqdm` progress bar (`tqdm` already present in requirements) for the geocoding loop: `"Geocoding sites: 45/200 [00:22, 2.1 site/s]"`
- Suppress bar when running in non-interactive mode (piped stdout)

### Comparison Table (prettytable)

| Site Name | Current Mist Address | CSV Address | SNMP Location | Suggested Address | Source | Issue Type |
| --- | --- | --- | --- | --- | --- | --- |
| Store 1 | 100 Main St | 100 Main St Suite 5 | 100 Main St | 100 Main St Suite 5 | Internal | MISSING_SUITE |

The terminal limits SNMP Location and Suggested Address to 40 characters. The CSV retains both full values.
Both outputs use the full classification name. The portal shows counts instead of the private table.

### Post-Table Prompt

```
Audit complete. Rows: 4, skipped: 1, cache hits: 2, external lookups: 1. 1 ADDRESS_MATCH, 2 MISSING_SUITE, 1 UNMATCHED

[1] Save comparison as CSV to data/ for review
[q] Quit without saving

Choice: _
```

- One-line summary precedes the prompt
- Save confirmation: `"Saved to data/address_audit_20260629_130930.csv"`
- Exit confirmation: `"No file saved. Exiting address audit."`

---

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Operators complete an address audit of up to 500 sites in under 15 minutes on a warm geocoding cache (from running the audit once to producing a saved CSV).
- **SC-002**: Each valid row appears once with a nonblank issue type. The summary reports invalid rows separately.
- **SC-003**: On a second identical run, external resolution calls (Nominatim/UI) are zero (all cache hits); rerun completes in under 30 seconds for a 200-row CSV.
- **SC-004**: The audit and report save change zero Mist site records. A refused correction changes zero records.
- **SC-005**: All quality gates (`py_compile`, `ruff`, `black`) pass after the feature is merged.
- **SC-006**: Graceful degradation confirmed: if `rapidfuzz` is absent, the tool completes the audit (with unmatched fuzzy rows) rather than crashing.

---

## Assumptions

- `mist_data.db` may already exist with other tables from prior MistHelper operations; `CREATE TABLE IF NOT EXISTS` handles this safely.
- The customer CSV contains only SSR/gateway device serials; non-gateway serials are not an expected input but will be processed through the same pipeline (serial lookup will either match or miss).
- Tab-delimited files use `.tsv` or `.csv` extension; the file-picker in `data/` filters for both.
- The `data/` directory is always present or can be created; no elevated permissions are required on the deployment host.
- The operator runs the tool in a terminal wide enough to display prettytable output (minimum 120 columns); no fallback table format is required for v1.
- `python-dotenv` `load_dotenv()` is already called at MistHelper startup; no duplicate call needed in the new module.
- The optional browser requires an authenticated Mist dashboard. The audit does not store dashboard credentials.

---

## Resolved questions

- **OQ-001**: The operator signs in through the browser. See the [connection modes](contracts/ui-geocoder-contract.md).
- **OQ-002**: The [browser contract](contracts/ui-geocoder-contract.md) describes selector updates and the response to a missing field.
- **OQ-003**: The separate approval workflow in #561 uses `getSiteInfo` and `updateSiteInfo`. See FR-011.
