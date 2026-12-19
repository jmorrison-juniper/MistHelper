# Workflow Contracts: Campus Fabric Clone

## Discovery and review

Both interfaces use the same validated selection and immutable plan. A plan includes source and destination names and identifiers, component selections, dependencies, translated addresses, protected connectivity, conflicts, unsupported items, and proposed actions. Discovery sends no writes.

## Isolated read boundary

The CLI and portal must not call the SDK through the application process. Each operator uses an
isolated worker that owns the authenticated Mist session. The worker must silence SDK output before
authentication and before each read. A worker failure must not change the logging of another
operator or disclose SDK output, request URLs, response bodies, or credentials.

The interfaces exchange bounded, validated request and reply records with the worker. They do not
receive the SDK session or a raw Mist response. Each command names an allowlisted read and the
minimum scope it needs. It returns only the fields needed for selection or a safe failure code.
The worker must reject malformed requests, oversized replies, incomplete pages, and unknown commands.
It must not return partial results as a complete inventory.

The worker binds each scoped request to its authenticated operator and selected MSP. Identity and
MSP discovery may run before the MSP selection. Before an organization-specific read, the worker
must verify that the selected MSP grants access to that organization. Before a site-specific read,
it must verify that the selected site belongs to that organization. An organization grant through
a different MSP does not satisfy the selected-MSP check. The worker must repeat these checks for
each scoped read. A validated list does not prove that the server returned an atomic snapshot.

Timeouts, cancellation, and worker termination must prevent a late reply from becoming selection
evidence. The interfaces must show the failure and must not accept a partial selection as a plan.
The worker must expose no write command. Selection and projected reads cannot authorize a write.

The operator process disables SDK output before login and again before each GET request.
Menu 310 and the Operations portal use the private operator session for a manual address preview only.
The current SDK-backed selector is not available to operators.
The worker does not yet verify membership through one selected MSP for each clone read.

## Authorization

The CLI and portal show the full review before accepting exact `CONFIRM`. Approval belongs to the authenticated operator and exact plan fingerprint. A changed plan, expired evidence, another operator, or a different destination invalidates approval.

## Execution

The source adapter exposes read operations only. The destination adapter exposes only verified create operations. A destination operation cannot run when object isolation, conflict detection, atomicity, permission, or address safety is unknown. A fresh read does not substitute for an atomic server guarantee.

An operation failure blocks its dependents. An uncertain result blocks retries and dependents until reconciliation establishes the destination state. Independent actions continue only when their evidence remains valid.

## Reporting

The CLI and portal report each action as created, skipped, blocked, failed, or unknown. Reports show dependency failures and recovery guidance. Reports and logs do not disclose secrets.
