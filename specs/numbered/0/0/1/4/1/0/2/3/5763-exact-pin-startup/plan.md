# Implementation Plan: Preserve Exact Dependency Pins

**Branch**: `jmorrison-juniper-exact-pin-auto-upgrade-fix` | **Date**: 2026-12-27 | **Spec**: [spec.md](spec.md)

## Summary

Startup must not upgrade a working package beyond its exact version pin. Use the existing requirement parser in the dependency check, log each skipped upgrade, and keep repair behavior for an installed version that does not meet its pin.

## Technical Context

**Language/Version**: Python 3.15 or newer.

**Primary Dependencies**: `packaging` 26.3, which the project already uses to parse versions and requirements.

**Storage**: None. This change does not add persistent data.

**Testing**: Pytest, Ruff, Black, mypy, and Python compilation.

**Target Platform**: Windows 11, macOS, and Linux.

**Project Type**: Python command-line tool.

**Performance Goals**: Do not add a package-index request or installer process for a matching exact pin.

**Constraints**: Preserve exact pins only when the installed version meets the requirement. Keep existing repair and flexible-requirement behavior.

**Scale/Scope**: Classify each dependency from `requirements.txt` during startup.

## Constitution Check

**Result**: Pass.

- The change adds no class, function, or module. It keeps the existing method within the limits.
- The source and test changes stay in existing packages and test directories.
- The specification uses the required managed numeric route.
- The required release-note fragment adds one direct child to `changelog.d/`. The directory already has 361 entries. A separate future remediation action is to migrate fragment storage and update its release tooling without changing this issue's scope.
- The feature does not use Mist Cloud or change a production device.
- The change adds no persistent data, external API, container, or dependency.

## Project Structure

### Documentation

```text
specs/numbered/0/0/1/4/1/0/2/3/5763-exact-pin-startup/
|-- spec.md
|-- plan.md
|-- tasks.md
`-- design/
    |-- checklists/requirements.md
    |-- data-model.md
    |-- quickstart.md
    `-- research.md
```

### Source, tests, and user documentation

```text
src/foundation/runtime/bootstrap/dependency_check.py
tests/unit/config/foundation/runtime/startup/bootstrap/dependency/test_dependency_check_paths.py
changelog.d/issue-5763-exact-pin-startup.md
README.md
```

**Structure Decision**: Keep the behavior in the existing dependency orchestrator and add focused tests to its existing path tests. Add one required release-note fragment.

## Complexity Tracking

No constitution violations require an exception.
