# Data Model: Licensing comparison parity

## Comparison input

- `organization_ids`: Unique authorized organization identifiers.
- `manual_rows`: Unique `manual-` identifiers, names, inventory counts, usage counts, and entitlement counts.
- `purchased_amounts`: A flat map from normalized license names to nonnegative whole counts.

Reject nested per-organization purchase maps.
Reject Boolean, negative, fractional, and unsafe numeric values.
Do not send manual organization identifiers to Mist.

## Organization result

Preserve the existing account-authorized endpoint outcomes and explicit request status.
Manual summaries use separate `summary` and `entitled` maps.
A missing map remains unavailable.
An absent key in a valid map represents zero.

## Normalized report

The report contains sorted license names, column labels, organization rows, a total row, and an optional remaining row.
Each row has a kind and a cell array aligned with the columns.
Summary counts use the same normalized values.

License cells preserve the usage and entitlement pair.
Inventory cells preserve whole counts or explicit unavailable text.
A total containing unavailable input remains incomplete.
A remaining count with unknown entitlement remains unavailable.

## Purchase calculation

The effective purchased quantity is the explicit type quantity plus its supported bundle contribution.
The remaining quantity is effective purchases minus aggregate entitlement.
Negative remaining quantities represent deficits and remain valid output.
The five `SUB-AI` components each receive one quantity per purchased bundle.

## Browser working state

Use a new versioned browser-session key for the changed purchase contract.
Preserve previous storage without silently interpreting nested purchases as a global pool.
Retain current selections, manual inputs, and purchase inputs after a reload.
Invalidate results after an input changes.

The state sequence is `signed_out`, `ready`, `reading`, then `result` or `error`.
Logout and expiry remove account-derived organizations and report data.
No browser working state grants authorization.
