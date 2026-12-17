# Contract: Licensing comparison parity

## Existing routes

Retain `GET /license-comparison` and `GET /api/license-comparison/organizations`.
Retain `POST /api/license-comparison` and `POST /api/license-comparison/export`.
Retain the existing operator account and CSRF boundaries.

## Comparison request

```json
{
  "organization_ids": ["authorized-organization"],
  "manual_rows": [
    {
      "row_id": "manual-office",
      "name": "Manual office",
      "inventory": {"AP": 3, "SWITCH": 1, "GATEWAY": 0},
      "licenses": {"SUB-MAN": 8},
      "entitled": {"SUB-MAN": 20}
    }
  ]
}
```

Reject invalid input with HTTP `400`.
Reject inaccessible organization identifiers with HTTP `403`.
Return HTTP `401` when the operator session ends.
Refuse incomplete access discovery before organization-specific reads.

## Response and report

Preserve `results`, `discovery_errors`, and explicit endpoint status.
Calculate aggregate purchases in the browser, as the source does.
Do not submit that pool to the existing per-organization balance API.
The visible table defines the operator-prepared report.

Use the column order `Organization`, `Status`, `APs`, `Switches`, `Gateways`, `Total devices`, then sorted license names.
Use the same organization, `TOTAL`, and calculated `REMAINING` rows in the browser and CSV.
Keep source attribution in the exported data.
Do not serialize endpoint objects into visible report cells.

## CSV safety

The export request contains `columns` and `rows`.
Each row is a scalar cell array aligned with the validated column names.
Reject missing columns, duplicate columns, invalid license column names, nested values, and inconsistent row lengths.
Append the source attribution column at the output boundary.

Preserve embedded commas, quotes, and line breaks through the shared CSV writer.
Neutralize formula-like text at the output boundary.
Prefix non-name license pairs with a space so spreadsheets retain text.
Permit negative numeric remaining quantities.
Resolve files only within the active account output directory.

## Discovery continuation

Start with the named SDK `listMspOrgs`.
Continue with SDK `get_next` only after validating the continuation.
Require the same MSP organization path.
Reject external hosts, fragments, repeated links, malformed rows, invalid identifiers, and duplicate rows within one MSP snapshot.
A later failure invalidates the snapshot rather than publishing an earlier partial page as complete.
Require valid `X-Page-Limit`, `X-Page-Page`, and `X-Page-Total` evidence for each MSP list response.
Require row counts and continuation links to agree with that evidence.
Missing or malformed evidence refuses the snapshot, including an empty response.
An unset SDK continuation alone does not prove completeness.

The endpoint schema does not declare these headers.
The installed SDK uses them for list pagination, but their presence on this exact live endpoint remains unverified.
The implementation must refuse ambiguous completeness rather than assume that every organization was returned.

## Interface stability

Preserve existing selection, comparison, refresh, manual-row, export, and account test identifiers.
Add explicit identifiers for manual entitlement fields and comparison-wide purchase fields.
Use one `SUB-AI` purchase field.
State that MSP access follows the signed-in account permissions.
