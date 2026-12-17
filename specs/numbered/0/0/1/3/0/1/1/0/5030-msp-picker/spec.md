# Feature Specification: MSP Picker for License Export

**Feature Branch**: `5030-msp-picker`

**Created**: 2026-12-11

**Status**: Draft

**Input**: User description: "Menu 238 should show MSPs the operator can select from instead of asking for an ID."

## User Scenarios & Testing

### User Story 1 - Select an MSP for license export (Priority: P1)

An operator runs menu 238 to export MSP license information. When the current session has multiple unique MSP grants, MistHelper displays a numbered list. The operator selects an MSP by number. When the session has one unique grant, MistHelper identifies that MSP and uses it without asking for an ID. When no valid grant exists, the current manual ID prompt remains available.

**Why this priority**: The operator can select an accessible MSP by name instead of finding and copying its ID.

**Independent Test**: Provide two unique MSP grants, select the second item, and verify that the export uses the second grant.

**Acceptance Scenarios**:

1. **Given** a session with multiple unique MSP grants, **When** the operator starts menu 238, **Then** MistHelper lists each MSP once with its name and role.
2. **Given** a list of multiple MSPs, **When** the operator selects a number, **Then** MistHelper exports licenses for the matching MSP.
3. **Given** one valid MSP grant, **When** the operator starts menu 238, **Then** MistHelper identifies and uses that MSP without asking for an ID.
4. **Given** no valid MSP grants, **When** the operator starts menu 238, **Then** MistHelper asks for an MSP ID as it does now.
5. **Given** an invalid choice or cancellation, **When** the operator leaves the picker, **Then** MistHelper makes no export request and writes no export file.
6. **Given** the existing web portal submits a valid MSP ID, **When** the picker receives it, **Then** MistHelper selects the matching grant.

### Edge Cases

- If the session contains repeated grants for one MSP ID, show that MSP once.
- If a grant has no valid MSP ID, omit it from the picker.
- If no valid grants remain, use the manual MSP ID prompt.
- If an MSP name is absent, show a clear fallback label.
- If the operator enters a blank value, an invalid number, or an end-of-file condition, return to the menu without an export request.

## Requirements

### Functional Requirements

- **FR-001**: When the current session contains multiple valid, unique MSP grants, the menu MUST show one numbered choice for each MSP.
- **FR-002**: Each choice MUST show the MSP name and role when those values exist.
- **FR-003**: The menu MUST use the MSP ID that belongs to the selected choice. It MUST also accept a matching MSP ID from the existing web portal.
- **FR-004**: When exactly one valid MSP grant exists, the menu MUST identify and use that MSP without asking for an ID.
- **FR-005**: When no valid MSP grant exists, the menu MUST keep the current manual MSP ID prompt.
- **FR-006**: The picker MUST show each MSP ID once, even when the session contains repeated grants.
- **FR-007**: A cancelled or invalid choice MUST return to the menu before any export request or file write.
- **FR-008**: The menu MUST preserve the existing license export data, filenames, and output keys.
- **FR-009**: The menu MUST NOT make a new network request to build the MSP list.
- **FR-010**: The menu MUST NOT display or log credentials or API tokens.

### Mist Cloud Transport Requirements

- The export MUST continue to use the existing `mistapi.api.v1.msps.licenses.listMspLicenses` method.
- The change MUST add no new Mist Cloud request and MUST NOT use direct HTTP.
- Tests MUST verify that the selected MSP ID and the existing authenticated session reach the SDK method.
- Tests MUST verify that cancellation and API failure do not cause an export write.
- Tests MUST verify that no credential or token value appears in output or logs.

### Key Entities

- **MSP grant**: An access record with an MSP ID and optional name and role.
- **License export**: The license data requested for one selected MSP.

## Success Criteria

### Measurable Outcomes

- **SC-001**: Every valid MSP ID appears no more than once in the numbered list.
- **SC-002**: An operator with multiple MSP grants can select the target by number without typing its ID.
- **SC-003**: An operator with one MSP grant can start the export without an ID prompt.
- **SC-004**: An operator with no MSP grants can still use the manual ID prompt.
- **SC-005**: A cancelled or invalid choice produces zero export requests and zero export files.

## Assumptions

- The current authenticated session provides the MSP grants that the operator can access.
- Grants with the same MSP ID refer to the same MSP and appear as one choice.
- A session without valid MSP grants must retain the manual ID path for existing token-based use.
- The existing web portal continues to submit a selected MSP ID.
- Automatically using the only available MSP matches the established interactive login flow.
