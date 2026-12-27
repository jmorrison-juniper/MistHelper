---
description: "Tasks for the campus fabric clone"
---

# Tasks: Campus Fabric Clone

**Input**: [spec.md](spec.md), [plan.md](plan.md), and the artifacts under `design/`.

## Phase 1: Setup

- [X] T001 Confirm package capacity and file ownership before creating `src/interfaces/campus_clone/`.
- [X] T002 Record verified SDK signatures, API schemas, read completeness, and write semantics in `design/research.md`. The owner accepts the concurrent write risk under #5065.
- [X] T003 Avoid the ownership conflict for `web_portal/app.py` by registering the preview under `web_portal/routes/operations.py`.
- [X] T004 Record a verified create-only path for site and device attachment in `design/research.md`. Leave the path blocked if no such path exists. Issue #5065 blocks attachment.

## Phase 2: Foundational contracts

- [X] T005 Add contract tests for incomplete inventory, authorization, paging, redaction, and zero source writes in `tests/contract/campus_clone/test_discovery.py`.
- [X] T006 Define validated selection schemas in `src/interfaces/campus_clone/domain/selection.py`, following [data-model.md](design/data-model.md) for `Selection.operator`, `Selection.source`, `Selection.destination`, `Selection.components`, `Selection.devices`, and `Selection.device_types`.
- [X] T007 Define evidence schemas in `src/interfaces/campus_clone/domain/evidence.py`, following [data-model.md](design/data-model.md) for `Evidence.scope`, `Evidence.observed_at`, `Evidence.complete`, and `Evidence.fingerprint`.
- [X] T008 Define immutable plan and approval schemas in `src/interfaces/campus_clone/domain/plan/`, following [data-model.md](design/data-model.md) for `Plan.selection`, `Plan.evidence`, `Plan.mappings`, `Plan.actions`, `Plan.fingerprint`, `Approval.operator`, `Approval.destination`, `Approval.plan_fingerprint`, and `Approval.confirmation`. Only a simulation can consume this approval.
- [X] T009 Define action and result schemas in `src/interfaces/campus_clone/domain/plan/action.py`, following [data-model.md](design/data-model.md) for `Action.scope`, `Action.dependencies`, `Action.kind`, and `Result.status`.
- [X] T010 Implement source reads and destination inventory through the private `src/mist/access/auth/operator/worker/campus/` SDK boundary. Verify the allowed methods and scoped reads.

## Phase 3: User Story 1 - Review a clone plan

**Independent test**: Create a plan through each interface with simulated organizations. Verify zero writes.

