# Research: Preserve Exact Dependency Pins

## Decision

Use the existing `packaging` dependency to identify one exact `==` requirement without a wildcard. Skip the latest-version upgrade only when the installed version already meets that pin.

## Rationale

The dependency check already receives each complete requirement string and uses `packaging` for version checks. This avoids a new dependency and avoids parsing requirement syntax with a fragile text pattern.

Log the package name and pinned version when startup skips the latest-version upgrade. Keep the existing install path when an installed version does not meet its pin.

## Alternatives Considered

- **Skip every requirement with `==` text**: Rejected because a wildcard pin such as `==2.*` does not identify one version.
- **Skip every upgrade for any requirement that contains equality**: Rejected because combined constraints can include other version choices.
- **Change package installation commands**: Rejected because the problem occurs before the installer runs. The classifier queues a matching pinned package for an unnecessary latest-version upgrade.
- **Add a new dependency**: Rejected because the project already uses `packaging`.
