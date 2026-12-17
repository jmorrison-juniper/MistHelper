# Research: Licensing comparison parity

## Source reference

The reference is `jmorrison-juniper/MistOrgLicensingComparison` at `c1112220ea97653a250b433f6ddde23e7efcca80`.
Its source template contains the comparison calculations.
The source backend returns organization rows without aggregate totals.

| Source evidence | Verified behavior |
| --- | --- |
| `templates/index.html` | License cells show usage and entitlement. |
| `templates/index.html` | One purchase pool subtracts aggregate entitlement. |
| `templates/index.html` | `SUB-AI` contributes one purchase to each of five components. |
| `templates/index.html` | Manual rows accept usage and entitlement. |
| `templates/index.html` | CSV follows the visible table and preserves license pairs as text. |
| Source inventory service | Device totals include APs, switches, and gateways. |
| `tests/frontend.test.cjs` | The bundle fixture produces `SUB-MAN=5` and `SUB-VNA=-2`. |

The source offline Node suite passed four tests without external dependencies or live requests.
The downloaded source remained outside the repository.
Attribution and exact source bytes remain intact.

## Calculation decision

**Decision**: Use one purchase pool and subtract the aggregate entitlement.

**Rationale**: This preserves the requested source result. The previous migration intentionally used a different calculation.

**Alternative rejected**: Retain per-organization purchase-minus-usage balances.
That alternative cannot produce equal source results when entitlement differs from usage.

`SUB-AI` purchases contribute to `SUB-MAN`, `SUB-VNA`, `SUB-AST`, `SUB-ENG`, and `SUB-PMA`.
The bundle column remains independent.
Do not subtract bundle entitlement from component entitlement again.
This convention compares reported values. It does not infer a new Mist entitlement model.

## Report decision

**Decision**: Submit the visible table to the existing validating CSV endpoint.

**Rationale**: The current CSV serializes endpoint responses instead of the visible table.
A single visible report prevents another difference between the browser and export.

**Alternative rejected**: Duplicate browser calculations in a separate server report builder.
The source also exports the visible table.
The endpoint validates columns, row dimensions, and scalar values before writing.
Keep structural validation, formula protection, private paths, and source attribution.
The exported comparison is an operator-prepared report, not signed proof of Mist responses.

## Manual data decision

**Decision**: Keep separate validated usage and entitlement maps for manual rows.

**Rationale**: One count cannot preserve a source value such as `8 / 20`.
Derive total devices from the three device classes instead of accepting an inconsistent independent total.

## Discovery decision

**Decision**: Use the public SDK continuation helper with validated continuation paths and strict page validation.

**Rationale**: The installed `listMspOrgs` signature accepts only the session and MSP identifier.
The installed `get_all` helper can return partial results when continuation fails.
Neither silent truncation nor an organization-count cap satisfies the complete snapshot requirement.

**Alternative rejected**: Construct direct HTTP requests or trust arbitrary continuation URLs.
The SDK already supplies the required authenticated transport.

## Retained improvements

Do not copy source markup interpolation, spreadsheet formulas, error-to-zero conversion, lenient manual parsing, or unchecked organization identifiers.
Keep account isolation, CSRF, explicit errors, browser-session persistence, and input validation.
Do not copy the source duplicate `SUB-AI` input or stale remaining row behavior.

## Authoritative management context

The local `juniper-mist-management` skill distinguishes entitlement from usage.
Its subscription scope guide identifies AP, switch, and gateway service counts.
Its wireless guide identifies the all-service `SUB-AI` bundle.
The source fixture supplies the exact comparison convention and expected results.
