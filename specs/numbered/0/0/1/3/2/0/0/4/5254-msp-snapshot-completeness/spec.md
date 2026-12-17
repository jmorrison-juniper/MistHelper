# Feature Specification: MSP Organization Snapshot Completeness

**Feature Branch**: `fix/5254-msp-snapshot-completeness`

**Created**: 2026-12-17

**Status**: Implemented, final delivery pending

**Input**: User description: "Make MSP organization discovery snapshot completeness fail closed for non-sequential paging, unstable paging metadata, cumulative count mismatches, and malformed MSP grants."

**Related issues**: #5254 (paging invariants), #5255 (malformed grant skipped silently)

## Scope and Honesty Boundary

This feature checks internal consistency of the pages that one MSP organization read receives. It does not prove an atomic server-side snapshot. If Mist changes an organization list while the portal reads it, the portal can still see a set of pages that no single server state produced. The portal then refuses the read only when the evidence it receives is inconsistent. The portal never claims a live endpoint header guarantee. The live presence of `X-Page-*` headers on `GET /api/v1/msps/{msp_id}/orgs` is not documented in the installed OpenAPI specification, and this feature makes no claim about it.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Refuse an inconsistent multi-page organization list (Priority: P1)

An operator asks the portal for the organizations that one MSP grant exposes. The grant returns several pages. If the pages do not form one ordered, stable, complete sequence, the portal refuses the read. The operator sees one explicit error and no organization choices from that grant.

**Why this priority**: A partial list that looks complete lets an operator export or compare a subset of organizations and believe the result covers every organization in the grant.

**Independent Test**: Serve synthetic pages through the real SDK response path and the real discovery code. Each inconsistent sequence returns zero choices and one explicit paging error.

**Acceptance Scenarios**:

1. **Given** page 1 declares a total of 3 with one row and a continuation link, **When** page 2 declares page 2 with one row and a total of 2, **Then** the read refuses the grant because the total changed.
2. **Given** page 1 declares page 1 with one row and a continuation link, **When** the continuation returns page 3, **Then** the read refuses the grant because page 2 is missing.
3. **Given** page 1 declares limit 1 and a second page declares limit 2, **When** the read continues, **Then** the read refuses the grant because the limit changed.
4. **Given** every page is sequential, stable, and valid, **When** the cumulative row count equals the declared total at the last page, **Then** the read accepts the grant.

---

### User Story 2 - Refuse a grant list that contains a malformed MSP grant (Priority: P1)

An operator has several MSP grants. One grant in the profile has no usable MSP identifier. The portal refuses the whole discovery instead of skipping the bad grant and reading the valid ones. The operator sees one explicit error that names the malformed grant evidence. No organization read happens for any selected organization.

**Why this priority**: A silently skipped grant means the portal reports partial access as complete. The operator can select organizations that the bad grant would have exposed without knowing that the list is short.

**Independent Test**: Serve a profile with one valid grant and one malformed grant. Discovery and the selected organization read both refuse, and no license read is recorded.

**Acceptance Scenarios**:

1. **Given** a profile with one valid MSP grant and one grant whose identifier is missing, **When** discovery runs, **Then** discovery returns zero choices and one explicit grant error.
2. **Given** the same profile, **When** the operator selects an organization that the valid grant exposes, **Then** the selected organization is not read.
3. **Given** a profile with only valid MSP grants, **When** discovery runs, **Then** every valid grant is read and no grant error appears.

---

### User Story 3 - Keep valid evidence accepted (Priority: P2)

An operator reads an MSP grant that has no organizations. Mist reports a valid page with a total of zero. The portal reports the grant as complete with zero organizations. The portal also keeps accepting the existing single-page and multi-page reads that pass every check.

**Why this priority**: Refusal must not turn a real empty result or a valid read into a false failure.

**Independent Test**: Serve a valid zero-total page and a valid multi-page sequence through the real SDK response path.

**Acceptance Scenarios**:

1. **Given** page 1 declares page 1, limit 1000, and total 0 with no rows, **When** the read runs, **Then** the grant is complete with zero choices and no error.
2. **Given** a valid two-page sequence with stable limit and total, **When** the read runs, **Then** both pages contribute rows and no error appears.

### Edge Cases

