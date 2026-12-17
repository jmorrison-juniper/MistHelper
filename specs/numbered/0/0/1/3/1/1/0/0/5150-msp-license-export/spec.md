# Feature Specification: MSP organization license history export

**Feature Branch**: `3924-msp-license-export`

**Spec Number**: `5150`

**Issue**: `#5150`

**Created**: 2026-12-16

**Status**: Implemented. Local validation complete. Remote delivery pending.

**Input**: User description: "MSP level option for exporting all organizations full licensing history details, sales order numbers, start dates, end dates, and current consumption amounts by org. Selection of organizations with deselect. Available from CLI, SSH, and the operations portal. Export in YAML, JSON, and CSV."

## Scope and terms

- **MSP mode**: An operator session that can read the organizations that the Mist account can access. Discovery uses `getSelf` and `listMspOrgs`, the same way the existing licensing comparison does.
- **License history record**: One record returned by the Mist license endpoints. This is a subscription (`licenses`) or an amendment (`amendments`).
- **Current snapshot**: The state that Mist returns at the moment of the read. Mist does not return past snapshots through these endpoints.
- **Consumption**: The `summary` and `usages` values that Mist returns at the moment of the read. Consumption is not a time series.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Export all accessible organizations from the CLI (Priority: P1)

An MSP operator runs the license menu, chooses the organization mode, and gets one export for every organization that the session can access. Each organization has its license records, sales order numbers, start and end dates, and current consumption.

**Why this priority**: This is the core need. Without it, the operator must export each organization one at a time.

**Independent Test**: Run the CLI with mocked Mist responses for three organizations. The export contains one organization record for each organization, and each subscription keeps its `order_id`, start time, end time, and raw fields.

**Acceptance Scenarios**:

1. **Given** the operator answers 2 at the mode prompt, **When** every organization stays selected, **Then** the export writes three formats for each accessible organization.
2. **Given** an organization has no subscriptions, **When** the export runs, **Then** the export keeps that organization with an empty source status and zero record counts.
3. **Given** the Mist summary read fails for one organization, **When** the export runs, **Then** that organization records a failed summary status with its HTTP status. Other organizations still export.

### User Story 2 - Deselect organizations before export (Priority: P1)

The operator sees every accessible organization, deselects some, and sees a preview of the selected names before the export starts. Deselected organizations receive no license request.

**Why this priority**: The operator must control which customer data leaves the session. An unwanted organization must never be read.

**Independent Test**: Select two of three organizations. Assert that the mock Mist client receives zero license requests for the deselected organization.

**Acceptance Scenarios**:

1. **Given** the operator enters the numbers of two organizations to deselect, **When** the preview displays, **Then** the preview lists only the remaining organizations.
2. **Given** the operator deselects every organization, **When** the operator confirms, **Then** the export refuses to run and names the required minimum.
3. **Given** a portal request names an unknown organization, **When** the server validates it, **Then** the server returns HTTP 403 and sends no license request.
4. **Given** a portal request sends an empty `organization_ids` list, **When** the server validates it, **Then** the server returns HTTP 400. An empty list never means all organizations.

### User Story 3 - Use the same export in the operations portal (Priority: P2)

The operator opens the license history page and sees every accessible organization with a checkbox. The operator deselects organizations, starts the export, and downloads the files.

**Why this priority**: The portal is the second operator interface. It must produce the same files as the CLI.

**Independent Test**: Use the Flask test client and the browser test to load the page, deselect one organization, export, and read the three download links.

**Acceptance Scenarios**:

1. **Given** the page loads, **When** discovery succeeds, **Then** every organization appears with a stable checkbox and all are selected by default.
2. **Given** the operator exports, **When** the server responds, **Then** the page lists one download link for each requested format.
3. **Given** a download link names a file outside the export naming pattern, **When** the request arrives, **Then** the server returns HTTP 404.

### User Story 4 - Use the same export over SSH (Priority: P3)

An operator who connects through the SSH runner sees the same menu and the same selection prompts. No separate SSH code path exists.

