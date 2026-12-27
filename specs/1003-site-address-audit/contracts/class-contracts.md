# Contract: Class Interfaces (`src/mist/resources/site/address_audit/`)

Internal contracts for the audit classes. Each method lists signature, behavior, and
the mandated logging/error envelope. Every method MUST obey the Five-Item Rule
(<=5 params, <=25 lines, <=5 nested blocks), carry inline why-comments on every
executable line, and log `info` before / `debug` after the meaningful action.

---

## `CSVAddressIngester` (`csv_ingester.py`)

```python
def load(self, path: str) -> tuple[list[AddressRow], int]: ...
def sanitize_address(raw: str) -> str: ...
```

- `load(path)`: open tab-delimited UTF-8 file (no header); yield one `AddressRow`
  per valid row; return `(rows, parse_failure_count)`. Skip+count rows whose col 0
  is empty/non-numeric after strip. File-not-found -> controlled exception (logged,
  not a crash). `info` "Starting CSV ingestion from %s"; `debug` "Ingested %d rows, %d parse failures".
- `sanitize_address(raw)`: strip; replace `\n`/`\r\n`/`\r` with single space;
  collapse repeated spaces. Pure string transform.

---

## `BusinessAuthorityIngester` (`business_authority_ingester.py`)

`match(row, site, index)` returns the first unique address in the order from FR-005a.
If no key identifies one row, return an empty dictionary. Do not record the key in logs.

## `SiteMatchingEngine` (`site_matcher.py`)

```python
def match_serial(self, serial: str) -> MatchedSite: ...
def match_fuzzy(self, address: str, sites: list[dict[str, Any]]) -> MatchedSite: ...
```

- `match_serial`: look up serial in Mist device inventory (via `mistapi`); resolve
  `device.site_id` -> site. Hit -> `MatchedSite(match_strategy="serial", confidence=1.0)`.
  Device found but `site_id` null -> `unmatched` with `unmatched_reason="device_unassigned"`; never
  fuzzy. Miss -> `unmatched` with `unmatched_reason="serial_not_found"`, then the engine delegates
  to `match_fuzzy`. An empty street never reaches either lookup (`AddressAuditEngine._match_row`).
- `match_fuzzy`: `rapidfuzz.process.extractOne(query, choices, score_cutoff=THRESHOLD)`
  (default 85, `.env FUZZY_MATCH_THRESHOLD`). >=cutoff -> `match_strategy="fuzzy"`,
  `confidence=score/100`. Below -> `unmatched`. `rapidfuzz` absent -> `unmatched` +
  one warning for the matcher. Matching logs omit addresses, serials, and site identifiers.
- Rate-limit/429 handling on inventory/site reads: back-off, retry up to 3, WARNING per retry.

---

## `SNMPLocationEnricher` (`snmp_enricher.py`)

```python
def enrich(self, site_record: dict[str, Any]) -> str | None: ...
```

- The engine passes the settings record from HTTP 200 or an empty dictionary for an unavailable record.
  Ignore nontext locations and malformed sections. Log the source field only.
- Read `vars.snmp_location` and `snmp_config.location` from the site settings.
  Both present -> return `snmp_config.location` (authoritative). One present ->
  return it. Neither -> `None`. MUST NOT raise on absence. `info` before fetch,
  `debug` after with which source won.

---

## `AddressResolver` (`address_resolver.py`)

```python
def resolve(self, candidates: ResolveCandidates) -> ResolverResult: ...
def _compare_internal(self, candidates: ResolveCandidates) -> ResolverResult | None: ...
def _validate_nominatim(self, candidates: ResolveCandidates, query: str) -> ResolverResult | None: ...
def _build_query_key(query: str) -> str: ...
def _from_cache(self, key: str) -> ResolverResult | None: ...
def _to_cache(self, key: str, result: ResolverResult) -> None: ...
def _ensure_cache_table(conn: sqlite3.Connection) -> None: ...
```

- `resolve(candidates)`: single config object (`ResolveCandidates` dataclass:
  `mist_address`, `csv_address`, `authoritative_address`, `snmp_location`, `business_name`, `ui_geocode`) to
  honor the <=5-param rule. Order: build query key -> `_from_cache` (hit ->
  `source="cache"`, return) -> `_compare_internal` (Tier 1) -> `_validate_nominatim`
  (Tier 2) -> optional Tier 3 (delegated to `MistUIGeocoder` when `ui_geocode` and
  row warrants it) -> `_to_cache`. If resolution fails, return `ResolverResult(canonical_address=None)`.
  The engine checks internal evidence before classification (FR-013). A cache error does not discard a suggestion.
