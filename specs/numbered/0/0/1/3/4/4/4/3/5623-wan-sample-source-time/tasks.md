# Tasks: Merge One VPN Peer Observation in the WAN Snapshot

**Spec**: `spec.md` · **Plan**: `plan.md` · **Issue**: #5623

- [x] T001 [FR-006] Write the spec record and its evidence in `spec.md`.
- [x] T002 [FR-006] Add `ConflictError.family` and `for_identity` in `src/interfaces/wan_performance/domain/measurement.py`.
- [x] T003 [FR-001, FR-002, FR-004] Add `PeerObservationMerger` in `src/interfaces/wan_performance/collection/peer_insights.py`.
- [x] T004 [FR-001, FR-005] Merge peer rows in `SnapshotClient.collect` before the snapshot checks in `src/interfaces/wan_performance/collection/snapshot_client.py`.
- [x] T005 [FR-006] Pass the identity at the raise sites in `integration/record_codec.py` and `collection/snapshot_records.py`.
- [x] T006 [FR-006] Add the family sentence to the overview and port routes in `presentation/live_routes.py`.
- [x] T007 [FR-001, FR-002, FR-003, FR-004] Add merger unit tests in `tests/unit/wan_performance/test_peer_insights.py`.
- [x] T008 [FR-001, SC-001] Add the collection merge test in `tests/unit/wan_performance/test_snapshot_client.py`.
- [x] T009 [FR-006, SC-003] Add family assertions in `tests/unit/wan_performance/test_snapshot_records.py` and the port e2e assertions.
- [x] T010 [SC-001, SC-002] Add the e2e tests in `tests/e2e/web_portal/test_wan_performance_live.py`.
- [x] T011 [FR-007, FR-008] Confirm the targeted peer and port behavior is unchanged by running their existing tests.
- [x] T012 Update `documentation/wan-performance.md` and `changelog.d/pr-4208.md`, then run the local gates from `plan.md`.
- [ ] T013 [SC-001] BLOCKED: Confirm a live refresh publishes complementary VPN peer rows on the fix build. The live refresh on commit cb6ae34d5 returned HTTP 503 with the port-family message, and no snapshot was published. The port conflict stopped the batch before the peer rows were checked, so the peer result is unknown. Blocked by T014.
- [ ] T014 [FR-008] BLOCKED: Classify the port-family duplicate rows as exact repeats or conflicting values, from one captured batch. The read-only capture never returned because the lab VM podman API stalled. Blocked until a podman recovery decision is made.
- [ ] T015 [FR-007, FR-008] BLOCKED: Add a port-side fix and its regression test only if T014 finds a correctable identity or paging defect. Keep fail-closed rejection of conflicting values under issue #4681 decision D-2.
- [ ] T016 [SC-001, SC-002] BLOCKED: Run one bounded live validation after the port fix passes locally and the shared cooldown is absent. Expect HTTP 302 with a published snapshot, or a family-specific 503 that names the remaining conflict.

