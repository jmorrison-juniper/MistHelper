# Phase 1 Data Model: Site Address Audit from CSV

All entities are Python `@dataclass` types in `src/mist/resources/site/address_audit/models.py`
(one module, one cohesive "models" responsibility). Plus one SQLite table.

Conventions: full-word field names; type hints required; ASCII-only; no logic in
dataclasses beyond trivial defaults (logic lives in the owning classes).

---

## Entity: `AddressRow`

One parsed, sanitized CSV row.

| Field | Type | Notes |
|-------|------|-------|
| `serial` | `str` | CSV col 0; Juniper device serial (numeric string). Required & non-empty (else row skipped at ingest). |
| `model` | `str` | CSV col 1; display only. |
| `address` | `str` | CSV col 2; sanitized (whitespace collapsed, newlines removed). |
| `city` | `str` | CSV col 3. |
| `state` | `str` | CSV col 4; 2-letter code. |
| `zip_code` | `str` | CSV col 5; 5-digit. |

**Validation**: Require a numeric serial after the reader removes surrounding whitespace.
Malformed rows (empty/non-numeric serial) are skipped and counted, not emitted.

**Produced by**: `CSVAddressIngester.load()`.

---

## Entity: `MatchedSite`

A CSV row resolved (or not) to a Mist site.

| Field | Type | Notes |
|-------|------|-------|
| `site_id` | `str \| None` | Mist site UUID; `None` when unmatched. |
| `site_name` | `str \| None` | Display name; `None` when unmatched. |
| `mist_address` | `dict[str, Any]` | `{"address","city","state","zip"}` from the Mist site record. |
| `snmp_location` | `str \| None` | Populated later by `SNMPLocationEnricher`; `None`/`(none)` when absent. |
| `match_strategy` | `str` | One of `"serial"`, `"fuzzy"`, `"unmatched"`. |
| `match_confidence` | `float` | 1.0 for serial; rapidfuzz score/100 for fuzzy; 0.0 for unmatched. |
| `unmatched_reason` | `str` | An empty string for matches. Otherwise `empty_address`, `device_unassigned`, `serial_not_found`, or `no_fuzzy_match`. |

An empty street or unassigned device ends matching. Only `serial_not_found` permits an address comparison.
The default threshold is 85 percent. The comparison replaces that intermediate reason with the final result.

**Produced by**: `SiteMatchingEngine.match_serial()` / `match_fuzzy()`; enriched by
`SNMPLocationEnricher.enrich()`.

---

## Entity: `ResolverResult`

Output of the tiered resolver for one site's best-candidate query.

| Field | Type | Notes |
|-------|------|-------|
| `query` | `str` | The query string built from best candidate (+ optional business name). |
| `canonical_address` | `str \| None` | If the resolver returns `None` for this field, the engine checks internal evidence (FR-013). |
| `source` | `str` | One of `"internal"`, `"nominatim"`, `"mist_ui"`, `"cache"`. |
| `confidence` | `float` | 0.0-1.0. |
| `raw_response` | `dict[str, Any]` | Raw tier payload (Nominatim JSON / UI capture); persisted to cache as `raw_json`. |
| `ambiguous` | `bool` | `True` when multiple plausible results (mall scenario) -> drives `AMBIGUOUS`. |
| `street_validated` | `bool` | True when Nominatim confirms the street. The cache retains this flag. |

**Produced by**: `AddressResolver.resolve()` (Tiers 1-2 + cache) and optionally
`MistUIGeocoder.geocode_via_ui()` (Tier 3).

---

## Entity: `AuditResult`

The per-row result that drives BOTH the table and the saved CSV. Composes the above.

| Field | Type | Notes |
|-------|------|-------|
| `address_row` | `AddressRow` | Original CSV input. |
| `matched_site` | `MatchedSite` | Match outcome (+ SNMP). |
| `resolver_result` | `ResolverResult \| None` | `None` for `UNMATCHED` rows (no resolution attempted). |
| `issue_type` | `str` | One final classification for each valid row. |
| `suggested_address` | `str` | Best correction to display (full value; truncated only in terminal). |
| `source` | `str` | `Internal`, `Internal+OSM`, `Nominatim`, `Google (Mist UI)`, `Cache`, or `-`. This field does not identify the matching strategy. |

**One per CSV row** -- 100% row accountability (SC-002). No row silently dropped.

**Produced by**: `AddressAuditEngine._resolve_and_classify()`.

---

## AuditCounters

Each audit owns a new set of counters. The inventory comparison uses separate counters.

| Field | Type | Notes |
|-------|------|-------|
| `total_rows` | `int` | CSV rows emitted by ingester. |
| `parse_failures` | `int` | Nonblank rows with too few columns or an invalid serial. |
| `by_state` | `dict[str, int]` | Counts for observed states after duplicate detection. The sum equals `total_rows`. |
| `cache_hits` | `int` | Queries that used a stored result, including repeats within the run. |
| `external_calls` | `int` | One per Nominatim validation and one per browser search. Exclude HTTP retries and Mist inventory reads. |

**Used by**: post-table one-line summary; not persisted.

---

## Classification States

Use one of the [eleven classifications](quickstart.md#what-each-classification-means) for each valid row.
An unmatched row contributes to the summary but does not require a resolver.

---

## SQLite Table: `geocoding_cache`

The [cache contract](contracts/geocoding-cache-contract.md) defines the columns, mode prefixes, and migration rules.
The cache permits a null `canonical_addr`. A hit restores the original query without its mode prefix.

---

## Entity Relationships

```text
AddressRow (1) ---ingested---> CSVAddressIngester
   |
   v  (serial / fuzzy)
MatchedSite (1) <---enriched--- SNMPLocationEnricher (snmp_location)
   |
   v  (best-candidate query)
ResolverResult (0..1) <--- AddressResolver (Tier1 internal / Tier2 Nominatim / cache)
   |                   \--- MistUIGeocoder (Tier3, optional)
   v
AuditResult (1 per AddressRow) ---> ComparisonTableRenderer (terminal, truncated)
                               \---> AddressAuditReporter (CSV, full values)

AuditCounters (1 per run) ---> post-table summary line
geocoding_cache (SQLite) <--> AddressResolver (read-before / upsert-after)
```
