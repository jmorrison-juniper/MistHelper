# Feature Specification: Licensing comparison parity

**Feature Branch**: `5234-licensing-comparison-parity`

**Created**: 2026-12-17

**Status**: Approved for autonomous implementation

**Input**: Finish the licensing comparison migration after the MSP authentication repair. Verify equal results, interface behavior, and usability.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Compare the same organization values (Priority: P1)

The operator selects organizations and reads the same license and inventory values as the source application.
The operator can identify an incomplete result without interpreting response objects.

**Why this priority**: Incorrect or missing values prevent a useful comparison.

**Independent Test**: Compare two synthetic organizations with different usage and entitlement counts. Compare the displayed values with the pinned source contract.

**Acceptance Scenarios**:

1. **Given** complete organization access, **When** discovery finishes, **Then** every available organization appears once.
2. **Given** multiple discovery pages, **When** discovery finishes, **Then** the list includes each validated page.
3. **Given** malformed or incomplete discovery, **When** the operator requests a comparison, **Then** the portal refuses a complete snapshot.
4. **Given** selected organizations, **When** comparison finishes, **Then** each license cell shows usage and entitlement separately.
5. **Given** an unavailable read, **When** comparison finishes, **Then** affected values and totals remain explicitly incomplete.
6. **Given** inventory with other device types, **When** totals appear, **Then** total devices includes only APs, switches, and gateways.

### User Story 2 - Calculate one purchase pool (Priority: P1)

The operator enters purchases once for the comparison, not once for each organization.
The portal subtracts aggregate entitlement from the purchase pool.

**Why this priority**: The previous migration changed the source calculation to purchases minus usage for each organization.

**Independent Test**: Enter the source purchase fixture and verify every component balance, including a negative remaining count.

**Acceptance Scenarios**:

1. **Given** entitlement `5`, usage `3`, and purchases `4`, **When** the operator calculates, **Then** the remaining count is `-1`.
2. **Given** ten `SUB-AI` purchases and two `SUB-MAN` purchases, **When** `SUB-MAN` entitlement is seven, **Then** five remain.
3. **Given** ten `SUB-AI` purchases and twelve `SUB-VNA` entitlements, **When** the operator calculates, **Then** the remaining count is `-2`.
4. **Given** a bundle purchase, **When** the operator calculates, **Then** each of its five source-defined components receives that purchase quantity.
5. **Given** manual rows, **When** the operator enters usage and entitlement, **Then** both values contribute to the matching totals.
6. **Given** changed manual or purchase values, **When** a prior result exists, **Then** the portal invalidates that result before export.

### User Story 3 - Export the visible comparison (Priority: P2)

The operator exports readable comparison columns, totals, and remaining counts.
The operator retains working controls on a desktop or a narrow screen.

**Why this priority**: A serialized response object does not preserve the source report workflow.

**Independent Test**: Compare real-shaped synthetic data and one manual row, calculate purchases, and inspect the downloaded CSV.

**Acceptance Scenarios**:

1. **Given** a comparison, **When** the operator exports, **Then** the CSV contains readable organization, inventory, and license columns.
2. **Given** totals and remaining counts, **When** the operator exports, **Then** the CSV contains the same report rows.
3. **Given** a formula-like organization name, **When** the operator exports, **Then** the spreadsheet treats the name as text.
4. **Given** a license pair such as `8 / 10`, **When** the operator exports, **Then** the value does not become a spreadsheet date.
5. **Given** a page reload, **When** the browser session remains active, **Then** current manual rows and purchases remain available.
6. **Given** a 390-pixel viewport, **When** the operator uses the page, **Then** controls remain accessible without page-wide horizontal overflow.

### Edge Cases

