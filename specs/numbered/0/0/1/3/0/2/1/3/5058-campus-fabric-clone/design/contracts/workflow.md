# Workflow Contracts: Campus Fabric Clone

## Discovery and review

Both interfaces use the same validated selection and immutable plan. A plan includes source and destination names and identifiers, component selections, dependencies, translated addresses, protected connectivity, conflicts, unsupported items, and proposed actions. Discovery sends no writes.

## Authorization

The CLI and portal show the full review before accepting exact `CONFIRM`. Approval belongs to the authenticated operator and exact plan fingerprint. A changed plan, expired evidence, another operator, or a different destination invalidates approval.

## Execution

The source adapter exposes read operations only. The destination adapter exposes only verified create operations. A destination operation cannot run when object isolation, conflict detection, atomicity, permission, or address safety is unknown. A fresh read does not substitute for an atomic server guarantee.

An operation failure blocks its dependents. An uncertain result blocks retries and dependents until reconciliation establishes the destination state. Independent actions continue only when their evidence remains valid.

## Reporting

The CLI and portal report each action as created, skipped, blocked, failed, or unknown. Reports show dependency failures and recovery guidance. Reports and logs do not disclose secrets.