**Why this priority**: The SSH runner starts MistHelper directly, so the CLI path covers it. The story confirms the prompts work without a terminal UI.

**Independent Test**: Run the CLI with piped input that ends before the selection prompt. The prompt returns the safe default or stops cleanly, and the run does not hang.

**Acceptance Scenarios**:

1. **Given** the input stream ends during the selection prompt, **When** the export runs, **Then** the export stops without a traceback and writes no file.
2. **Given** the operator presses Ctrl+C during a prompt, **When** the prompt returns, **Then** the export stops safely.

### Edge Cases

- What happens when discovery returns no organizations? The export stops and reports that no organization is accessible. No license request occurs.
- What happens when a license record has an unknown field? The raw JSON and the JSON, YAML, and CSV `raw_json` cells keep the field.
- What happens when a value starts with `=`, `+`, `-`, or `@`? The CSV writer prefixes the cell with an apostrophe.
- What happens when Mist returns a list where an object is expected? The organization records a failed status for that source. Other sources still export.
- What happens when the site usage read returns more pages? The export records `complete: false` for that source and names the limit. It does not infer missing rows.
- What happens when two organizations share a name? Each organization keeps its own `org_id`. The export never merges records by name.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The system MUST offer the organization license history export from menu 238 through a mode prompt. The prompt runs before the MSP picker and works for zero, one, and several MSP grants. The default answer keeps the legacy MSP export.
- **FR-002**: The system MUST discover accessible organizations through the shared `OrganizationAccess.discover()` method. It MUST NOT build organization lists from submitted IDs.
- **FR-003**: The system MUST default to all discovered organizations when the operator gives no selection.
- **FR-004**: The system MUST treat an explicit empty selection as an error. It MUST NOT treat an explicit empty selection as all organizations.
- **FR-005**: The system MUST reject any selected organization ID that discovery did not return, with HTTP 403 in the portal and a refusal in the CLI.
- **FR-006**: The system MUST send zero license requests for a deselected or unselected organization.
- **FR-007**: The system MUST read `getOrgLicensesSummary` for each selected organization. This read returns `licenses`, `amendments`, `entitled`, `summary`, `usages`, and `fully_loaded`.
- **FR-008**: The system MUST read `getOrgLicensesBySite` for each selected organization to report site-level use.
- **FR-009**: The system MUST preserve every source field, including unknown nested fields, in the JSON and YAML outputs.
- **FR-010**: The system MUST write a lossless CSV. Each CSV row MUST carry a `raw_json` cell with the complete source record.
- **FR-011**: The system MUST write JSON, YAML, and CSV from one in-memory snapshot in one run.
- **FR-012**: The system MUST keep an organization row for every selected organization, including organizations with no licenses and organizations with a failed read.
- **FR-013**: The system MUST distinguish an empty source (status `ok` with zero records) from a failed source (status `failed` with an error). Each organization carries a complete boolean and a failure manifest.
- **FR-014**: The system MUST add UTC ISO 8601 fields for each start time, end time, created time, and modified time. The system MUST keep the raw epoch value in the original field.
- **FR-015**: The system MUST state the history scope in every export. The state is `current_snapshot`, and the note says that past snapshots are not reconstructed.
- **FR-016**: The system MUST report consumption as the current `summary` and `usages` values. It MUST NOT label these values as a time series.
- **FR-017**: The system MUST apply CSV formula safety to every text cell that the operator or Mist controls.
- **FR-018**: The system MUST write files only inside the data directory. The system MUST generate filenames on the server, and it MUST NOT use operator text in a path.
- **FR-019**: The portal download route MUST accept only generated filenames. The resolved file parent MUST equal the resolved export directory. Redirecting paths outside that directory MUST fail.
- **FR-020**: The system MUST use only GET requests for Mist reads. It MUST NOT call any write endpoint.
- **FR-021**: The system MUST read Mist data through the mistapi SDK. It MUST NOT send direct HTTP requests to Mist.
- **FR-022**: The system MUST apply the shared request pacing and the single 429 retry from `MistApiRequester`.
- **FR-023**: The CLI prompts MUST use `InputUtils.safe_input`. The CLI MUST stop safely on end of input and on an interrupt.
- **FR-024**: The portal MUST expose each control with a stable `data-testid` attribute.
- **FR-025**: The system MUST NOT log a token, a password, or the raw API session.
- **FR-026**: The system MUST NOT add a database, a server, a port, or a dependency. PyYAML is already in `requirements.txt`.
- **FR-027**: The system MUST NOT change the MSP picker behavior that issue #5030 added to menu 238. The numbered choices, the portal ID answer, the manual ID prompt, and the MSP file names keep their behavior.