- [X] T011 [P] [US1] Test MSP selection, site membership, pagination, missing permissions, and source read-only behavior in `tests/integration/test_campus_clone_selection.py` and `tests/integration/campus_clone/resources/test_scoped_reads.py`. Worker dispatch remains part of T010.
- [X] T012 [P] [US1] Test CLI review, end-of-file handling, and cancellation in `tests/unit/campus_clone/cli/`, `tests/integration/campus_clone/test_preview_cli.py`, and `tests/integration/campus_clone/resources/test_dispatch.py`.
- [X] T013 [P] [US1] Test portal selection, review, authorization, and stable controls in `tests/e2e/web_portal/test_campus_clone.py`.
- [X] T047 [US1] Compare both device lists through the selected MSP in `src/interfaces/campus_clone/discovery/inventory_pages/resources/selection.py`. Test device and component choices, stale evidence, and cancellation in the CLI and portal. Keep selection separate from creation.
- [X] T048 [US1] Report direct and derived template references at both sites in `src/interfaces/campus_clone/discovery/inventory_pages/resources/templates.py`. Test unavailable evidence, invalid replies, and both interfaces. Keep template discovery read only.
- [X] T050 [US1] Keep optional campus and export dependencies outside the private login deadline. Check cold startup, device cancellation, and licensing exports in separate processes.
- [X] T099 [US1] Defer the license history console and writers during worker startup. Report login timeouts. Verify login and license exports without longer deadlines. (#5559, #5566)
- [X] T051 [US1] Compare reported device models by type in the CLI and Operations. Bind model evidence to the refreshed survey. Test missing models, changed inventories, and same-type mismatches.
- [X] T052 [US1] Resolve site EVPN roles for selected switches in the private worker. Compare both sites without exposing MAC addresses. Refuse ambiguous members and changed device evidence.
- [X] T053 [US1] Protect reported lab site EVPN pools and documented defaults during switch template review. Repeat the checks before and after submission. Test both address families and changed evidence.
- [X] T054 [US1] Compare organization networks for the selected sites. Show name, VLAN, and prefix conflicts, routing references, unsupported records, and unimplemented component choices in both interfaces.
- [X] T014 [US1] Implement source and destination inventory and dependency collection in `src/interfaces/campus_clone/discovery/`. See `test_scoped_reads.py` for scope, pages, and inheritance.
- [X] T015 [US1] Implement read-only plan construction in `src/interfaces/campus_clone/planning/`. See `test_source_template_plan` and `test_derived_only_plan` in `test_scoped_reads.py`.
- [X] T043 [US1] Select two organizations and their sites for the manual preview in `src/interfaces/campus_clone/cli/requests/directory.py` and `web_portal/routes/campus_clone/`. Test fresh membership, expiry, cancellation, and both displays.
- [X] T016 [US1] Integrate the destructive menu entry in `MistHelper.py` and `src/foundation/support/utils/operation_registry.py`. Preserve `--dry-run` for a review without submission.
- [X] T017 [US1] Implement protected portal review in `web_portal/routes/campus_clone/` and its private templates. Preserve the destructive gate.

## Phase 4: User Story 2 - Apply safe destination changes

**Independent test**: Simulate an existing destination object and verify that no overwrite occurs.

- [X] T018 [P] [US2] Test exact confirmation, plan binding, identity, replay, and stale evidence in `tests/contract/campus_clone/test_approval.py`.
- [X] T019 [P] [US2] Test conflicts, concurrent actors, unknown outcomes, and dependency failures in `tests/integration/campus_clone/test_execution.py`.
- [X] T020 [US2] Implement single-use approval in `src/mist/access/auth/operator/worker/campus/staging/commands.py`. Reject replay, expiry, and changed evidence.
- [X] T021 [US2] Implement scoped execution and per-action evidence in `src/mist/access/auth/operator/worker/campus/staging/`. Preserve uncertain reservations after restart.
- [X] T022 [US2] Implement destination operations in the private worker. Refuse known conflicts, disclose the concurrent write risk, submit once, and verify each result. See `test_site_profiles`, `test_policy_pair_execution`, and `test_evpn_build_recovery` in `test_switch_staging.py`. T004 still excludes attachment to existing resources.
- [X] T038 [US2] Test and implement one unattached switch template under `src/mist/access/auth/operator/worker/campus/staging/`. Bind the translated settings to both sites and fresh inventory.
- [X] T057 [US2] Derive source prefixes from the verified switch template on explicit request. Follow [data-model.md](design/data-model.md) for `Allocation.sources`. Test review, dry run, confirmation, source changes, and malformed mappings.
- [X] T058 [US2] Stage one standalone gateway template through the private worker. Test LAN BGP, BFD, policies, both lab template families, isolated history, and single submission.
- [X] T059 [US2] Add gateway review and recovery to both clients. Verify dry run, cancellation, confirmation, and the generated API map.
- [X] T060 [US2] Use the same lab switch and gateway evidence for the site EVPN preview and template review. Test router ID overlap, loss of access, and changed assignments.
- [X] T061 [US2] Bind a switch and a standalone gateway to one address plan and one confirmation in the private worker. Test drift, rejection, uncertainty, and independent history.
- [X] T062 [US2] Show both bodies and separate results in the CLI and portal. Test exact confirmation, cancellation, dry run, recovery, and incomplete replies.
- [X] T063 [US2] Combine explicit subnets from both assigned templates in automatic mode. Follow [data-model.md](design/data-model.md) for `Snapshot.peer_prefixes`. Check shared ranges, overlaps, omissions, stale evidence, and independent client verification.
- [X] T065 [US2] Carry the verified device selection and fabric map into a fresh template review. Reject changed evidence, mismatched settings, or a substituted selection. Test both interfaces and dry-run.
- [X] T039 [US2] Connect the private switch review to both interfaces through the original operator worker. Test both interfaces with isolated child processes.
- [X] T044 [US2] Protect destination switch template subnets in `src/mist/access/auth/operator/worker/campus/staging/inventory.py`. Test direct and inherited templates, changed evidence, and incomplete reads in `tests/integration/campus_clone/resources/test_switch_staging.py`.
- [X] T049 [US2] Refuse contradictory derived source settings in `src/mist/access/auth/operator/worker/campus/staging/inventory.py` before review and submission. Test partial and changed settings.
- [X] T041 [US2] Bind a single switch review to one private worker in `src/mist/access/auth/operator/worker/campus/staging/commands.py`. Test JSON transport, cancellation, replacement, and status after restart.
- [X] T042 [US2] Exclude destination organization networks in `src/mist/access/auth/operator/worker/campus/staging/inventory.py`. Test changed networks, access, incomplete pages, unsupported records, and exhausted pools.
- [X] T023 [US2] Add exact `CONFIRM` and source and destination review to the CLI and portal under `src/interfaces/campus_clone/` and `web_portal/`.
- [X] T045 [US2] Validate private switch review replies for both interfaces in `src/interfaces/campus_clone/cli/requests/review.py`. Add exact terminal input to `src/foundation/support/utils/input_utils.py`. Test malformed replies, cancellation, automation, and one submission.
- [X] T046 [US2] Implement the protected portal switch review in `web_portal/routes/campus_clone/`. Test MSP and site choices, review, exact confirmation, cancellation, result lookup, and expired sessions in `tests/e2e/web_portal/test_campus_clone.py`. Do not offer the flow without authenticated campus dispatch.

- [X] T072 [US2] Bind a selected review to source devices, networks, EVPN roles and options, and requested gateway routing. Repeat these reads before review and each submission. Test changes before and between actions.

## Phase 5: User Story 3 - Translate a campus fabric

- [X] T064 [US3] Include selected switch and gateway templates in the discovered EVPN preview. Verify assignment, private field limits, one address map, embedded routing, and zero writes.

**Independent test**: Translate a simulated dual-router fabric and compare its topology and policy references with the source.

- [X] T024 [P] [US3] Test IPv4 and IPv6 pools, overlaps, exhaustion, protected routes, and deterministic mappings in `tests/unit/campus_clone/domain/test_address_mapping.py` and `tests/unit/campus_clone/planning/test_address_allocation.py`.
- [X] T025 [P] [US3] Test templates, device mappings, BGP, BFD, policy references, and unsupported fields in `tests/integration/campus_clone/test_fabric_mapping.py`.
- [X] T026 [US3] Define address mappings in `src/interfaces/campus_clone/domain/addressing/mapping.py`, following [data-model.md](design/data-model.md) for `AddressMapping.source`, `AddressMapping.destination`, `AddressMapping.collision_domain`, and `AddressMapping.provenance`.
- [X] T027 [US3] Implement address planning and conflict checks in `src/interfaces/campus_clone/planning/addressing/`.
- [X] T055 [US3] Preview one selected site topology with its referenced organization networks. Reuse the address planner and exclude observed lab prefixes. Exercise both clients without a write.
- [X] T056 [US3] Exclude direct and inherited lab switch subnets from the discovered preview. Test access changes, contradictory records, both address families, and pool exhaustion.
- [X] T028 [US3] Implement verified fabric, template, network, routing, and policy transformations in `src/interfaces/campus_clone/planning/`. Follow [data-model.md](design/data-model.md) for `internal_access.enabled` and `templates.device_pairs`. See `test_fabric_mapping.py`, `test_dual_stack_selected_review`, and `test_linked_policy_creation`.
- [X] T068 [US3] Exclude explicit lab device management subnets from the fabric preview and template reviews. Reject incomplete static settings and repeat the checks before and after creation.
- [X] T069 [US3] Resolve the assigned gateway policies against source organization services. Follow [data-model.md](design/data-model.md) for `AssignedTemplate.services`. Translate supported custom ranges in the shared map. Test access loss, ambiguous names, failures, order, privacy, and both interfaces.
- [X] T070 [US3] Compare translated service definitions with current lab services. Report each missing, different, ambiguous, or matching dependency. Reject partial or stale evidence. Never expose lab settings or authorize a write.
- [X] T071 [US3] Read the two selected gateways from the source site. Translate their explicit router IDs, LAN sessions, BFD settings, and local routing policies with the fabric map. Verify ownership, privacy, and both interfaces.
- [X] T073 [US3] Translate explicit IPv4 and IPv6 static routes on switch and gateway templates and two selected gateways. Verify both interfaces, creation, exclusions, and changes after review.
- [X] T075 [US3] Exclude configured lab switch and gateway network interfaces and secondary gateway addresses. Reject incomplete evidence before creation.
- [X] T076 [US3] Translate explicit static gateway template interfaces with their named networks. Check secondary addresses, reverse verification, source changes, and independent destination read-back.
- [X] T077 [US3] Translate explicit static interfaces on two selected gateways. Require matching device and fabric networks. Include the interface evidence in the final source check.
- [X] T078 [US3] Show the selected EVPN topology, pods, member dependencies, and reported links without MAC addresses. Reject unresolved links and detect changes before each selected creation.
- [X] T079 [US3] Map secondary gateway IPv4 subnets in templates and selected router reports. Verify inherited exclusions, reverse translation, source changes, and independent destination reads.
- [X] T080 [US3] Preserve explicit switch access and trunk profiles in the template planner. Test local network references, both interfaces, source changes, and independent destination verification.
- [X] T082 [US3] Translate selected static switch interfaces in the fabric comparison. Follow [data-model.md](design/data-model.md) for `SourceEvidence.switches`. Verify the device network, VLAN, subnet, mask, anycast state, and source changes before template creation. (#5519)
- [X] T083 [US3] Preserve local VRF membership and translate switch VRF static routes in independent and paired template reviews. Protect inherited lab routes and verify creation. (#5527)
- [X] T084 [US3] Exclude organization EVPN pools from lab allocation. Follow [data-model.md](design/data-model.md) for `LabEvidence.infrastructure`. Check the selected scope, paging, defaults, and topology changes before and after each creation. (#5529)
- [X] T085 [US3] Translate specific switch VRF aggregate destinations. Preserve route attributes and protect inherited and device routes in the lab. (#5532)
- [X] T086 [US3] Allocate and translate explicit switch VRF loopback pools. Reject infrastructure reuse and protect inherited lab ranges. (#5535)
- [X] T087 [US3] Translate template DNS and NTP hosts, preserve DNS suffixes and gateway flags, and protect inherited lab servers. (#5539)
- [X] T088 [US3] Protect explicit lab site and device DNS and NTP hosts. Verify the owner and the host set before each creation. (#5541)
- [X] T089 [US1] Check direct template use across source sites. Show counts in both reviews and reject assignment changes before each creation. (#5542)
- [X] T090 [US2] Check direct switch and gateway assignments across lab sites before and after each creation. Preserve uncertain results. (#5544)
- [X] T091 [US1] Use typed device page callbacks and shared network checks. Preserve all device types and network dependency order. (#5500)
- [X] T092 [US2] Check lab inheritance and protected addresses after the independent template read. Keep an unknown result if either changes. (#5545)
- [X] T093 [US3] Preserve switch DHCP snooping for named local VLANs. Verify source and lab settings in both reviews and during creation. (#5546)
- [X] T094 [US3] Refuse switch templates with unverified client isolation. Keep explicit false and absent settings distinct. (#5548)
- [X] T095 [US3] Allocate IPv4 and IPv6 in one review. Verify both pools and protection lists through the CLI, portal, and worker. (#5550)
- [X] T096 [US3] Translate gateway DHCP relay hosts and protect lab relay hosts. Verify the order, modes, dependencies, and independent read. (#5552)
- [X] T097 [US1] Verify a single derived source template without a direct assignment. Bind the origin to selection, review, and creation. (#5555)
- [X] T098 [US2] Offer a separate switch review when lab services do not match. Follow [data-model.md](design/data-model.md) for `SelectedPlan.blocked_gateway` and `SwitchDisplay.gateway_blocked`. Keep the unresolved gateway blocked. (#5560)
- [X] T100 [US3] Preserve named EVPN switch terms and BGP path attributes in the routing policy schema. Verify both interfaces, drift, and the exact template request. (#5568)
- [X] T101 [US2] Create a separate lab site with two new verified templates in the private worker. Test the CLI, portal, conflict checks, single submission, and saved results. (#5571)
- [X] T102 [US2] Offer the separate site decision after a device comparison with two eligible templates. Follow [data-model.md](design/data-model.md) for `SelectedPlan.site_eligible`. Test changed source evidence before the third submission. (#5571)
- [X] T103 [US1] Defer licensing portal registration until a caller requests the blueprint. Verify private startup and all existing licensing routes. (#5559, #5575)
- [X] T104 [US2] Verify the two source routers and rebuild the translated profile bodies inside the private worker. Test collisions, drift, and partial results. (#5580)
- [X] T105 [US2] Offer a distinct profile decision in the CLI and portal. Verify both results, dry run, exact confirmation, and recovery. (#5580)
- [X] T106 [US1] Resolve explicit device pairs from both refreshed inventories. Translate all reported EVPN peers. Test changed lists, conflicts, role evidence, and peer order. (#5585)
- [X] T107 [US1] Show the same map in the CLI and portal without an approval path. Test both interfaces and document their limits. (#5585)
- [X] T108 [US1] Defer unused SDK operations in the offline child. Verify normal imports after setup and retain the login deadline. (#5559)
- [X] T109 [US2] Rebuild each switch interface profile from fresh evidence. Verify names, earlier results, and partial failure in the private worker. (#5594)
- [X] T110 [US2] Bind both interfaces to the same switch profile review. Test confirmation, cancellation, and recovery. Document the scope. (#5594)
- [X] T111 [US3] Translate both static address families on one switch VLAN. Verify both interfaces, the exact profile, and refusal after a change to either family. (#5601)
- [X] T112 [US3] Preserve both static families on gateway interfaces. Verify template creation, separate router profiles, secondary addresses, and source changes in both interfaces. (#5603)
- [X] T113 [US2] Bind both source projections to one allocation and one numbered profile review. Check conflicts, source changes, and independent results. (#5605)
- [X] T114 [US2] Verify the combined decision, cancellation, and recovery in the CLI and portal. Document the new selection. (#5605)
- [X] T115 [US2] Verify a shared profile and site review. Record every action together. Test drift, rejection, uncertainty, and recovery. (#5608)
- [X] T116 [US2] Offer the separate decision in both interfaces. Verify the exact bodies, scope, confirmation, and results. Update both procedures. (#5608)
- [X] T117 [US3] Protect member addresses in both lab scopes. Test the CLI and portal, malformed settings, and changes before and after submission. (#5617)
- [X] T118 [US3] Preserve explicit pod lists and translate verified router and downlink offsets. Test the CLI, portal, private report, and source changes. (#5620)
- [X] T119 [US3] Resolve EVPN switch interface overrides. Verify both lab scopes, source agreement, origin changes, exact profiles, and both operator interfaces. (#5624)
- [X] T120 [US3] Follow selected interface networks and routing references during comparison and profile creation. Test missing records and absent virtual switches. (#5627)
- [X] T121 [US3] Resolve networks from both routers through BGP lists and policy terms. Follow [data-model.md](design/data-model.md) for `matching.network`. Verify isolated policy names and missing dependencies. (#5629)
- [X] T122 [US2] Verify and reserve a private EVPN build. Test mapping, address translation, rejection, replay, expiry, and unexpected persistence. (#5631)
- [X] T123 [US2] Offer the separate build in both interfaces. Test confirmation, cancellation, dry runs, recovery, and generated reports. Update the endpoint map. (#5631)
- [X] T124 [US3] Translate explicit gateway network tenants. Test both IP families, local policy references, both interfaces, conflicts, and changes before and after creation. (#5639)
- [X] T125 [US3] Preserve custom service protocol and port matches in both comparisons. Test malformed settings, ordered rules, changed lab ports, and privacy. (#5645)
- [X] T126 [US3] Translate local static interface tenants separately for each gateway profile. Check both clients, both families, evidence changes, and independent verification. (#5648)
- [X] T127 [US3] Preserve immutable organization network tenant evidence. Verify translation, lab privacy, drift, and agreement with each device profile. (#5649)
- [X] T128 [US2] Check organization and derived service identities. Preserve ordered inline policies in a separate unattached gateway review. Test both interfaces, drift, rejection, and recovery. (#5656)
- [X] T129 [US2] Verify both selections and one address map for two unattached templates with inline gateway policies. Follow [data-model.md](design/data-model.md) for `PolicyPairRequest.members`, `PolicyPairRequest.gateways`, and `PolicyPairRequest.service_digest`. Test both interfaces, failed dependencies, partial results, and refusal of site creation. (#5662)
- [X] T029 [US3] Report supported reference-design deviations without changing the source design in `src/interfaces/campus_clone/planning/`. Compare the explicit local AS, group hold time, and BFD multiplier for two IPv4 eBGP groups. Report absent evidence separately.

- [X] T131 [US3] Preserve `service.app_subcategories`, `service_policy.local_routing`, and `service_policy_appqoe.enabled` per [data-model.md](design/data-model.md). Verify both reviews and refusal after a change. (#5665)
- [X] T132 [US2] Resolve `service_policy.servicepolicy_id` per [data-model.md](design/data-model.md). Verify both scopes and both interfaces. Preserve the lab link and recovery fingerprint. (#5669)
- [X] T133 [US3] Compare `service.client_limit_down`, `service.client_limit_up`, `service.service_limit_down`, `service.service_limit_up`, `service.sle_enabled`, `service.ssr_relaxed_tcp_state_enforcement`, and `service.failover_policy` per [data-model.md](design/data-model.md). Verify both interfaces and changed laboratory settings. (#5674)

- [X] T134 [US3] Compare `device_switch.port_config` and validate `build.port_roles` per [data-model.md](design/data-model.md). Verify both reviews, pair order, private data, and late changes. (#5676)

- [X] T138 [US3] Project `evpn_topology_switch_config.port_config` and validate `build.port_overrides` per [data-model.md](design/data-model.md). Check origin, order, privacy, and changes after review in the worker and both interfaces. (#5679)

- [X] T139 [US3] Return `source_policy_services`, `source_policy_tenants`, or `source_policy_override` per FR-060 in the plan read, both gateway reviews, and both interfaces. Keep a lab service gap generic. Send no request. (#5687)

## Phase 6: User Story 4 - Inspect progress and results

**Independent test**: Interrupt a simulated job and verify that both interfaces show completed and unknown actions.

- [X] T030 [P] [US4] Test partial results, interruption, authorization, and secret redaction in `tests/integration/campus_clone/resources/test_switch_staging.py` and `test_dispatch.py`.
- [X] T066 [US4] Record both confirmed actions before the first preflight. Recover blocked and skipped actions after a restart without hiding a reservation.
- [X] T067 [US4] Compare an uncertain submission with current destination settings by fingerprint. Report the observation separately without a retry or reservation release.
- [X] T031 [US4] Implement protected result persistence and recovery in `src/mist/access/auth/operator/worker/campus/staging/`.
- [X] T040 [US4] Persist the switch submission decision in the private worker under `src/mist/access/auth/operator/worker/campus/staging/`. Test interruption, restart, ownership, and independent names.
- [X] T032 [US4] Display pending actions and separate results in `src/interfaces/campus_clone/` and `web_portal/`. Distinguish an interrupted request from a verified creation.
- [X] T074 [US4] Display pending reads, review, confirmation, cancellation, and recovery in both interfaces. Prevent duplicate form submissions without changing the submitted decision.
- [X] T081 [US4] Identify unsupported source settings and destination name conflicts in both interfaces. Test privacy, malformed replies, and replacement of an approval. (#5512)

## Phase 7: Documentation and validation

- [X] T033 Update `README.md`, relevant `documentation/` pages, generated wiki references, and `changelog.d/` for the supported behavior and limits. (#5668)
- [X] T034 Run focused unit, integration, contract, and browser tests and the applicable local gates from `.github/copilot-instructions.md`. Result: the focused run gave 3109 passed, 1 skipped, and 96.75 percent focused coverage. The Chromium run gave 25 passed with a screenshot and a trace for each test. (#5694)
- [ ] T135 Verify the private MSP login, both inventories, inherited dependencies, and the translated plan against an authorized source and lab. Record only sanitized results. Blocked: no credential with an MSP grant is available. (#5692)
- [X] T136 Establish independent proof of new, run-owned lab devices and isolated management connectivity before persistent EVPN or profile deployment. Never modify an existing device. Require a separate approved contract before enabling activation. Result: no approved contract exists, so this release enables no activation. `test_private_worker_map_includes_only_approved_creation_and_generation_methods` permits only five creation methods. Activation moves to #5688. (#5065)
- [X] T137 Verify effective service groups, user tenants, and policy overrides against an authoritative Mist contract before supporting those dependencies. Do not infer equivalence from names. Result: the contract defines none of the three, so T139 refuses each one. (#5058, #5687)
- [X] T035 Run the Spec Kit consistency analysis against `spec.md`, `plan.md`, and `tasks.md`. Check the field citations and the scope of policy storage. (#5672)
- [X] T036 Commit the verified feature, push the branch, and inspect remote CI. Require a reviewed lab target and exact confirmation for each live change. Result: remote CI passed on the final head `4c64877e6`, and #5315 merged as `eb24dabc1`. (#5694)
- [X] T130 Require all checks and human approval. After the squash merge, verify the main image revision, deployment health, and public wiki against the merged commit. Result: image `26.12.27.11.10` carries revision `eb24dabc1`. An isolated container answered `/ready` and `/metrics` with 200, and menu 310 stopped safely at end of input. All 26 wiki pages equal the merged source. (#5694)
- [X] T037 Divide the discovery and address modules so their structures meet the repository limits before integration.

## Dependencies and Execution Order

Phase 1 precedes Phase 2. Phase 2 precedes each story. Story 1 supplies the reviewed plan for Stories 2 and 3. Story 2 requires proven write safety from T002 and T004. Story 4 depends on execution results. Documentation and delivery follow the completed stories.

Tasks marked `[P]` may run in parallel when they use separate files. The first independently useful increment is a read-only review plan. It is not a completed clone feature.
