# Research: MSP Picker for License Export

## Decision 1: Use the Current Session's MSP Grants

Use the MSP grants that the authenticated session already holds. Each grant provides an MSP ID and may provide a name and role. Do not make a new Mist Cloud request to build the list.

**Rationale**: `MainEntrypoint` stores the grants with the active session. `detect_msp_privileges` returns normalized grant records. The menu can use this data without extra network traffic.

**Alternatives considered**:

- Call `getSelf` again when menu 238 starts. Do not use this option because the session already stores the grants.
- Ask for an MSP ID every time. Do not use this option when the current session has grants because operators then need to find and copy an ID.

## Decision 2: Show One Choice per Unique MSP

Build the list from valid MSP IDs and remove repeated grants with the same ID. Keep the first grant record and preserve the original order.

**Rationale**: One operator can have more than one grant for the same MSP. `MSPInventoryExporter` already skips repeated MSP IDs.

**Alternatives considered**:

- Show every grant record. Do not use this option because one MSP could appear more than once.
- Sort the grants by name. Do not use this option because the session order is stable and sorting is not required.

## Decision 3: Preserve the Existing Web Portal Answer

Accept an exact MSP ID when the current list contains that ID. The web portal already sends its selected MSP ID to menu 238.

**Rationale**: The CLI can show numbered MSP choices while the existing portal control keeps its current behavior.

**Alternatives considered**:

- Change the portal control and its answer contract. Do not use this option because the request targets the CLI menu.
- Reject all non-numeric selections. Do not use this option because it would break the existing portal answer.

## Decision 4: Keep the Manual ID Fallback

Use the existing MSP ID prompt when the current session has no valid MSP grants.

**Rationale**: Some sessions do not expose a cached list. The existing prompt keeps those sessions usable.

**Alternatives considered**:

- Stop the operation when no grants exist. Do not use this option because it removes the current manual-ID path.
- Make a separate network request to search for MSPs. Do not use this option because the current session grants already provide the supported selection list.

## Scope

This feature changes menu 238 only. It does not change the other MSP-scoped menus, the web portal control, the Mist API contract, or the export schema.
