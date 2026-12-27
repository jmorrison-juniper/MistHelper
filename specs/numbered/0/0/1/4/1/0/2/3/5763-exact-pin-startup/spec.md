# Feature Specification: Keep Exact Dependency Pins

**Feature Branch**: `jmorrison-juniper-exact-pin-auto-upgrade-fix`

**Created**: 2026-12-27

**Status**: Draft

**Input**: User description: "Keep packages that requirements.txt pins with == at their locked version during startup auto-upgrade."

## User Scenarios & Testing

### User Story 1 - Preserve a Matching Exact Pin (Priority: P1)

An operator starts MistHelper with automatic dependency upgrades enabled. A package that meets its exact version pin remains unchanged.

**Why this priority**: An unnecessary upgrade can damage the active Python environment.

**Independent Test**: Provide a matching exact pin and a newer published version. Confirm that startup does not change the installed package.

**Acceptance Scenarios**:

1. **Given** an installed package meets an exact version pin, **When** a newer version is available, **Then** startup leaves the installed version unchanged.
2. **Given** startup skips an upgrade because of an exact pin, **When** the operator reads the startup log, **Then** the log names the package and pinned version.

### User Story 2 - Preserve Other Dependency Behavior (Priority: P2)

An operator starts MistHelper with a dependency that has no exact version pin. Startup keeps the existing upgrade behavior for that dependency.

**Why this priority**: Operators still need the existing automatic upgrade behavior for flexible requirements.

**Independent Test**: Provide a flexible requirement and a newer published version. Confirm that startup attempts the existing upgrade path.

**Acceptance Scenarios**:

1. **Given** an installed package meets a flexible requirement, **When** a newer version is available and automatic upgrades are enabled, **Then** startup attempts the existing upgrade.
2. **Given** an installed package does not meet its exact version pin, **When** startup checks dependencies, **Then** startup keeps the existing repair attempt for the required version.

### Edge Cases

- If the package index does not return a newer version, startup keeps the current behavior without an upgrade attempt.
- If an installed version does not meet an exact pin, startup must not treat that version as protected by the pin.
- If automatic upgrades are disabled, startup must not query for newer versions.

## Requirements

### Functional Requirements

- **FR-001**: When automatic upgrades are enabled, startup MUST leave an installed package unchanged if it meets a single exact `==` version pin.
- **FR-002**: Startup MUST log the package name and pinned version when it skips an upgrade because of an exact pin.
- **FR-003**: Startup MUST continue its existing repair behavior when an installed package does not meet its exact pin.
- **FR-004**: Startup MUST preserve existing automatic upgrade behavior for requirements without a single exact `==` pin.
- **FR-005**: If the package index does not return a newer version, startup MUST NOT upgrade the installed package.

## Success Criteria

### Measurable Outcomes

- **SC-001**: Every installed package that meets an exact version pin remains at that version during startup, even when a newer release exists.
- **SC-002**: Each exact-pin upgrade skip produces one log entry that names the package and pinned version.
- **SC-003**: Dependencies without exact pins continue to use the current automatic upgrade behavior.
- **SC-004**: Startup does not upgrade a package when the package index does not return a newer version.

## Assumptions

- An exact pin is a requirement with one `==` specifier and no wildcard.
- An exact pin protects only an installed version that satisfies that requirement.
- The dependency file remains the source of the required package versions.
- The change does not alter dependency declarations or package installer commands.