- Empty selection, duplicate IDs, and unauthorized organizations cannot trigger organization-specific reads.
- A failed later discovery page cannot become a successful first-page-only result.
- Non-object discovery rows, blank IDs, duplicate page rows, and repeated pagination links cause explicit errors.
- Pagination cannot change the MSP path, send credentials to another host, or loop through a previously visited link.
- Valid empty count maps represent zero. Missing maps, invalid values, and failed reads remain unavailable.
- Unknown license types remain visible without an invented description.
- Zero purchases are valid. Negative, fractional, Boolean, and unsafe numeric counts are invalid.
- Manual rows cannot replace discovered organizations or reuse another manual row identifier.
- Missing entitlement does not become usage when the operator calculates a purchase balance.
- Negative remaining counts remain numeric deficits, not input-validation errors.
- An ended account session clears account-derived rows and results.
- Old per-organization purchase records must not silently become a comparison-wide purchase pool.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Use source revision `c1112220ea97653a250b433f6ddde23e7efcca80` as the comparison reference.
- **FR-002**: Preserve complete, deduplicated organization discovery through the authenticated account.
- **FR-003**: Refuse malformed or incomplete discovery explicitly. Do not impose an organization-count cap.
- **FR-004**: Preserve organization selection, Select All, Refresh, selection counts, and deselection.
- **FR-005**: Display organization, read status, APs, switches, gateways, total devices, and sorted license types.
- **FR-006**: Show license usage and entitlement separately in each organization and total row.
- **FR-007**: Calculate total devices from AP, switch, and gateway counts only.
- **FR-008**: Provide one purchased-license pool for the whole comparison.
- **FR-009**: Calculate remaining licenses as effective purchases minus aggregate entitlement, never minus usage.
- **FR-010**: Expand `SUB-AI` purchases into one each of `SUB-MAN`, `SUB-VNA`, `SUB-AST`, `SUB-ENG`, and `SUB-PMA`.
- **FR-011**: Calculate the `SUB-AI` column independently. Do not subtract bundle entitlement from component entitlement again.
- **FR-012**: Permit manual organization names, inventory counts, license usage, and license entitlement without Mist requests for manual rows.
- **FR-013**: Reject invalid counts and duplicate manual identities before organization-specific reads.
- **FR-014**: Preserve explicit unavailable values and incomplete totals. Do not copy the source error-to-zero behavior.
- **FR-015**: Export the visible report columns and rows, including `TOTAL` and a calculated `REMAINING` row.
- **FR-016**: Preserve formula neutralization, license-pair text preservation, private output containment, and source attribution.
- **FR-017**: Preserve the shared portal navigation, theme controls, charcoal panels, magenta accents, and summary cards.
- **FR-018**: Preserve browser-session working data and invalidate results after an input changes.
- **FR-019**: Preserve account isolation, regional cloud selection, MFA, CSRF, logout, expiry, and fail-closed authorization.
- **FR-020**: Make MSP access detection explicit without adding a user-controlled privilege switch.
- **FR-021**: Preserve the JSON, YAML, and CSV license-history export as a separate workflow.
- **FR-022**: Use synthetic fixtures for verification. Do not perform live Mist configuration writes or request credentials in chat.
- **FR-023**: Record verified differences from the source instead of copying unsafe or inconsistent source behavior.
- **FR-024**: Give new interactive controls stable `data-testid` values.

### Mist Cloud Transport Requirements

The existing named SDK operations remain the only initial REST interface:
`getSelf`, `listMspOrgs`, `getOrgLicensesSummary`, `getOrgLicensesBySite`, and `getOrgInventory`.
Use the public SDK `get_next` helper for MSP continuation pages because `listMspOrgs` has no page parameters.
Validate each continuation before that helper receives it.
Do not use the SDK `get_all` helper because its partial-return behavior cannot prove completeness.

Contract tests must prove SDK argument compatibility, complete pagination, malformed-page refusal, retries, authorization, and secret-safe failures.
No new HTTP client, endpoint, transport, service, public port, or database is required.

### Key Entities

- **Comparison**: Selected organizations, manual rows, readable report rows, and completeness information.
- **License pair**: Distinct usage and entitlement counts for one normalized license type.
- **Purchase pool**: One validated count for each purchased license type across the comparison.
- **Remaining count**: Effective purchased count minus known aggregate entitlement.
- **Discovery snapshot**: Complete validated organizations available to the active account.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Every pinned deterministic source fixture produces the same complete-data license totals and remaining counts.
- **SC-002**: A three-row comparison produces matching displayed and exported values in every report column.
- **SC-003**: Every malformed, repeated, denied, or failed-page discovery fixture produces an explicit refusal.
- **SC-004**: Manual, purchase, comparison, and export journeys pass at desktop and 390-pixel widths.
- **SC-005**: Account-bound licensing tests retain their existing isolation and session-end behavior.
- **SC-006**: The merged deployment reports the exact protected merge revision and serves the updated comparison page.

## Assumptions

- The user authorizes autonomous specification, tests, commits, protected merge, and application-container deployment.
- The source and target need equal complete-data results, not equal insecure implementation details.
- Existing account isolation replaces the source shared-token model.
- Explicit failures, escaped text, formula protection, derived manual device totals, and session persistence remain intentional improvements.
- The source bundle calculation is a comparison convention. It does not claim that entitlement equals current consumption.
- An absent count within a validated count map is zero. An absent or invalid count map is unavailable.
- The browser purchase state changes deliberately to a flat comparison-wide map.
- The comparison request does not submit the global pool as per-organization purchases.
- Existing optional API balance details do not define the visible comparison-wide report.
- Old saved purchase data must not receive an inferred aggregate meaning.
- Existing license-history exports and campus worker authorization remain outside the parity implementation.
- Issue #5235 addresses discovery completeness within this comparison workflow. No campus worker files change here.
