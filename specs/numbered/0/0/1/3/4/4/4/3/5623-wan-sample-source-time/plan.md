# Implementation Plan: Merge One VPN Peer Observation in the WAN Snapshot

**Spec**: `spec.md` in this folder (issue #5623)

## Technical Context

- Language: Python 3.15 with the pinned `mistapi` 0.64 SDK.
- Layers: collection (`collection/peer_insights.py`, `collection/snapshot_client.py`), domain (`domain/measurement.py`), integration (`integration/record_codec.py`), and presentation (`presentation/live_routes.py`).
- Storage: SQLite and ArangoDB history writers keep the existing atomic transaction and `unique` check.

## Design

1. `SampleMeasurement.ConflictError` gains an optional `family` and a classmethod `for_identity(message, identity)`. The family comes from the identity type only: `VPN peer` for `PeerPathIdentity`, `port` for `CircuitIdentity`, and `gateway` for `GatewayIdentity`. No identifier or source value enters the family.
2. `PeerObservationMerger` in `collection/peer_insights.py` has two methods:
   - `merge(org_id, rows)` groups rows by `(PeerPathIdentity, last_seen)`. Rows without a complete identity or without `last_seen` pass through unchanged.
   - `_combine(observation, row, identity)` copies each field that only one row supplies. It raises `ConflictError.for_identity` when two rows give different non-null values for one field.
3. `SnapshotClient.collect` merges `peers` right after `_peers` returns and before the scope check, the insights read, and the returned snapshot.
4. The two raise sites that compare sample payloads pass the identity to `for_identity`: `SampleReplayPolicy._require_same_source_data` and `SnapshotRates._rate_samples`. `SnapshotRates` raises for a gateway identity or a port identity.
5. The overview and port routes in `live_routes.py` add the family sentence when the family is set.

## Constraints

- Five-name limit: `measurement.py` keeps five top-level names, `record_codec.py` keeps five, and `peer_insights.py` goes from two to three.
- No new module. The nested source package guard counts direct modules per directory.
- Every new executable line gets an inline comment. The merge logs before and after its work.
- Operator text is ASCII, uses short sentences, and avoids semicolons and contractions (STE).
- The targeted peer refresh (`PeerQualityStats`) keeps its current behavior (FR-007).
- Port sampling and duplicate checks use only port rows whose `port_usage` is exactly `wan` (FR-008). The hourly port projection keeps every row.

## Test Plan

- Unit, `tests/unit/wan_performance/test_peer_insights.py`: complementary rows merge; identical rows merge; a disagreeing field raises with family `VPN peer`; rows with different `last_seen` stay separate; rows without `last_seen` stay separate.
- Unit, `tests/unit/wan_performance/test_snapshot_client.py`: OpenAPI-shaped peer rows collapse to one row, and `build_samples` yields one peer sample.
- Unit, `tests/unit/wan_performance/test_history_repository.py`: the port batch conflict has family `port`.
- Unit, `tests/unit/wan_performance/test_snapshot_records.py`: the rate-sample conflict has family `port`. A conflict between non-WAN port rows is excluded before duplicate detection. A conflict between WAN port rows blocks the batch with family `port`. Identical WAN port rows collapse to one sample. Only exact `wan` classification is sampled.
- E2E, `tests/e2e/web_portal/test_wan_performance_live.py::test_operator_sample_conflict_stops_refresh_without_publication`: two conflicting WAN port rows stop the refresh and publish nothing.
- E2E, `tests/e2e/web_portal/test_wan_performance_live.py`: complementary peer rows publish one snapshot through SQLite history; a disagreeing peer field returns HTTP 503 with the VPN peer sentence and writes no table; the port batch conflict includes the port sentence.

## Verification Commands

- `.\.venv\Scripts\python.exe -m pytest tests/unit/wan_performance -q -p no:cacheprovider`
- `.\.venv\Scripts\python.exe -m pytest tests/e2e/web_portal/test_wan_performance_live.py tests/e2e/web_portal/test_wan_performance_no_preview.py -q -p no:cacheprovider`
- `ruff check`, `black --check`, `mypy src/ --config-file pyproject.toml`, `pydocstyle`, `interrogate`, `vulture`, `bandit`, and the radon complexity gate on the changed files.
- `symbol-diff --base HEAD <file>` on each changed source file.
- `test-quality-analyzer --gate` against `origin/main`.