- A page declares page 2 first. The read starts at page 1, so the portal refuses the first page.
- A page repeats an earlier page number. The portal refuses the repeated page.
- A page declares a limit or total that differs from the first page. The portal refuses the grant.
- The cumulative rows exceed the declared total. The portal refuses the grant.
- The cumulative rows are fewer than the declared total at the last page. The portal refuses the grant.
- A grant has a key named `msp_id` with an empty string, a number, a list, or a value with spaces. The portal treats the grant as malformed.
- A grant has a `scope` other than `msp`. The portal ignores that grant because it is not an MSP grant, and that ignore is not a silent drop of MSP evidence.
- A profile privilege is not an object. The portal refuses discovery, because the scope of that privilege cannot be proven.
- A list row repeats a previously seen organization identifier on a later page. The existing duplicate check refuses the grant.
- A continuation link returns a page with an out-of-range sequence number. The portal refuses the continuation before any further request.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The first page of one MSP organization read MUST declare `X-Page-Page` equal to `1`. Any other first-page value MUST refuse the grant.
- **FR-002**: Each later page MUST declare `X-Page-Page` equal to the previous page plus one. A skipped, repeated, or decreasing page number MUST refuse the grant.
- **FR-003**: `X-Page-Limit` and `X-Page-Total` MUST have the same value on every page of one read. A change on any later page MUST refuse the grant.
- **FR-004**: The sum of accepted rows across all pages MUST equal `X-Page-Total` when the read completes. A sum below or above the total MUST refuse the grant.
- **FR-005**: Each paging header MUST contain only ASCII decimal digits. `X-Page-Limit` and `X-Page-Page` MUST be at least 1. `X-Page-Total` MUST be at least 0. Any other value MUST refuse the grant.
- **FR-006**: A MSP grant in the profile whose `scope` equals `msp` MUST have a `msp_id` that matches the identifier rule `[A-Za-z0-9][A-Za-z0-9_-]{0,127}`. A malformed `msp_id` MUST refuse the whole discovery with one explicit error. The portal MUST NOT skip the grant and continue with the other grants.
- **FR-007**: A discovery refusal caused by FR-006 MUST prevent every selected comparison read. History exports MUST refuse selections not present in the returned choices.
- **FR-008**: A valid page declaring total 0 with zero rows and valid header values MUST complete with zero choices and no error.
- **FR-009**: Every existing check MUST remain in force. The checks include the exact relative path, the continuation-link validation, the per-page expected row count, the absence refusal for missing headers, the single retry for a rate limit, and the duplicate-identifier refusal.
- **FR-010**: The cross-page checks of FR-001 through FR-004 MUST apply to every completion state that consumes the same discovery result, including the comparison, export, and history reads.
- **FR-011**: A refusal MUST NOT include organization choices from the refused grant. A refusal MUST include one explicit error that names the failed invariant.
- **FR-012**: The feature MUST NOT claim an atomic server snapshot and MUST NOT claim a live endpoint header guarantee.

### Mist Cloud Transport Requirements *(include if feature uses Mist Cloud)*

- The feature uses `mistapi.api.v1.msps.orgs.listMspOrgs(session, msp_id)` for the first page of each MSP grant. This method is the installed SDK method for the endpoint `GET /api/v1/msps/{msp_id}/orgs`.
- The feature uses `mistapi.get_next(session, response)` for each later page. The feature validates the continuation link before the call.
- The feature uses `mistapi.api.v1.self.self.getSelf(session)` for the profile that contains the grants.
- SDK insufficiency: the installed SDK sets `next` only from the paging headers or from a body key named `next`. A list body with missing or malformed headers receives no `next`. The feature therefore validates the raw response headers itself.
- SDK authentication: each call receives the portal's shared session object. The feature adds no credential.
- SDK endpoint parity: the path that the feature validates is the exact path that `listMspOrgs` builds.
- Failure safety: a refused read returns zero choices and one explicit error. A retry does not replay a later page from the beginning.
- Secret redaction: the feature logs no token, password, or response body.

### Key Entities *(include if feature involves data)*

- **MSP grant**: One profile privilege with `scope` equal to `msp`. Key attributes are `msp_id` and the grant scope.
- **Page evidence**: The three paging headers of one response, plus the row count of that page.
- **Snapshot read**: The ordered set of pages for one MSP grant, with the stable limit and total and the cumulative accepted rows.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Every synthetic inconsistent sequence in User Story 1 returns zero choices and one explicit error. The sequences cover a changed total, a skipped page, a changed limit, a non-sequential first page, and a cumulative mismatch in each direction.
- **SC-002**: A profile with one malformed MSP grant returns zero choices, and no selected organization read happens in the same request.
- **SC-003**: Every valid sequence and the valid zero-total page complete with the expected choices and no error.
- **SC-004**: The focused transport tests, the licensing integration tests, and the licensing unit tests report zero failures after the change.
- **SC-005**: No documentation, error message, or log line claims an atomic server snapshot or a live endpoint header guarantee.

## Assumptions

- The feature validates internal consistency only. Concurrent server changes can still produce a page set that no single server state produced. The feature detects only the inconsistencies that appear in the received evidence.
- Mist paging headers on `listMspOrgs` are not documented in the installed OpenAPI specification. The feature assumes nothing about their live presence. A missing header refuses the grant.
- The malformed-grant rule applies only to profile grants whose `scope` equals `msp`. Other scopes keep their current handling.
- No live Mist write test runs for this feature. The tests use synthetic responses through the real SDK response class.
- The existing refusal reasons remain valid. The feature adds no new public operator reason.
- Single-page reads with valid headers keep their current result.
- History exports retain independent direct grants and record discovery errors. This change does not remove that existing behavior.