- `_validate_nominatim`: compose existing `NominatimValidator.validate(mist, comp)`;
  enforce <=1 req/sec (validator's `RATE_LIMIT_DELAY` + a guarded `time.sleep`);
  reuse its User-Agent.
- `_build_query_key`: lowercase + collapse whitespace.
- Cache I/O: `_ensure_cache_table` (CREATE IF NOT EXISTS), `_from_cache` SELECT,
  `_to_cache` INSERT OR REPLACE. DB path resolves to `data/mist_data.db` (constitution).

---

## `MistUIGeocoder` (`ui_geocoder.py`) -- OPTIONAL Tier 3

```python
def geocode_via_ui(self, query: str) -> ResolverResult | None: ...
def _perform_lookup(self, page: Any, query: str) -> list[str]: ...
```

- Apply the [browser policy](cli-contract.md#entry). Read the dashboard address field through
  Playwright, types `query`, reads top suggestion(s). Multiple suggestions ->
  `ambiguous=True`. Bounded by per-lookup timeout (default 20 s) and max lookups/run
  (default 50). Fail-soft: any selector/timeout/exception -> WARNING + return `None`
  and preserve usable evidence from the other sources. See [the browser contract](ui-geocoder-contract.md).

---

## `AddressAuditEngine` (`audit_engine.py`) -- orchestrator + menu entry

```python
def run(self, apisession, org_id: str, *, ui_geocode: bool | None = None) -> None: ...  # None selects interactive mode.
def _audit_rows(self, apisession, org_id, rows, ctx) -> list[AuditResult]: ...
def _resolve_and_classify(self, rows, matched, resolver, ctx) -> list[AuditResult]: ...
def _finish(self, results, apisession, counters: AuditCounters) -> None: ...
```

- `run` selects the input and creates one audit context. The audit and report do not change Mist.
- `_audit_rows` loads inventory, matches rows, and reads site settings. Only an interactive terminal shows progress.
- `_get_all` checks each SDK page before it accepts any records. An incomplete list returns `None`, not an empty list.
  If either list fails, `_load_mist_data` withholds both lists. The report retains every valid row as `UNMATCHED`.
- `_resolve_and_classify` counts final states after duplicate detection. An unmatched batch needs no external lookups.
- `_finish` sends only `AuditCounters` to the public prompt. A save does not approve a correction.

---

## `ComparisonTableRenderer` (`comparison_display.py`)

```python
def render(self, results: list[AuditResult]) -> str: ...
def prompt_post_table(self, counters: AuditCounters) -> str: ...
```

- `render` returns the seven-column table. Only a private terminal receives the printed table.
  The terminal limits SNMP Location and Suggested Address to 40 characters each.
- `prompt_post_table`: print one-line summary, then loop `safe_input()` offering
  `[1] Save CSV` / `[q] Quit`; invalid input re-prompts with a one-line error;
  returns the chosen action.

---

## `AddressAuditReporter` (`audit_reporter.py`)

```python
def save(self, results: list[AuditResult], output_dir: str = "data") -> str: ...
```

- Write CSV to `output_dir` (default `data/`) with `os.makedirs(exist_ok=True)`;
  timestamped name `address_audit_YYYYMMDD_HHMMSS.csv`; header row matches the 7
  table columns; FULL (untruncated) values. Return the written path. Path built with
  `os.path.join`.

---

## `AddressCorrector` (`address_corrector.py`)

```python
def correctable(self, results: list[AuditResult]) -> list[AuditResult]: ...
def review_and_apply(self, results: list[AuditResult]) -> list[CorrectionOutcome]: ...
```

- Only a separate batch approval permits the private site review. The portal does not allow corrections.
- Each site requires a visible before and after comparison and a separate approval. Refusal skips that site.
- Log the decision without the identifier. On an exception, report an HTTP error code or the exception type, never the message.
- `_update_site_address` requires HTTP 200, the reviewed site ID, and the same address after the display trims outer spaces.
  If verification fails, return `None` without a request to change the site. Otherwise, send a copy and return the update result.

---

## `models.py`

Defines `AddressRow`, `MatchedSite`, `ResolverResult`, `AuditResult`,
`AuditCounters`, and the `ResolveCandidates` config dataclass. No behavior.