### Mist Cloud Transport Requirements *(include if feature uses Mist Cloud)*

- **SDK methods used**: `mistapi.api.v1.self.self.getSelf`, `mistapi.api.v1.msps.orgs.listMspOrgs`, `mistapi.api.v1.orgs.licenses.getOrgLicensesSummary`, and `mistapi.api.v1.orgs.licenses.getOrgLicensesBySite`. All four are GET calls.
- **WebSocket transport**: Not used.
- **SDK insufficiency**: Not applicable. The SDK exposes each endpoint.
- **SDK authentication**: The feature passes the existing shared `APISESSION` or the CLI `apisession` object to each SDK call.
- **SDK endpoint parity**: The contract test checks each method name and the GET verb from `documentation/mist-api-openapi31json.json`.
- **Failure safety**: Each failed read records a manifest status. A failure does not stop other organizations.
- **Secret redaction**: A synthetic exception text test proves that the export output does not contain the exception text.

### Key Entities *(include if feature involves data)*

- **Selection**: The list of organization IDs chosen from discovery. It has a mode (`all` or `selected`), the requested count, and the exported count.
- **Organization record**: One organization with its `org_id`, name, source, manifest, and the raw summary fields.
- **Subscription record**: One item of `licenses`. It has `id`, `subscription_id`, `order_id`, `org_id`, `type`, `quantity`, `remaining_quantity`, `start_time`, `end_time`, `created_time`, and `modified_time`, plus any extra raw fields.
- **Amendment record**: One item of `amendments` with similar fields.
- **Site usage record**: One item returned by `getOrgLicensesBySite`.
- **Manifest**: For each source, the status, the HTTP status, the error text, the record count, and the complete flag.
- **Snapshot**: The complete in-memory result of one export run. The JSON, YAML, and CSV writers read it.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A mocked three-organization run writes three files, one for each format, and each file contains all three organizations.
- **SC-002**: A deselected organization receives zero SDK calls in the mocked test. The test counts the calls.
- **SC-003**: An empty explicit selection and an unknown organization ID both fail before any SDK call.
- **SC-004**: The CSV round trip restores each raw record from `raw_json` exactly.
- **SC-005**: Each formula-leading cell in the CSV starts with an apostrophe in the mocked test.
- **SC-006**: The portal browser test deselects one organization and downloads three formats.
- **SC-007**: Every local gate listed in `design/quickstart.md` passes, or the failing gate and its evidence appear in the final report.

## Assumptions

- The operator uses a Mist session that can read `getSelf` and `listMspOrgs`.
- The operator has read access to each selected organization.
- `getOrgLicensesSummary` returns the root fields in the installed SDK and the OpenAPI file.
- `getOrgLicensesBySite` returns a list, as the OpenAPI `usage_org_licenses` type states.
- `listMspOrgs` has no pagination parameter in the installed SDK. The contract test records that fact.
- Mist does not return past license snapshots through these endpoints. The export states that limit.
- The portal uses its existing address access controls, shared Mist session, and CSRF protection. This feature does not add operator sign-in.
- The shared navigation file `web_portal/templates/base.html` is not changed. Menu 238 on `/operations` opens `/license-history`. The comparison page also links there.
- Issue #5151 owns the `spec-route.ps1` change and its guard test. This feature does not change them.
