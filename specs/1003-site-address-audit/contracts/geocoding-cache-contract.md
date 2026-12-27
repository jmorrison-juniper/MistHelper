# Contract: `geocoding_cache` SQLite Table

Additive cache table in the canonical `data/mist_data.db`. Read before any Tier 2/3
external call; upserted after a resolve. No existing tables touched.

## DDL (idempotent)

```sql
CREATE TABLE IF NOT EXISTS geocoding_cache (
    query_key      TEXT PRIMARY KEY,   -- Prefix the normalized query with the available resolution path.
    canonical_addr TEXT,               -- NULL means that the resolver supplied no address.
    source         TEXT,               -- internal | nominatim | mist_ui
    confidence     REAL,               -- 0.0 .. 1.0
    raw_json       TEXT,               -- raw tier payload (JSON string) for debug/audit
    cached_at      TEXT                -- ISO-8601 UTC timestamp
);
```

## Operations

| Op | SQL shape | When |
|----|-----------|------|
| Ensure | `CREATE TABLE IF NOT EXISTS ...` | once per run, before first lookup |
| Read | `SELECT canonical_addr, source, confidence, raw_json FROM geocoding_cache WHERE query_key = ?` | before Tier 2/3 |
| Upsert | `INSERT OR REPLACE INTO geocoding_cache (query_key, canonical_addr, source, confidence, raw_json, cached_at) VALUES (?,?,?,?,?,?)` | after resolve |

## Rules

- **Key**: Convert the query to lowercase and replace repeated whitespace with one space.
  Prefix it with `ui:` only when the connected browser can check this row. Otherwise, use `base:`.
  Old entries have no prefix. The first lookup for each mode creates a new entry without deleting old data.
- **Cache hit**: Return `ResolverResult(source="cache")` and increment `cache_hits`.
  Skip Nominatim and browser lookups for the query. Refresh Mist inventory and site settings on each run.
  Use a digest instead of the address in the diagnostic log.
- **Upsert** (`INSERT OR REPLACE`) -> no duplicate-key errors on rerun.
- **Negative caching**: A hit with a null `canonical_addr` skips external resolution.
  The engine still checks internal evidence before it assigns the issue type (FR-013).
- **DB path**: resolve to `data/mist_data.db` (constitution-fixed location), built
  with `os.path.join`. Single path constant in `AddressResolver`.
- **Privacy**: Treat local query text, addresses, and `raw_json` as private data.
  A query can include a business name. Do not include the query in diagnostics.
- **Migration**: purely additive; `mist_data.db` created if absent. No
  `ENDPOINT_PRIMARY_KEY_STRATEGIES` entry needed (local cache, not a multi-backend export).
