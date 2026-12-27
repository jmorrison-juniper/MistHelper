# Feature Specification: Campus Fabric Clone

**Feature Branch**: `jmorrison-juniper-campus-fabric-cloning`

**Created**: 2026-12-16

**Status**: Draft

**Input**: Clone a production campus fabric into a lab across Mist organizations without changing the source or disrupting the destination.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Review a clone plan (Priority: P1)

An operator signs in through an MSP account, selects both organizations and sites, and selects devices and components. The operator reviews a plan that shows dependencies, address mappings, conflicts, and excluded items before any destination change.

**Why this priority**: The operator needs a safe, inspectable plan before a clone can modify a network.

**Independent Test**: With simulated organizations and sites, create a plan in each interface and verify that no write occurs.

**Acceptance Scenarios**:

1. **Given** an MSP account with access to multiple organizations, **When** the operator selects a source and destination, **Then** the interface displays their names and identifiers.
2. **Given** a site with templates, devices, and routing policies, **When** the operator selects components, **Then** the plan displays their dependencies and address mappings.
3. **Given** an unreadable source or destination, **When** the operator requests a plan, **Then** the system reports the missing evidence and prevents writes.

### User Story 2 - Apply safe destination changes (Priority: P1)

An operator reviews the plan, confirms the exact source and destination, and types `CONFIRM`. The system creates only safe destination objects and reports each result.

**Why this priority**: A mistaken clone must not modify the source or overwrite a working destination.

**Independent Test**: Apply a simulated plan with an existing destination object and verify that the existing object remains unchanged.

**Acceptance Scenarios**:

1. **Given** a reviewed plan, **When** the operator types a value other than `CONFIRM`, **Then** the system performs no writes.
2. **Given** a new conflict or changed destination state, **When** the operator starts the clone, **Then** the system blocks the affected writes and reports the conflict.
3. **Given** an independent component fails, **When** another component remains safe and has no failed dependency, **Then** the system attempts that component and reports both outcomes.
4. **Given** an unknown write outcome, **When** the system cannot prove whether the destination changed, **Then** it stops dependent writes and reports the uncertainty.

### User Story 3 - Translate a campus fabric (Priority: P1)

An operator maps production addressing to isolated lab addressing while preserving the selected architecture, device roles, templates, and policy relationships.

**Why this priority**: A faithful topology supports investigation without introducing production addresses into the lab.

**Independent Test**: Translate a simulated dual-router fabric and compare its topology and policy relationships against the source.

**Acceptance Scenarios**:

1. **Given** a selected source subnet and an approved available lab pool, **When** the plan is generated, **Then** the plan shows a consistent, nonoverlapping mapping.
2. **Given** a template with nested addresses and references, **When** translation cannot be proven complete, **Then** the plan blocks that template and its dependents.
3. **Given** a source architecture that differs from a reference design, **When** the clone is planned, **Then** the system preserves the source design and reports known differences without changing the design.

### User Story 4 - Inspect progress and results (Priority: P2)

An operator follows detailed progress in the CLI or web portal and receives a report of created, skipped, failed, and uncertain components.

**Why this priority**: The operator must understand partial results and recover without repeating unsafe changes.

**Independent Test**: Simulate an interrupted clone and verify that both interfaces show completed and unresolved work.

**Acceptance Scenarios**:

1. **Given** a component failure, **When** the workflow continues safely, **Then** the report identifies the failure, dependent skips, and independent results.
2. **Given** an interrupted operation, **When** the operator inspects its report, **Then** the report identifies any unknown outcome and does not claim complete success.

### Edge Cases

