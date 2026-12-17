# Data Model: MSP Picker for License Export

## MSP Grant

An MSP grant describes an MSP that the current authenticated session can access.

| Field | Requirement | Use |
|---|---|---|
| `msp_id` | Required non-empty text | Identifies the MSP and selects the export scope. |
| `msp_name` | Optional text | Names the MSP in the list. |
| `role` | Optional text | Shows the operator's role in the list. |

Grants with the same `msp_id` represent one MSP. The picker shows one choice for that identifier.

## MSP Choice

An MSP choice is a temporary view of one valid MSP grant. It is not stored in a database or output file.

- A numbered choice maps to one `msp_id`.
- The existing web portal may submit the exact `msp_id` instead of a number.
- A missing name uses a clear label based on the MSP ID.
- A missing or empty `msp_id` cannot be selected.

## Selection Result

The selection result is either one MSP ID or no selection.

- A valid numbered choice returns the matching MSP ID.
- A matching portal MSP ID returns the same MSP ID.
- A cancelled or invalid choice returns no selection.
- No valid grant uses the existing manual MSP ID prompt.
