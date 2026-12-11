# Implementation Plan: MSP Picker for License Export

**Branch**: `5030-msp-picker` | **Date**: 2026-12-11 | **Spec**: [spec.md](./spec.md)

**Input**: Issue #5030 and the request to select an MSP for menu 238.

## Summary

Menu 238 will select from the current session's MSP grants when they exist. A single grant will be selected directly. Multiple grants will appear as numbered choices. The existing manual ID prompt remains when no grants exist. The picker will accept the exact MSP ID that the web portal already submits. The existing license request, files, and output fields will remain unchanged.

## Technical Context

**Language/Version**: Python 3.15.2.

**Primary Dependencies**: Existing `mistapi`, `InputUtils`, and `SourceDependencyResolver`. No dependency changes.

**Storage**: Existing CSV, SQLite, ArangoDB, and Redis export paths remain unchanged.

**Testing**: Pytest, Ruff, Black, mypy, STE lint, and the test-quality ratchet.

**Target Platform**: Windows 11, macOS, and Linux command-line sessions.

**Project Type**: Python command-line tool with a web portal that submits an MSP ID.

**Performance Goals**: Build the picker from cached grants and add no Mist Cloud request.

**Constraints**: Preserve the manual ID prompt when grants are unavailable. Preserve the web portal's exact-ID answer. Keep selection cancellation before the license request and file writes.

**Scale/Scope**: Menu 238 only. Do not change other MSP menus or the web portal control.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

### Gate Results

- **Principle I**: The specification uses the managed eight-level base-5 route. The new `design/` directory has five children or fewer. No direct child is added under `specs/`.
- **Principle II**: Keep selection behavior in a private nested class under the existing exporter. Do not add a module-level name or a new module.
- **Principle III**: Use `InputUtils.safe_input` for the numbered selection. Cancelled or invalid input must stop before the API request and output writes.
- **Principle IV**: Follow the full repository pipeline. Commit, rebase, push, open a pull request, pass CI, merge by squash, wait for the main image build, verify the image revision, and confirm deployment health. Require user approval before production deployment.
- **Principle V**: Keep new output and log text in ASCII. Do not log credentials or tokens.
- **Principle VI**: Add an explanatory inline comment to each new executable code line. Include this requirement in the implementation tasks.
- **Principle VII**: Log before and after each new selection action. Include this requirement in the implementation tasks and keep the existing API and export action logs.
- **Mist Cloud**: Keep `listMspLicenses` as the only license request. Do not use direct HTTP or add a request to discover MSPs.
- **Data and output**: Do not change the export schema, filenames, primary keys, or output backends.
- **Compatibility**: Accept an exact MSP ID from the existing web portal when it matches a current grant. Keep the manual prompt when no grants exist.
- **Documentation**: Add one issue-named changelog fragment.

No unresolved design question remains. The current authenticated session provides the grant list, and a session without valid grants uses the existing manual prompt.

For repository structure and generated files:

- Confirm that the commit subject and pull request title use a Conventional
  Commit form that the pull request title guard accepts.
- If repository workflow requires a direct child in an established process
  folder, confirm that the change adds only its own unique record.
- On 2026-12-11, `specs/` had 795 direct entries, and `changelog.d/` had 337.
  This feature adds no direct entry under `specs/` and adds one required,
  unique fragment under `changelog.d/`.
- Track a separate follow-up with the release coordinator to assess grouped
  fragment support before anyone changes the `changelog.d/` path.
- Confirm that product outputs remain under `data/`.
- Generated test evidence MAY use the established, git-ignored
  `test-artifacts/` folder.

For a feature that uses Juniper Mist Cloud:

- Confirm that every REST request uses a working mistapi method.
- If the feature proposes an owned WebSocket transport, name the matching
  mistapi WebSocket path and the contract that it cannot meet.
- Name the contract tests that prove the SDK path is broken, incomplete, or
  cannot preserve required output.
- Confirm that the owned transport preserves SDK authentication and endpoint
  contracts.
- Confirm tests cover output, failure handling, safety, and secret redaction.
- Treat a missing proof or contract test as a failed gate.

## Project Structure

### Documentation (this feature)

```text
specs/numbered/[base-5-route]/[###-feature]/
or
specs/live/[seventeen-base-5-segments]/[timestamp-feature]/
  spec.md
  plan.md
  tasks.md
  analysis.md
  design/
    research.md
    data-model.md
    quickstart.md
    contracts/
    checklists/
```

### Source Code (repository root)
```text
specs/numbered/0/0/1/3/0/1/1/0/5030-msp-picker/
├── spec.md
├── plan.md
├── tasks.md
└── design/
    ├── research.md
    ├── data-model.md
    ├── quickstart.md
    ├── contracts/
    │   └── menu-238.md
    └── checklists/
        └── requirements.md
src/operations/exporting/export/msp_license_exporter.py
tests/
└── unit/export/test_msp_license_exporter.py
changelog.d/issue-5030-msp-picker.md
README.md
```

The generated menu API references are `documentation/menu-api/interactive-safe.md`
and `documentation/wiki/Menu-API-Endpoints-Interactive-Safe.md`.

**Structure Decision**: Add a private nested MSP source class to the existing license exporter. Keep the module-level surface unchanged. Add one changelog fragment. Keep design artifacts under the managed feature route. Preserve the web portal dropdown.

## Complexity Tracking

No constitution violation is planned. The nested MSP source and outer exporter each stay within the five-member limit. Keep every helper within the method limits.

## Plan of Work

1. Normalize the cached MSP grants and select one grant by number when multiple unique grants exist.
2. Select a sole grant directly and keep the manual ID prompt when no valid grants exist.
3. Accept the exact grant ID sent by the existing portal control.
4. Return before the SDK call and file writes when the operator cancels or enters an invalid value.
5. Keep `listMspLicenses`, its output files, its natural keys, and all output backends unchanged.
6. Update README.md and regenerate the two menu API reference pages.
7. Add focused tests, the issue changelog fragment, and the required quality evidence.
7. Commit the feature, rebase on `origin/main`, push, open a pull request, pass checks, and follow the serial merge process. Wait for the main image build and verify its revision. Require user approval before deployment.

### Post-Design Gate

The design adds no source module, API request, storage model, output schema, or direct child under `specs/`. The menu continues to use the existing Mist SDK method. Tests will mock the SDK and verify that cancelled selections cause no request or write. The post-design gate passes.