- The source and destination are identical or their site identifiers do not belong to their selected organizations.
- An MSP account loses permission, a response is incomplete, or a request is rate limited.
- A destination object, shared template, route, subnet, pool, identifier, or name conflicts with the plan.
- A destination address reservation or object changes after the review or between writes.
- A source object changes after the review or contains an unsupported field, secret, reference, or address.
- A device model, role, assigned site, interface, or dependency cannot be mapped safely.
- An address pool is exhausted, overlaps a reserved network, or has an ambiguous external route.
- An API request times out after the destination may have accepted it.
- Concurrent clone requests attempt to create the same destination resource.
- A user disconnects, cancels, or restarts the portal during an operation.
- An account uses multifactor authentication, a short-lived session, or restricted MSP privileges.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The system MUST provide equivalent CLI and web workflows for MSP authentication, source and destination selection, component selection, review, confirmation, progress, and results.
- **FR-002**: The system MUST show organization and site names and identifiers before confirmation and verify site membership and permissions.
- **FR-003**: The system MUST permit device and device-type selection and disclose the dependency closure of selected components.
- **FR-004**: The system MUST inventory selected campus fabric configuration, device roles, templates, networks, application policies, routing policies, BGP, and BFD when supported.
- **FR-005**: The system MUST identify inherited and shared templates and their dependent resources before a write.
- **FR-006**: The system MUST preserve the selected source architecture and policy relationships. Reference designs MUST NOT change the clone.
- **FR-007**: The system MUST report substantiated reference-design deviations separately from the clone plan and identify unavailable assessments.
- **FR-008**: The system MUST support explicit lab address pools and mappings, detect overlap with known destination allocations, and show each proposed translation.
- **FR-009**: The system MUST preserve address relationships and prefix sizes unless an explicitly reviewed mapping specifies otherwise.
- **FR-010**: The system MUST block an object and its dependents when address translation, device mapping, object references, or compatibility cannot be verified.
- **FR-011**: The system MUST use read-only operations for the source organization, including retries, verification, and failure recovery.
- **FR-012**: The system MUST restrict writes to the selected destination organization and permitted destination objects.
- **FR-013**: The system MUST NOT overwrite, delete, reassign, or modify existing destination resources, including shared resources and management connectivity.
- **FR-014**: The system MUST detect destination conflicts before confirmation and recheck relevant destination state immediately before each write.
- **FR-015**: The system MUST disclose the risk of another write between the last check and creation. The owner accepts this risk. The system MUST refuse known conflicts, submit once, and verify the result. An ambiguous result MUST stop dependent work.
- **FR-016**: The system MUST display the source, destination, selected scope, proposed changes, conflicts, and risks before accepting exact typed `CONFIRM`.
- **FR-017**: The system MUST bind confirmation to the reviewed plan, operator, destination, and current evidence. A changed plan requires a new review and confirmation.
- **FR-018**: The system MUST reject absent, malformed, incomplete, stale, or unauthorized evidence before any affected write.
- **FR-019**: The system MUST record each action and its status without exposing credentials or sensitive configuration in logs.
- **FR-020**: The system MUST continue only independent work after a known failure. It MUST stop dependent work after a failure or unknown outcome.
- **FR-021**: The system MUST report created, skipped, blocked, failed, and uncertain results, with reasons and recovery guidance.
- **FR-022**: The system MUST NOT retry an uncertain create operation until it verifies the destination state and prevents duplicate creation.
- **FR-023**: The system MUST preserve existing MistHelper menu and portal safety gates and exclude this operation from unattended safe sweeps.
- **FR-024**: The system MUST provide user documentation and generated menu and wiki references for the supported workflow and its limits.
- **FR-025**: The system MUST protect credentials, session material, and configuration data from unauthorized access and must not expose secrets in reports.
- **FR-026**: The system MUST identify unsupported resources and fields explicitly. It MUST NOT report a full clone when any selected resource is unsupported.
- **FR-027**: The system MUST require a new plan when it cannot prove that the reviewed source and destination evidence remains current.
- **FR-028**: A separate new site decision MAY create a lab site with two templates from that same decision. The existing destination site supplies protection evidence only. Never assign a device or change an existing site.
- **FR-029**: A site review after device selection MUST retain the complete comparison and address map. Offer it only for two eligible templates.
- **FR-030**: A routing review MUST preserve each selected gateway in a separate new profile. Never assign a profile or change a device.
- **FR-031**: Verify the source pair, translated network dependencies, lab protections, and all profile names before each submission. Report both outcomes separately.
- **FR-032**: Accept explicit one-to-one device pairs from current source and lab lists. Require matching known models and types.
- **FR-033**: Map every member of one selected EVPN topology to a distinct lab switch. Preserve the role, pod, EVPN ID, and ordered peer lists. Reject partial membership and existing lab memberships. A map does not authorize a change.
- **FR-034**: Offer one new unattached profile per selected switch for explicit static interfaces. A switch-only review requires one to five switches from one topology and no other device types.
- **FR-035**: Preserve each switch VLAN, translated subnet, host, mask, and anycast setting. Exclude management settings and assignments. Check every earlier success before each submission.
- **FR-036**: Preserve both static address families on one switch interface. If either family lacks a verified translation, refuse the entire profile.
- **FR-037**: Preserve both static families on each named gateway interface in templates and independent router profiles. Require matching local masks and ordered secondary IPv4 hosts.
- **FR-038**: A combined review MUST use one address map for one to five switches and exactly two gateways. Show each numbered target and its source. One confirmation permits only these new unattached profiles.
- **FR-039**: Verify both device types and all earlier creations before each submission. Preserve the target numbers after a refusal. Stop after an uncertain result.
- **FR-040**: Offer a separate decision for the numbered profiles, both templates, and a new site. Require one verified address map and exact `CONFIRM`.
- **FR-041**: Record all actions before the first submission. Verify the earlier profiles before each template and site request. Only the two new verified template IDs permit the site.
- **FR-042**: Protect explicit EVPN router IDs and downlink addresses in both lab scopes, even outside automatic pools. Reject malformed addresses and verify changes before and after submission.
- **FR-043**: Preserve ordered EVPN pod lists. Show lab equivalents for router IDs and downlink addresses only within explicit source infrastructure pools. Label other addresses as unmapped.
- **FR-044**: Translate verified static switch interfaces from EVPN member settings and address-keyed overrides. Reject conflicting device evidence. Protect corresponding lab networks in both scopes.
- **FR-045**: Resolve network references from selected static switch and gateway interfaces even without virtual switch instances. Preserve the original EVPN options.
- **FR-046**: Resolve network names from BGP sessions and routing policy matches on both selected gateways. Preserve the separate routing settings of each gateway.
- **FR-047**: Offer separate, confirmed EVPN infrastructure generation for a complete switch map. Never request persistence. Report differences separately from uncertain results.
- **FR-048**: Verify membership, models, both scopes, administrator access, and lab protections before and after generation. Reserve uncertain results across logins.
- **FR-049**: Preserve explicit gateway network tenants and ordered host and subnet matches in both IP families. Reject ambiguous names and matches outside the parent network.
- **FR-050**: Preserve explicit custom service protocol and port matches in order. Compare the translated service without adding defaults or applying policies.
- **FR-051**: Preserve each selected gateway's own tenant matches on static interface networks. Never copy a tenant from the other gateway.
- **FR-052**: Translate tenants of reachable organization networks. Reject conflicts with explicit device matches. Keep lab tenant matches out of operator reports.
- **FR-053**: Preserve ordered inline application policies on one new unattached gateway template. Require explicit selection and matching organization and derived services in both scopes. Never activate the policies.
- **FR-054**: Use one address map for a new switch template and a gateway template with verified inline policies. Require both device selections. Never attach either template.
- **FR-055**: Preserve ordered application subcategories and explicit local routing and application QoE choices. Keep absent settings absent. Reject unresolved settings before creation.
- **FR-056**: Preserve organization policy links without overrides in unattached gateway reviews. Require matching lab policies and verified site records. Never copy a source policy ID.
- **FR-057**: Compare explicit service and client limits, failover behavior, SLE measurement, and SSR TCP state options. Preserve zero and false without adding defaults. Block mismatched settings.
- **FR-058**: Before EVPN generation, compare direct routed and aggregate port roles for each switch pair. Distinguish missing, unsupported, and empty evidence. Never assign ports or infer cabling.
- **FR-059**: Compare source member and topology port overrides separately with each mapped lab device. Never infer precedence. Refuse generation if either map changes after review.
- **FR-060**: Refuse a source gateway rule that names a service with no organization record, a tenant outside the template networks, or a linked policy override. Show the specific cause in both interfaces.

