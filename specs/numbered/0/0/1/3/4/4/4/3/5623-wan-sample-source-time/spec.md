# Feature Specification: Merge One VPN Peer Observation in the WAN Snapshot

**Feature Branch**: `pr/4208/jmorrison-juniper-4200-migrate-mistwanperformance` (the PR #4208 branch, no new branch)
**Issue**: #5623, "Runtime: WAN sample conflict in one poll blocks snapshot publish"
**Related**: #5593 (operator message), #4681 (duplicate rejection rule), #4793 (history replay policy)
**Status**: Draft

## Problem

An overview refresh stops with a sample conflict. The portal publishes no snapshot, so the overview stays empty. The conflict comes from the current poll batch. The logged sample time equals the snapshot poll instant, so no stored row can match it. `SampleReplayPolicy.unique` raises it before any database read.

The VPN peer search returns more than one row for one full path. The OpenAPI example for `GET /api/v1/orgs/{org_id}/stats/vpn_peers/search` shows two rows with the same full path and the same `last_seen`. One row carries tunnel fields (`auth_algo`, `ike_version`, `is_active`, `up`, `uptime`). The other row carries quality fields (`latency`, `mos`, `mtu`, router names). The snapshot gives every peer row the poll instant. Both rows then share one natural key with different payloads, and the whole batch stops.

## Evidence

- E1: `documentation/mist-api-openapi3json.json`, the `vpn_peers/search` 200 example. Two rows share `mac`, `peer_mac`, `peer_port_id`, `peer_site_id`, `port_id`, `site_id`, `type`, and `last_seen`. Their field sets are complementary.
- E2: `src/interfaces/wan_performance/collection/snapshot_records.py`, `SnapshotRecords.build_samples`. Each peer row takes the poll instant as its sample time.
- E3: `src/interfaces/wan_performance/integration/record_codec.py`, `SampleReplayPolicy.unique`. Two payloads at one natural key stop the write before any database read.
- E4: `documentation/mist-api-openapi3json.json`, `vpn_peer_stat`. The item schema has no `timestamp` field. `last_seen` is the only observation time.
- E5: `documentation/mist-api-openapi3json.json`, `stats_switch_port`. The item schema has no time field either. The OpenAPI ports search accepts `start`, `end`, and `duration` (default `1d`), but the pinned SDK wrapper `searchOrgSwOrGwPorts` does not expose them. The port side therefore keeps the server default window in this release.
- E6: `src/operations/exporting/export/org_device_stats_exporter.py`, `vpn_peer_stats`. The existing exporter writes every returned VPN peer row without merging.
- E7: `tests/unit/wan_performance/test_peer_insights.py`, `test_collect_rejects_duplicate_full_identity_without_source_timestamp`. The targeted peer refresh rejects any duplicate full identity. That rule stays.

## User Scenarios

### User Story 1: Complementary peer rows publish one snapshot (Priority: P1)

An operator refreshes the overview. The VPN peer search returns two rows for one path with the same `last_seen`, and their fields do not overlap. The refresh publishes one snapshot, and the path appears once in the overview.

**Independent Test**: Run the real snapshot collection with the OpenAPI-shaped rows and SQLite history under `tmp_path`. Verify one publication, one stored peer sample, and a redirect.

### User Story 2: Disagreeing fields stop the refresh (Priority: P1)

An operator refreshes the overview. Two rows for one path share one `last_seen`, but one field has two different values. The refresh stops with a VPN peer sample conflict message. No snapshot is published, and no history row is written.

**Independent Test**: Change one quality field in the second row. Verify HTTP 503, the family sentence, no publication, and no table in SQLite.

### User Story 3: Different observation times stay separate (Priority: P2)

Two rows for one path have different `last_seen` values. The rows stay separate observations. The existing fail-closed conflict still applies when their payloads differ.

**Independent Test**: Build the snapshot with two rows that differ only in `last_seen` and one metric. Verify the same conflict as before.

## Requirements

- **FR-001**: The snapshot path MUST merge VPN peer rows that share the complete peer path identity and the same `last_seen` value into one observation before any snapshot check.
- **FR-002**: The merge MUST stop the refresh when two rows give different values for one field of one observation.
- **FR-003**: Rows with different `last_seen` values MUST stay separate observations. Their existing fail-closed conflict MUST remain.
- **FR-004**: Rows without `last_seen` or without a complete path identity MUST stay unchanged.
- **FR-005**: A conflict MUST write no history row and publish no snapshot. The batch stays atomic.
- **FR-006**: The operator message MUST name the sample family (port, VPN peer, or gateway). It MUST NOT name identifiers, peer details, or values.
- **FR-007**: The targeted VPN peer refresh in `PeerQualityStats` MUST keep its duplicate rejection rule and its tests in this change.
- **FR-008**: The WAN sample and duplicate checks MUST include only port rows whose `port_usage` is exactly `wan`. Non-WAN port rows MUST be excluded before duplicate detection. Identical WAN port rows for one natural key MUST collapse to one sample. Differing WAN payloads for one natural key MUST stop the batch under issue #4681 decision D-2. The hourly port projection and the port detail display keep every port row.

## Success Criteria

- **SC-001**: A regression test with OpenAPI-shaped peer rows publishes one snapshot through the real collection path and SQLite history.
- **SC-002**: A regression test with a disagreeing field returns HTTP 503 with the VPN peer family sentence. It writes no history and publishes nothing.
- **SC-003**: Existing duplicate, conflict, and replay tests keep their behavior. The typed error gains a family label only.

## Out of Scope and Open Questions

- **OQ-1**: Which family conflicts in the lab, port or VPN peer. The operator message now names the family on the next authorized refresh.
- **OQ-2**: Whether the 1-hour VPN peer window returns rows with different `last_seen` values for one path. Sanitized counts per family are needed.
- **OQ-3**: Whether the port search default window repeats port rows. The pinned SDK cannot pass `duration`. A dependency change needs owner approval.
- **OQ-4**: Whether the targeted VPN peer refresh should also merge complementary rows. This change leaves it unchanged (FR-007).
- **OQ-5**: The OpenAPI example shows `mos` as 436. `PeerSnapshotMetrics` rejects MOS above 5. The lab conflict message appeared after all peer samples were built, so the lab batch held no such value. Keep watching this field.
- **OQ-6**: How many conflicting identities remain among WAN port rows. T014 counted all port rows. A read-only WAN-only capture answers this after the shared cooldown ends. The fix does not depend on this count.
