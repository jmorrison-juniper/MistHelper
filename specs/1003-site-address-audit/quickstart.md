# Quickstart: Site Address Audit from CSV

Operator run guide + developer verification for the `1003-site-address-audit` feature.

---

## Operator: run an audit

1. **Place the CSV** in `data/` (tab-delimited, no header row, UTF-8). Columns:
   `serial  model  address  city  state  zip` (tab-separated). Example:
   ```
   2012233588	SSR130	5550 N Military Traill Unit 200	Boca Raton	FL	33431
   2012234081	SSR130	6000 Glades Rd Suite 1019A	Boca Raton	FL	33431
   ```
2. **(Optional) set a business name** in `.env`:
   ```
   BUSINESS_NAME=Starbucks
   ```
   If blank, the tool prompts once at run start (Enter to skip).
3. Start MistHelper and select menu 195. For direct use, run `python MistHelper.py --menu 195`.
4. **Select the CSV** (auto-selected if only one in `data/`).
5. Select the optional business address file, or enter `q` to skip it.
6. Review the seven columns and the issue type for each valid row.
7. Enter `1` to save the full values to `data/address_audit_YYYYMMDD_HHMMSS.csv`, or enter `q` to quit.
8. For a read-only audit, decline the separate correction prompt if it appears.

The summary counts valid rows separately from skipped rows. It shows final classifications after duplicate detection.
See [menu 195](../../documentation/cli-reference.md#menu-195) for cache and service lookup counts.

### Optional Tier 3 (Google-quality suite resolution)

Run `python MistHelper.py --menu 195 --ui-geocode` to request browser geocoding.
See [Menu 195](../../documentation/cli-reference.md#menu-195) for the environment settings and interactive defaults.
If a browser opens, sign in to the Mist dashboard.
The default limits are 20 seconds per lookup and 50 lookups per run.

---

## What each classification means

| State | Meaning | Action |
|-------|---------|--------|
| `ADDRESS_MATCH` | Mist agrees with resolved result | none |
| `MISSING_SUITE` | CSV/SNMP/UI has suite; Mist lacks it | review |
| `WRONG_STREET` | Street differs beyond suite | review |
| `CSV_BETTER` | CSV/SNMP more specific than Mist | review |
| `MIST_BETTER` | Mist already most specific | none |
| `AMBIGUOUS` | Multiple plausible results (mall) | manual |
| `NO_RESULT` | Nothing resolved | manual |
| `UNMATCHED` | No site paired by serial/fuzzy | follow-up |
| `MISSING_NUMBER` | The Mist address lacks a house number. | Review the street. |
| `CONFLICTING_HINTS` | The sources disagree about the building. | Verify the building. |
| `DUPLICATE_ADDRESS` | Multiple sites share the same final address. | Verify each site. |

---

## Developer: verify the feature

### Quality gates (must pass)
```powershell
python -m py_compile MistHelper.py
ruff check src/mist/resources/site/address_audit/
black --check src/mist/resources/site/address_audit/
```

### Unit tests
```powershell
python -m pytest tests\unit\site\address_audit tests\integration\site\address_audit -q
```
The tests cover CSV input, matching, SNMP, browser permission, cache reuse, classification, table output, and the saved report.

### Repeat the acceptance walkthrough

Run `python -m pytest tests\integration\site\address_audit\test_geocoding_cli.py -k TestAuditWalkthrough -q`.
The tests use a temporary database, synthetic files, and simulated service replies. They require no live account.
The cases exercise file selection, SNMP, duplicate detection, an absent fuzzy matcher, invalid input, and a refused correction.
Each warm run includes a CSV save. Verify 200 rows in less than 30 seconds and 500 sites in less than 15 minutes.
Expect one cache hit per row, no external lookups, and no Mist updates.
The matching unit tests also cover an unknown serial with a matching street and the warning for an absent matcher.

---

## Boundaries (do NOT cross)

- No Mist geocoding REST call (the endpoint does not exist).
- Do not approve site corrections during this procedure. The separate correction review can change Mist sites.
- No new required dependencies; `rapidfuzz`/`scourgify` are optional with fallbacks.
- ASCII-only logs; `safe_input()` everywhere; every executable line commented;
  info-before/debug-after every action.