### Mist Cloud Transport Requirements *(include if feature uses Mist Cloud)*

The implementation plan MUST enumerate each verified `mistapi` method and the supported read or create operation. No method is assumed available until its installed SDK signature and behavior are verified. Direct REST transport is not permitted when a working SDK method exists. Contract tests MUST cover authentication, endpoint parity, source read-only behavior, destination write boundaries, failure safety, and secret redaction. No owned WebSocket transport is required.

### Key Entities *(include if feature involves data)*

- **Selection**: The operator, MSP session, source and destination organizations and sites, devices, and selected components.
- **Inventory**: The source and destination resources, references, permissions, and evidence used to build a plan.
- **Address mapping**: An approved source-to-lab mapping, its pool, exclusions, and conflict evidence.
- **Clone plan**: The immutable selection, proposed changes, dependencies, conflicts, evidence, and confirmation identity.
- **Clone result**: The per-component action, status, failure, uncertainty, and recovery information.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In all simulated flows, the source receives zero write requests.
- **SC-002**: In all conflict, missing-evidence, stale-plan, and invalid-confirmation tests, affected writes are zero.
- **SC-003**: In both interfaces, every attempted component has a visible final status or an explicit unknown status.
- **SC-004**: In a simulated dual-router fabric, all supported selected relationships and approved address mappings match the reviewed plan.
- **SC-005**: In every tested partial failure, dependent actions stop and unrelated verified-safe actions remain eligible.
- **SC-006**: Every supported user journey has a documented example and an automated regression test.

## Assumptions

- The operator has authorized MSP access to the selected organizations.
- The operator supplies or approves lab pools and identifies protected connectivity. Unknown network state blocks affected changes.
- The first release is limited to resources with verified SDK contracts and complete dependency and translation coverage.
- Existing destination resources are never reused in a way that changes them. A clone may be incomplete when safe creation is impossible.
- Reference-design analysis is advisory and may be unavailable when its evidence is insufficient.
- The owner authorizes live work. Each live change still requires a specific lab target, a current review, and exact `CONFIRM`.
